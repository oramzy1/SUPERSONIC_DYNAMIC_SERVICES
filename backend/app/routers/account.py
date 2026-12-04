from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas as S
from app.db import get_db, utcnow
from app.deps import AuthContext, get_auth, get_current_user, require_admin, require_staff
from app.enums import QuoteStatus, Role
from app.models import Invoice, Job, Quote, SupportTicket, UploadedAsset, User
from app.routers.auth import revoke_all_sessions
from app.security import hash_password, verify_password
from app.services import serializers as SR
from app.services.uploads import key_from_public_url

router = APIRouter(prefix="/account", tags=["Account"])


def validate_media_url(db: Session, url: str, owner_id: int | None) -> str:
    """Only files uploaded through this API (optionally by a given owner) may be referenced."""
    key = key_from_public_url(url)
    asset = db.scalar(select(UploadedAsset).where(UploadedAsset.storage_key == key)) if key else None
    if asset is None or (owner_id is not None and asset.owner_id != owner_id):
        raise HTTPException(status_code=422, detail="File URL must come from an upload made through this service.")
    return url.split("?", 1)[0]


def apply_profile_update(db: Session, user: User, body: S.ProfileUpdateRequest, owner_check: int | None) -> None:
    fields = body.model_fields_set
    if "full_name" in fields and body.full_name:
        user.full_name = body.full_name.strip()
    if "phone" in fields:
        user.phone = (body.phone or "").strip() or None
    if "profile_image_url" in fields:
        if body.profile_image_url:
            if body.profile_image_url.split("?", 1)[0] != (user.profile_image_url or ""):
                user.profile_image_url = validate_media_url(db, body.profile_image_url, owner_check)
        else:
            user.profile_image_url = None


def anonymize_user(db: Session, user: User) -> None:
    """GDPR erasure that keeps legally required financial records (invoices, signed contracts)
    while removing personal data from the account and from un-contracted quote requests."""
    now = utcnow()
    user.email = f"deleted-{user.id}@anonymized.invalid"
    user.full_name = "Deleted user"
    user.phone = None
    user.profile_image_url = None
    user.password_hash = None
    user.is_active = False
    user.is_anonymized = True
    user.deleted_at = now
    user.token_version += 1
    revoke_all_sessions(db, user.id)
    for q in db.scalars(select(Quote).where(Quote.customer_id == user.id)):
        q.contact_name = q.contact_email = q.contact_phone = q.company = None
        q.video_url = None
        if q.contract is None:
            q.address_from = q.address_to = "[removed]"
            q.description = "[removed at customer request]"
            if q.status in (QuoteStatus.PENDING.value, QuoteStatus.QUOTED.value, QuoteStatus.COUNTER_OFFERED.value):
                q.status = QuoteStatus.REJECTED.value
                q.rejection_reason = "Account deleted"
                q.rejected_at = now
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
def change_password(body: S.PasswordChangeRequest, ctx: AuthContext = Depends(get_auth),
                    db: Session = Depends(get_db)) -> S.MessageResponse:
    user = ctx.user
    if not verify_password(body.current_password, user.password_hash):
        # 400 (not 401) so the frontend does not treat it as an expired session.
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if body.current_password == body.new_password:
        raise HTTPException(status_code=422, detail="The new password must differ from the current one.")
    user.password_hash = hash_password(body.new_password)
    # Sign out every other device; keep this browser's session so the user is not kicked out.
    revoke_all_sessions(db, user.id, except_family=ctx.claims.session_family)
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
    quotes = list(db.scalars(select(Quote).where(Quote.customer_id == user.id).order_by(Quote.id)))
    jobs = list(db.scalars(select(Job).where(Job.customer_id == user.id).order_by(Job.id)))
    invoices = list(db.scalars(select(Invoice).where(Invoice.customer_id == user.id).order_by(Invoice.id)))
    tickets = list(db.scalars(select(SupportTicket).where(SupportTicket.customer_id == user.id)))
    return S.PersonalDataExport(
        email=user.email, full_name=user.full_name, phone=user.phone, created_at=user.created_at,
        quotes=[SR.quote_list_item(q, user).model_dump(mode="json") for q in quotes],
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
    quotes = list(db.scalars(select(Quote).where(Quote.customer_id == user.id).order_by(Quote.id.desc()).limit(50)))
    invoices = list(db.scalars(select(Invoice).where(Invoice.customer_id == user.id).order_by(Invoice.id.desc()).limit(50)))
    jobs = list(db.scalars(select(Job).where(Job.customer_id == user.id).order_by(Job.id.desc()).limit(50)))
    return S.UserDashboardResponse(
        quotes=[S.DashboardQuote(id=q.id, quote_number=q.quote_number or "", amount=q.amount, status=q.status,
                                 valid_until=q.valid_until, pdf_url=SR._quote_core(q, user)["pdf_url"],
                                 job_id=q.job.id if q.job else None,
                                 invoice_id=(SR.final_invoice(q.job).id if SR.final_invoice(q.job) else None))
                for q in quotes],
        invoices=[S.DashboardInvoice(id=i.id, invoice_number=i.invoice_number or "", total_amount=i.total_amount,
                                     status=SR.invoice_display_status(i), invoice_type=i.invoice_type,
                                     pdf_url=SR.invoice_response(i).pdf_url, payment_url=None, job_id=i.job_id,
                                     quote_id=i.quote_id, quote_number=i.quote.quote_number if i.quote else None)
                  for i in invoices],
        jobs=[S.UserDashboardJob(id=j.id, status=j.status, tracking_token=j.tracking_token,
                                 scheduled_start=j.scheduled_start, scheduled_end=j.scheduled_end,
                                 photos=SR.photo_urls(j),
                                 crew_members=[m.model_dump() for m in SR.crew_members(j, include_phone=True)],
                                 quote_id=j.quote_id, quote_number=j.quote.quote_number if j.quote else None,
                                 invoice_id=(SR.final_invoice(j).id if SR.final_invoice(j) else None))
              for j in jobs],
    )
