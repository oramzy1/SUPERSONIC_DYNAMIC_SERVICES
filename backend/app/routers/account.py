from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas as S
from app.db import get_db
from app.deps import get_current_user, require_admin, require_staff
from app.enums import QuoteStatus, Role
from app.models import Invoice, Job, QuoteRequest, SupportTicket, User
from app.security import hash_password, verify_password
from app.services import serializers as SR
from app.services.uploads import display_url, require_uploaded_media
from app.services.workflow import set_quote_status

# Stored in users.password_hash (NOT NULL) for anonymised accounts; matches no password.
UNUSABLE_PASSWORD = "!anonymized"

router = APIRouter(prefix="/account", tags=["Account"])


def validate_media_url(db: Session, url: str, owner_id: int | None) -> str:  # noqa: ARG001
    """Only files uploaded through this API (optionally by a given owner) may be referenced."""
    return require_uploaded_media(url, owner_id)


def apply_profile_update(db: Session, user: User, body: S.ProfileUpdateRequest, owner_check: int | None) -> None:
    fields = body.model_fields_set
    if "full_name" in fields and body.full_name:
        user.full_name = body.full_name.strip()
    if "phone" in fields:
        user.phone = (body.phone or "").strip() or None
    if "profile_image_url" in fields:
        if body.profile_image_url:
            incoming = body.profile_image_url.split("?", 1)[0]
            unchanged = incoming in (user.profile_image_url or "", display_url(user.profile_image_url) or "")
            if not unchanged:  # an unchanged legacy URL (shown rewritten) is kept as stored
                user.profile_image_url = validate_media_url(db, body.profile_image_url, owner_check)
        else:
            user.profile_image_url = None


def anonymize_user(db: Session, user: User) -> None:
    """GDPR erasure that keeps legally required financial records (invoices, signed contracts)
    while removing personal data from the account and from un-contracted quote requests.
    Deactivation + the changed password hash invalidate every outstanding token."""
    user.email = f"deleted-{user.id}@anonymized.invalid"
    user.full_name = "Deleted user"
    user.phone = None
    user.profile_image_url = None
    user.password_hash = UNUSABLE_PASSWORD
    user.is_active = False
    user.is_anonymized = True
    for req in db.scalars(select(QuoteRequest).where(QuoteRequest.customer_id == user.id)):
        req.contact_name = req.contact_email = req.contact_phone = req.company = None
        req.video_url = None
        if req.quote is None or req.quote.contract is None:
            req.address_from = req.address_to = "[removed]"
            req.description = "[removed at customer request]"
            if req.status in (QuoteStatus.PENDING.value, QuoteStatus.REVIEWED.value, QuoteStatus.QUOTED.value,
                              QuoteStatus.COUNTER_OFFERED.value):
                set_quote_status(req, QuoteStatus.REJECTED)
                if req.quote is not None:
                    req.quote.reject_reason = "Account deleted"
    for t in db.scalars(select(SupportTicket).where(SupportTicket.customer_id == user.id)):
        t.email = user.email
        t.message = "[removed at customer request]"


@router.get("/me", response_model=S.ProfileResponse)
def get_profile(user: User = Depends(get_current_user)) -> User:
    return user


@router.put("/me", response_model=S.ProfileResponse)
def update_profile(body: S.ProfileUpdateRequest, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> User:
    apply_profile_update(db, user, body, owner_check=user.id)
    db.commit()
    return user


@router.put("/me/password", response_model=S.MessageResponse)
def change_password(body: S.PasswordChangeRequest, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)) -> S.MessageResponse:
    if not verify_password(body.current_password, user.password_hash):
        # 400 (not 401) so the frontend does not treat it as an expired session.
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if body.current_password == body.new_password:
        raise HTTPException(status_code=422, detail="The new password must differ from the current one.")
    # The new hash invalidates every refresh token issued before this change (stateless tokens
    # carry a fingerprint of the hash); access tokens expire within JWT_ACCESS_TOKEN_TTL.
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return S.MessageResponse(message="Password updated.")


@router.get("/users", response_model=list[S.ProfileResponse])
def list_users(_: User = Depends(require_staff), db: Session = Depends(get_db)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id.desc()).limit(5000)))


def _get_user_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


@router.get("/users/{user_id}", response_model=S.ProfileResponse)
def get_user_admin(user_id: int, _: User = Depends(require_staff), db: Session = Depends(get_db)) -> User:
    return _get_user_or_404(db, user_id)


@router.patch("/users/{user_id}", response_model=S.ProfileResponse)
def update_user_admin(user_id: int, body: S.ProfileUpdateRequest, _: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> User:
    user = _get_user_or_404(db, user_id)
    if user.is_anonymized:
        raise HTTPException(status_code=409, detail="This account has been deleted.")
    apply_profile_update(db, user, body, owner_check=None)
    db.commit()
    return user


@router.patch("/users/{user_id}/role", response_model=S.ProfileResponse)
def update_user_role(user_id: int, body: S.RoleUpdateRequest, admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)) -> User:
    role = body.role.strip().lower()
    if role not in {r.value for r in Role}:
        raise HTTPException(status_code=422, detail=f"Unknown role. Allowed: {', '.join(r.value for r in Role)}.")
    user = _get_user_or_404(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=409, detail="You cannot change your own role.")
    if user.is_anonymized:
        raise HTTPException(status_code=409, detail="This account has been deleted.")
    user.role = role
    db.commit()
    return user


@router.delete("/users/{user_id}", response_model=S.MessageResponse)
def delete_user_admin(user_id: int, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)) -> S.MessageResponse:
    user = _get_user_or_404(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=409, detail="You cannot delete your own account here.")
    if not user.is_anonymized:
        anonymize_user(db, user)
        db.commit()
    return S.MessageResponse(message="User deleted.")


@router.get("/export", response_model=S.PersonalDataExport)
def export_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.PersonalDataExport:
    requests = list(db.scalars(select(QuoteRequest).where(QuoteRequest.customer_id == user.id).order_by(QuoteRequest.id)))
    jobs = list(db.scalars(select(Job).where(Job.customer_id == user.id).order_by(Job.id)).unique())
    invoices = list(db.scalars(select(Invoice).where(Invoice.customer_id == user.id).order_by(Invoice.id)).unique())
    tickets = list(db.scalars(select(SupportTicket).where(SupportTicket.customer_id == user.id)))
    return S.PersonalDataExport(
        email=user.email, full_name=user.full_name, phone=user.phone, created_at=user.created_at,
        quotes=[SR.quote_list_item(r).model_dump(mode="json") for r in requests],
        jobs=[SR.job_response(j, user).model_dump(mode="json") for j in jobs],
        invoices=[SR.invoice_response(i).model_dump(mode="json") for i in invoices],
        support_tickets=[S.TicketDetail.model_validate(t).model_dump(mode="json") for t in tickets],
    )


@router.delete("/delete", response_model=S.DeleteResponse)
def delete_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.DeleteResponse:
    if user.role == Role.ADMIN.value:
        others = db.scalar(select(User.id).where(User.role == Role.ADMIN.value, User.id != user.id,
                                                 User.is_active.is_(True)).limit(1))
        if others is None:
            raise HTTPException(status_code=409, detail="The last active admin account cannot be deleted.")
    anonymize_user(db, user)
    db.commit()
    return S.DeleteResponse(message="Your account and personal data have been deleted.")


@router.get("/dashboard", response_model=S.UserDashboardResponse)
def user_dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.UserDashboardResponse:
    requests = list(db.scalars(select(QuoteRequest).where(QuoteRequest.customer_id == user.id)
                               .order_by(QuoteRequest.id.desc()).limit(50)).unique())
    invoices = list(db.scalars(select(Invoice).where(Invoice.customer_id == user.id)
                               .order_by(Invoice.id.desc()).limit(50)).unique())
    jobs = list(db.scalars(select(Job).where(Job.customer_id == user.id).order_by(Job.id.desc()).limit(50)).unique())
    quotes = []
    for r in requests:
        core = SR._quote_core(r)
        if r.quote is None:
            continue
        quotes.append(S.DashboardQuote(id=r.id, quote_number=core["quote_number"], amount=core["amount"],
                                       status=r.status, valid_until=core["valid_until"], pdf_url=core["pdf_url"],
                                       job_id=core["job_id"], invoice_id=core["invoice_id"]))
    return S.UserDashboardResponse(
        quotes=quotes,
        invoices=[S.DashboardInvoice(id=i.id, invoice_number=i.invoice_number, total_amount=i.total_amount,
                                     status=SR.invoice_display_status(i), invoice_type=i.invoice_type,
                                     pdf_url=SR.invoice_response(i).pdf_url, payment_url=None, job_id=i.job_id,
                                     quote_id=i.quote.quote_request_id if i.quote else None,
                                     quote_number=i.quote.quote_number if i.quote else None)
                  for i in invoices],
        jobs=[S.UserDashboardJob(id=j.id, status=j.status, tracking_token=j.tracking_token,
                                 scheduled_start=j.scheduled_start, scheduled_end=j.scheduled_end,
                                 photos=SR.photo_urls(j),
                                 crew_members=[m.model_dump() for m in SR.crew_members(j, include_phone=True)],
                                 quote_id=j.quote.quote_request_id if j.quote else None,
                                 quote_number=j.quote.quote_number if j.quote else None,
                                 invoice_id=(SR.final_invoice(j).id if SR.final_invoice(j) else None))
              for j in jobs],
    )
