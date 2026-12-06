"""Quotes. Every `{quote_id}` in these paths is a quote_requests.id - the id the frontend lists
and navigates with. The priced offer lives in `quotes` (1:1 via quote_request_id)."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas as S
from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import get_current_user, is_operations, is_staff, require_operations
from app.enums import NotificationEntity, OfferParty, QuoteStatus, UploadPurpose
from app.models import Quote, QuoteCounterOffer, QuoteRequest, User
from app.ratelimit import rate_limit
from app.services import notifications as N
from app.services import serializers as SR
from app.services.mail import Mail, send_safely
from app.services.pdf import quote_pdf
from app.services.uploads import create_grant, require_uploaded_media
from app.services.workflow import (
    accept_quote,
    conflict,
    ensure_not_expired,
    latest_offer_party,
    number,
    set_quote_status,
)

router = APIRouter(prefix="/quotes", tags=["Quotes"])
LIST_LIMIT = 1000
CLOSED = (QuoteStatus.ACCEPTED.value, QuoteStatus.REJECTED.value, QuoteStatus.EXPIRED.value)


def _visible_request(db: Session, request_id: int, user: User) -> QuoteRequest:
    req = db.get(QuoteRequest, request_id)
    if req is None or not (req.customer_id == user.id or is_staff(user)):
        raise HTTPException(status_code=404, detail="Quote not found.")
    return req


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="You do not have permission to do this.")


@router.post("/presigned-url", response_model=S.PresignedUrlResponse,
             dependencies=[Depends(rate_limit("presign", 30, 60))])
def get_presigned_url(filename: str = Query(..., max_length=255), content_type: str = Query("video/mp4", max_length=100),
                      user: User = Depends(get_current_user)) -> S.PresignedUrlResponse:
    """Signed upload URL for quote videos/images (also used by the profile-photo uploader)."""
    _, url = create_grant(purpose=UploadPurpose.QUOTE_MEDIA, filename=filename, content_type=content_type,
                          user_id=user.id)
    return S.PresignedUrlResponse(url=url, fields=None)


@router.post("/request", response_model=S.QuoteRequestResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("quote-request", 20, 3600))])
def create_quote_request(body: S.QuoteRequestCreate, user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)) -> S.QuoteRequestResponse:
    if body.move_date and body.delivery_date and body.delivery_date < body.move_date:
        raise HTTPException(status_code=422, detail="Delivery date cannot be before the move date.")
    video_url = require_uploaded_media(body.video_url, owner_id=user.id) if body.video_url else None
    req = QuoteRequest(customer_id=user.id, status=QuoteStatus.PENDING.value,
                       **body.model_dump(exclude={"video_url"}), video_url=video_url)
    db.add(req)
    db.flush()
    N.notify_staff(db, type="alert", title=f"New quote request #{req.id}",
                   message=f"{req.move_type}: {req.contact_name or user.full_name}",
                   entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    db.commit()
    return SR.quote_request_response(req)


@router.get("", response_model=list[S.QuoteListItem])
def list_quotes(status_filter: str | None = Query(None, alias="status", max_length=30),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[S.QuoteListItem]:
    """Staff: every request. Customers: their own. Each row is the union of QuoteRequestResponse
    and QuoteResponse (see QuoteListItem)."""
    q = select(QuoteRequest).order_by(QuoteRequest.id.desc()).limit(LIST_LIMIT)
    if not is_staff(user):
        q = q.where(QuoteRequest.customer_id == user.id)
    if status_filter:
        if status_filter not in {s.value for s in QuoteStatus}:
            return []
        q = q.where(QuoteRequest.status == status_filter)
    return [SR.quote_list_item(r) for r in db.scalars(q).unique()]


@router.get("/{quote_id}", response_model=S.QuoteResponse)
def get_quote(quote_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.QuoteResponse:
    return SR.quote_response(_visible_request(db, quote_id, user))


@router.get("/{quote_id}/pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}, "description": "Quote PDF"}})
def download_quote_pdf(quote_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    req = _visible_request(db, quote_id, user)
    if req.quote is None:
        raise HTTPException(status_code=404, detail="This quote has not been priced yet.")
    return Response(content=quote_pdf(req), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{req.quote.quote_number}.pdf"',
                             "Cache-Control": "private, no-store"})


@router.post("/{quote_id}/generate-quote", response_model=S.QuoteResponse)
def generate_quote(quote_id: int, body: S.QuoteGenerateRequest, background: BackgroundTasks,
                   staff: User = Depends(require_operations), db: Session = Depends(get_db)) -> S.QuoteResponse:
    req = _visible_request(db, quote_id, staff)
    q = req.quote
    now = utcnow()
    negotiating = req.status == QuoteStatus.COUNTER_OFFERED.value
    if negotiating and latest_offer_party(q) != OfferParty.CUSTOMER:
        raise conflict("Waiting for the customer to respond to the last offer.")
    if req.status not in (QuoteStatus.PENDING.value, QuoteStatus.REVIEWED.value, QuoteStatus.QUOTED.value) \
            and not negotiating:
        raise conflict(f"A quote with status '{req.status}' cannot be (re)priced.")
    items = [{"description": li.description, "quantity": li.quantity, "amount": f"{li.amount:.2f}"}
             for li in (body.line_items or [])]
    valid_until = now + timedelta(days=body.valid_until_days)
    if q is None:
        q = Quote(quote_request_id=req.id, customer_id=req.customer_id, quote_number=number("Q", req.id),
                  total_price=body.amount, valid_until=valid_until, line_items=items, status=QuoteStatus.QUOTED.value)
        db.add(q)
        db.flush()
        db.refresh(req)
    else:
        q.total_price = body.amount
        q.valid_until = valid_until
        q.line_items = items
        q.reject_reason = None
        q.rejected_by = None
    if negotiating:
        # A new company offer during negotiation is recorded as a company counter offer.
        db.add(QuoteCounterOffer(quote_id=q.id, offered_by=staff.id, amount=body.amount))
        title = f"New offer for quote {q.quote_number}"
    else:
        set_quote_status(req, QuoteStatus.QUOTED)
        title = f"Your quote {q.quote_number} is ready"
    N.notify(db, [req.customer_id], type="message", title=title, message=f"Amount: EUR {body.amount:.2f}",
             entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    db.commit()
    db.refresh(q)
    s = get_settings()
    background.add_task(send_safely, Mail(
        to=req.contact_email or req.customer.email, subject=title,
        body=f"Hello,\n\n{title}: EUR {body.amount:.2f}, valid until {valid_until:%Y-%m-%d}.\n"
             f"Review it in your dashboard: {s.APP_ORIGIN}/dashboard/quotes/{req.id}\n\n{s.COMPANY_NAME}",
    ))
    return SR.quote_response(req)


@router.post("/{quote_id}/counter-offer", response_model=S.QuoteResponse)
def counter_offer(quote_id: int, body: S.QuoteCounterRequest, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> S.QuoteResponse:
    req = _visible_request(db, quote_id, user)
    q = req.quote
    is_owner = req.customer_id == user.id
    last = latest_offer_party(q)
    if q is None:
        raise conflict("This quote has not been priced yet.")
    if is_owner:
        ensure_not_expired(req)
        allowed = req.status == QuoteStatus.QUOTED.value or (
            req.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.COMPANY)
    elif is_operations(user):
        allowed = req.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.CUSTOMER
    else:
        raise _forbidden()
    if not allowed:
        raise conflict("A counter offer is not possible in the current state of this quote.")
    db.add(QuoteCounterOffer(quote_id=q.id, offered_by=user.id, amount=body.amount, message=body.message))
    set_quote_status(req, QuoteStatus.COUNTER_OFFERED)
    if is_owner:
        N.notify_staff(db, type="message", title=f"Counter offer on {q.quote_number}",
                       message=f"Customer proposes EUR {body.amount:.2f}", entity_type=NotificationEntity.QUOTE,
                       entity_id=req.id)
    else:
        N.notify(db, [req.customer_id], type="message", title=f"New offer for quote {q.quote_number}",
                 message=f"We propose EUR {body.amount:.2f}", entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    db.commit()
    db.refresh(q)
    return SR.quote_response(req)


@router.post("/{quote_id}/accept", response_model=S.QuoteAcceptResponse)
def accept(quote_id: int, background: BackgroundTasks, user: User = Depends(get_current_user),
           db: Session = Depends(get_db)) -> S.QuoteAcceptResponse:
    req = _visible_request(db, quote_id, user)
    if req.status == QuoteStatus.ACCEPTED.value:
        raise conflict("This quote has already been accepted.")
    q = req.quote
    if q is None:
        raise conflict("This quote has not been priced yet.")
    is_owner = req.customer_id == user.id
    last = latest_offer_party(q)
    if is_owner:
        ensure_not_expired(req)
        allowed = req.status == QuoteStatus.QUOTED.value or (
            req.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.COMPANY)
    elif is_operations(user):
        allowed = req.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.CUSTOMER
    else:
        raise _forbidden()
    if not allowed:
        raise conflict("This quote cannot be accepted in its current state.")
    contract, job = accept_quote(db, req, user)
    db.commit()
    s = get_settings()
    background.add_task(send_safely, Mail(
        to=contract.customer_email, subject=f"Please sign contract {contract.contract_number}",
        body=f"Hello {contract.customer_name},\n\nThank you for accepting quote {q.quote_number}. Please review and "
             f"sign your contract here:\n{SR.contract_url(contract)}\n\n{s.COMPANY_NAME}",
    ))
    return S.QuoteAcceptResponse(
        contract_id=contract.id, contract_status=contract.status,
        signing_token=contract.signing_token if is_owner else None, job_id=job.id,
        message="Quote accepted. Contract sent for signing.",
    )


@router.post("/{quote_id}/reject", response_model=S.QuoteRejectResponse)
def reject(quote_id: int, body: S.QuoteRejectRequest | None = Body(default=None),
           user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.QuoteRejectResponse:
    req = _visible_request(db, quote_id, user)
    if req.status in CLOSED:
        raise conflict(f"This quote is already {req.status}.")
    if req.customer_id != user.id and not is_operations(user):
        raise _forbidden()
    reason = body.reason if body else None
    set_quote_status(req, QuoteStatus.REJECTED)
    if req.quote is not None:
        req.quote.reject_reason = reason
        req.quote.rejected_by = user.id
    label = req.quote.quote_number if req.quote else f"request #{req.id}"
    if req.customer_id == user.id:
        N.notify_staff(db, type="info", title=f"Quote {label} rejected by customer", message=reason,
                       entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    else:
        N.notify(db, [req.customer_id], type="info", title=f"Quote {label} was declined", message=reason,
                 entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    db.commit()
    return S.QuoteRejectResponse(quote_id=req.id, status=req.status, message="Quote rejected.", reason=reason)
