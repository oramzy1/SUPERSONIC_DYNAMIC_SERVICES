from __future__ import annotations

import json
import logging
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import schemas as S
from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import get_current_user, is_staff
from app.enums import (
    PAYABLE_INVOICE_STATUSES,
    InvoiceStatus,
    NotificationEntity,
    PaymentStatus,
    Role,
)
from app.models import Invoice, Payment, ProviderEvent, User
from app.ratelimit import rate_limit
from app.services import notifications as N
from app.services import outbox
from app.services import serializers as SR
from app.services.payments import PaymentProviderError, get_payment_provider, verify_signature
from app.services.pdf import invoice_pdf
from app.services.workflow import conflict

router = APIRouter(tags=["Invoices"])
webhooks = APIRouter(tags=["Webhooks"])
logger = logging.getLogger("sds.payments")
LIST_LIMIT = 1000


def _visible_invoice(db: Session, invoice_id: int, user: User) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None or not (is_staff(user) or inv.customer_id == user.id):
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return inv


@router.get("/invoices", response_model=list[S.InvoiceResponse])
def list_invoices(status_filter: str | None = Query(None, alias="status", max_length=30),
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[S.InvoiceResponse]:
    q = select(Invoice).order_by(Invoice.id.desc()).limit(LIST_LIMIT)
    if not is_staff(user):
        q = q.where(Invoice.customer_id == user.id)
    rows = [SR.invoice_response(i) for i in db.scalars(q)]
    # "overdue" is derived from the due date, so filter on the displayed status.
    return [r for r in rows if r.status == status_filter] if status_filter else rows


@router.get("/invoices/{invoice_id}", response_model=S.InvoiceResponse)
def get_invoice(invoice_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):  # noqa: ANN201
    return SR.invoice_response(_visible_invoice(db, invoice_id, user))


@router.get("/invoices/{invoice_id}/pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}, "description": "Invoice PDF"}})
def download_invoice_pdf(invoice_id: int, user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)) -> Response:
    inv = _visible_invoice(db, invoice_id, user)
    return Response(content=invoice_pdf(inv, SR.invoice_display_status(inv)), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{inv.invoice_number}.pdf"',
                             "Cache-Control": "private, no-store"})


def _safe_redirect(url: str | None) -> str:
    s = get_settings()
    default = f"{s.APP_ORIGIN}/payment/success"
    if not url:
        return default
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if parsed.scheme not in ("http", "https") or origin not in set(s.cors_origins) | {s.APP_ORIGIN}:
        raise HTTPException(status_code=422, detail="redirect_url must point at the application's own origin.")
    return url


def _webhook_url() -> str | None:
    base = get_settings().PUBLIC_API_URL
    host = urlparse(base).hostname or ""
    if host in ("localhost", "127.0.0.1") or host.endswith(".local"):
        return None  # Mollie cannot reach local URLs; use a tunnel in development (see README)
    return f"{base}/webhooks/mollie"


@router.post("/invoices/{invoice_id}/pay", response_model=S.PayResponse,
             dependencies=[Depends(rate_limit("pay", 10, 60))])
def pay_invoice(invoice_id: int, redirect_url: str | None = Query(None, max_length=1024),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.PayResponse:
    inv = _visible_invoice(db, invoice_id, user)
    if inv.customer_id != user.id:
        raise HTTPException(status_code=403, detail="Only the invoice owner can pay this invoice.")
    display = SR.invoice_display_status(inv)
    if display == InvoiceStatus.PAID.value:
        raise conflict("This invoice has already been paid.")
    if display not in {s.value for s in PAYABLE_INVOICE_STATUSES}:
        raise conflict(f"An invoice with status '{display}' cannot be paid.")
    target = _safe_redirect(redirect_url)
    now = utcnow()
    for p in reversed(inv.payments):  # reuse a still-open checkout instead of creating duplicates
        if p.status == PaymentStatus.OPEN.value and p.checkout_url and (p.expires_at is None or p.expires_at > now):
            return S.PayResponse(checkout_url=p.checkout_url, payment_id=p.provider_payment_id)
    provider = get_payment_provider()
    try:
        pp = provider.create_payment(
            amount=inv.total_amount, currency=inv.currency, description=f"Invoice {inv.invoice_number}",
            redirect_url=target, webhook_url=_webhook_url(),
            metadata={"invoice_id": inv.id, "invoice_number": inv.invoice_number},
            idempotency_key=f"sds-invoice-{inv.id}-attempt-{len(inv.payments) + 1}",
        )
    except PaymentProviderError as exc:
        logger.error("payment creation failed", extra={"extra_fields": {"invoice_id": inv.id, "error": str(exc)}})
        raise HTTPException(status_code=502, detail="Couldn't start the payment right now. Please try again.") from None
    if not pp.checkout_url:
        raise HTTPException(status_code=502, detail="Payment provider did not return a checkout URL.")
    db.add(Payment(invoice_id=inv.id, provider=provider.name, provider_payment_id=pp.id, status=pp.status,
                   amount=pp.amount, currency=pp.currency, checkout_url=pp.checkout_url, expires_at=pp.expires_at))
    db.commit()
    return S.PayResponse(checkout_url=pp.checkout_url, payment_id=pp.id)


async def _extract_payment_id(request: Request) -> tuple[str | None, bytes]:
    raw = await request.body()
    ctype = request.headers.get("content-type", "")
    try:
        if "application/json" in ctype:
            data = json.loads(raw or b"{}")
            # Classic JSON: {"id": "tr_..."}; next-gen events carry the payment in "entityId".
            return str(data.get("entityId") or data.get("id") or "") or None, raw
        values = parse_qs(raw.decode("utf-8"))
        return (values.get("id") or [None])[0], raw
    except (ValueError, UnicodeDecodeError):
        return None, raw


_MOLLIE_BODY = {"type": "object", "title": "MollieWebhookPayload", "required": ["id"],
                "properties": {"id": {"type": "string", "description": "Mollie payment id (tr_...)"}}}


@webhooks.post("/webhooks/mollie", status_code=200,
               openapi_extra={"requestBody": {"required": True, "content": {
                   "application/x-www-form-urlencoded": {"schema": _MOLLIE_BODY},
                   "application/json": {"schema": _MOLLIE_BODY}}}})
async def mollie_webhook(request: Request, db: Session = Depends(get_db)) -> Response:
    """Mollie posts only a payment id. We never trust the request: the payment is re-fetched from
    Mollie with our API key, validated against our records, and applied idempotently. Unknown ids get
    200 (Mollie recommends not revealing whether an id exists)."""
    payment_id, raw = await _extract_payment_id(request)
    if not verify_signature(raw, request.headers.get("x-mollie-signature")):
        raise HTTPException(status_code=401, detail="Invalid signature.")
    if not payment_id or len(payment_id) > 64:
        raise HTTPException(status_code=400, detail="Missing payment id.")
    payment = db.scalar(select(Payment).where(Payment.provider_payment_id == payment_id))
    if payment is None:
        return Response(status_code=200)
    try:
        pp = get_payment_provider().get_payment(payment_id)
    except PaymentProviderError as exc:
        # Non-2xx makes Mollie retry later.
        logger.warning("could not verify payment", extra={"extra_fields": {"payment_id": payment_id, "error": str(exc)}})
        return Response(status_code=503 if exc.transient else 200)
    apply_provider_payment(db, payment, pp)
    return Response(status_code=200)


def apply_provider_payment(db: Session, payment: Payment, pp) -> None:  # noqa: ANN001
    """Idempotent, order-independent state application. A paid invoice never moves back."""
    duplicate = False
    try:
        db.add(ProviderEvent(provider="mollie", event_key=f"{pp.id}:{pp.status}", resource_id=pp.id,
                             summary={"status": pp.status, "amount": f"{pp.amount:.2f}", "currency": pp.currency}))
        db.flush()
    except IntegrityError:
        db.rollback()  # duplicate delivery of the same state: still safe to re-apply below
        duplicate = True
        payment = db.get(Payment, payment.id)  # type: ignore[assignment]
    inv = db.get(Invoice, payment.invoice_id, with_for_update={"of": Invoice})  # lock only the invoice row
    assert inv is not None
    if payment.status != PaymentStatus.PAID.value:
        payment.status = pp.status
    if pp.status == PaymentStatus.PAID.value:
        meta_ok = str(pp.metadata.get("invoice_id")) == str(inv.id)
        amount_ok = pp.amount == inv.total_amount and pp.currency == inv.currency
        if not (meta_ok and amount_ok):
            logger.error("paid payment does not match invoice; not applied",
                         extra={"extra_fields": {"payment_id": pp.id, "invoice_id": inv.id,
                                                 "meta_ok": meta_ok, "amount_ok": amount_ok}})
            db.commit()
            return
        payment.paid_at = payment.paid_at or pp.paid_at or utcnow()
        if inv.status != InvoiceStatus.PAID.value:
            inv.status = InvoiceStatus.PAID.value
            inv.paid_at = payment.paid_at
            outbox.enqueue(db, outbox.REGISTER_PAYMENT, f"mb-payment-{payment.id}", {"payment_id": payment.id})
            N.notify(db, [inv.customer_id], type="success", title=f"Payment received for {inv.invoice_number}",
                     entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
            N.notify_staff(db, roles=(Role.ADMIN, Role.FINANCE), type="success",
                           title=f"Invoice {inv.invoice_number} paid", message=f"EUR {inv.total_amount:.2f}",
                           entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
    elif pp.status in (PaymentStatus.FAILED.value, PaymentStatus.EXPIRED.value, PaymentStatus.CANCELED.value):
        if inv.status != InvoiceStatus.PAID.value and not duplicate:
            N.notify(db, [inv.customer_id], type="alert", title=f"Payment for {inv.invoice_number} was not completed",
                     message="You can try again from your invoices page.", entity_type=NotificationEntity.INVOICE,
                     entity_id=inv.id)
    db.commit()
