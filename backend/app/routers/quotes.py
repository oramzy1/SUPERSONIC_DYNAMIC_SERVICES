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
from app.models import Quote, QuoteCounterOffer, QuoteLineItem, User
from app.ratelimit import rate_limit
from app.routers.account import validate_media_url
from app.services import notifications as N
from app.services import serializers as SR
from app.services.mail import Mail, send_safely
from app.services.pdf import quote_pdf
from app.services.uploads import create_grant
from app.services.workflow import (
    accept_quote,
    assign_number,
    conflict,
    ensure_not_expired,
    latest_offer_party,
)

router = APIRouter(prefix="/quotes", tags=["Quotes"])
LIST_LIMIT = 1000


def _visible_quote(db: Session, quote_id: int, user: User) -> Quote:
    q = db.get(Quote, quote_id)
    if q is None or not (q.customer_id == user.id or is_staff(user)):
        raise HTTPException(status_code=404, detail="Quote not found.")
    return q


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
    video_url = validate_media_url(db, body.video_url, owner_id=user.id) if body.video_url else None
    q = Quote(customer_id=user.id, status=QuoteStatus.PENDING.value, **body.model_dump(exclude={"video_url"}),
              video_url=video_url)
    db.add(q)
    db.flush()
    q.quote_number = assign_number("Q", q.id, q.created_at.year)
    N.notify_staff(db, type="alert", title=f"New quote request {q.quote_number}",
                   message=f"{q.move_type}: {q.contact_name or user.full_name}",
                   entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    db.commit()
    return SR.quote_request_response(q)


@router.get("", response_model=list[S.QuoteListItem])
def list_quotes(status_filter: str | None = Query(None, alias="status", max_length=30),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[S.QuoteListItem]:
    """Staff: every quote/request. Customers: their own. Each row is the union of
    QuoteRequestResponse and QuoteResponse (see QuoteListItem)."""
    q = select(Quote).order_by(Quote.id.desc()).limit(LIST_LIMIT)
    if not is_staff(user):
        q = q.where(Quote.customer_id == user.id)
    if status_filter:
        q = q.where(Quote.status == status_filter)
    return [SR.quote_list_item(row, user) for row in db.scalars(q)]


@router.get("/{quote_id}", response_model=S.QuoteResponse)
def get_quote(quote_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.QuoteResponse:
    return SR.quote_response(_visible_quote(db, quote_id, user), user)


@router.get("/{quote_id}/pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}, "description": "Quote PDF"}})
def download_quote_pdf(quote_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    q = _visible_quote(db, quote_id, user)
    if q.amount is None:
        raise HTTPException(status_code=404, detail="This quote has not been priced yet.")
    return Response(content=quote_pdf(q), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{q.quote_number}.pdf"',
                             "Cache-Control": "private, no-store"})


@router.post("/{quote_id}/generate-quote", response_model=S.QuoteResponse)
def generate_quote(quote_id: int, body: S.QuoteGenerateRequest, background: BackgroundTasks,
                   staff: User = Depends(require_operations), db: Session = Depends(get_db)) -> S.QuoteResponse:
    q = _visible_quote(db, quote_id, staff)
    now = utcnow()
    negotiating = q.status == QuoteStatus.COUNTER_OFFERED.value
    if negotiating and latest_offer_party(q) != OfferParty.CUSTOMER.value:
        raise conflict("Waiting for the customer to respond to the last offer.")
    if q.status not in (QuoteStatus.PENDING.value, QuoteStatus.QUOTED.value) and not negotiating:
        raise conflict(f"A quote with status '{q.status}' cannot be (re)priced.")
    q.amount = body.amount
    q.valid_until = now + timedelta(days=body.valid_until_days)
    q.quoted_at = now
    q.quoted_by_id = staff.id
    q.line_items.clear()
    db.flush()
    for i, li in enumerate(body.line_items or []):
        q.line_items.append(QuoteLineItem(position=i, description=li.description, quantity=li.quantity,
                                          unit_amount=li.amount))
    if negotiating:
        # A new company offer during negotiation is recorded as a company counter offer.
        q.counter_offers.append(QuoteCounterOffer(offered_by_id=staff.id, party=OfferParty.COMPANY.value,
                                                  amount=body.amount))
        title = f"New offer for quote {q.quote_number}"
    else:
        q.status = QuoteStatus.QUOTED.value
        title = f"Your quote {q.quote_number} is ready"
    N.notify(db, [q.customer_id], type="message", title=title, message=f"Amount: EUR {body.amount:.2f}",
             entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    db.commit()
    s = get_settings()
    background.add_task(send_safely, Mail(
        to=q.contact_email or q.customer.email, subject=title,
        body=f"Hello,\n\n{title}: EUR {body.amount:.2f}, valid until {q.valid_until:%Y-%m-%d}.\n"
             f"Review it in your dashboard: {s.APP_ORIGIN}/dashboard/quotes/{q.id}\n\n{s.COMPANY_NAME}",
    ))
    return SR.quote_response(q, staff)


@router.post("/{quote_id}/counter-offer", response_model=S.QuoteResponse)
def counter_offer(quote_id: int, body: S.QuoteCounterRequest, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> S.QuoteResponse:
    q = _visible_quote(db, quote_id, user)
    is_owner = q.customer_id == user.id
    last = latest_offer_party(q)
    if is_owner:
        ensure_not_expired(q)
        allowed = q.status == QuoteStatus.QUOTED.value or (
            q.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.COMPANY.value)
        party = OfferParty.CUSTOMER
    elif is_operations(user):
        allowed = q.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.CUSTOMER.value
        party = OfferParty.COMPANY
    else:
        raise HTTPException(status_code=403, detail="You do not have permission to do this.")
    if not allowed:
        raise conflict("A counter offer is not possible in the current state of this quote.")
    q.counter_offers.append(QuoteCounterOffer(offered_by_id=user.id, party=party.value, amount=body.amount,
                                              message=body.message))
    q.status = QuoteStatus.COUNTER_OFFERED.value
    if party == OfferParty.CUSTOMER:
        N.notify_staff(db, type="message", title=f"Counter offer on {q.quote_number}",
                       message=f"Customer proposes EUR {body.amount:.2f}", entity_type=NotificationEntity.QUOTE,
                       entity_id=q.id)
    else:
        N.notify(db, [q.customer_id], type="message", title=f"New offer for quote {q.quote_number}",
                 message=f"We propose EUR {body.amount:.2f}", entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    db.commit()
    return SR.quote_response(q, user)


@router.post("/{quote_id}/accept", response_model=S.QuoteAcceptResponse)
def accept(quote_id: int, background: BackgroundTasks, user: User = Depends(get_current_user),
           db: Session = Depends(get_db)) -> S.QuoteAcceptResponse:
    q = _visible_quote(db, quote_id, user)
    if q.status == QuoteStatus.ACCEPTED.value:
        raise conflict("This quote has already been accepted.")
    is_owner = q.customer_id == user.id
    last = latest_offer_party(q)
    if is_owner:
        ensure_not_expired(q)
        allowed = q.status == QuoteStatus.QUOTED.value or (
            q.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.COMPANY.value)
    elif is_operations(user):
        allowed = q.status == QuoteStatus.COUNTER_OFFERED.value and last == OfferParty.CUSTOMER.value
    else:
        raise HTTPException(status_code=403, detail="You do not have permission to do this.")
    if not allowed:
        raise conflict("This quote cannot be accepted in its current state.")
    contract, job = accept_quote(db, q, user)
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
    q = _visible_quote(db, quote_id, user)
    if q.status in (QuoteStatus.ACCEPTED.value, QuoteStatus.REJECTED.value):
        raise conflict(f"This quote is already {q.status}.")
    if q.customer_id != user.id and not is_operations(user):
        raise HTTPException(status_code=403, detail="You do not have permission to do this.")
    reason = body.reason if body else None
    q.status = QuoteStatus.REJECTED.value
    q.rejected_at = utcnow()
    q.rejected_by_id = user.id
    q.rejection_reason = reason
    if q.customer_id == user.id:
        N.notify_staff(db, type="info", title=f"Quote {q.quote_number} rejected by customer", message=reason,
                       entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    else:
        N.notify(db, [q.customer_id], type="info", title=f"Quote {q.quote_number} was declined", message=reason,
                 entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    db.commit()
    return S.QuoteRejectResponse(quote_id=q.id, status=q.status, message="Quote rejected.", reason=reason)


