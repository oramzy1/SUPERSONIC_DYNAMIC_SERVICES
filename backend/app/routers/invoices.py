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
from app.models import Invoice, PaymentWebhook, User
from app.ratelimit import rate_limit
from app.services import accounting_sync
from app.services import notifications as N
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
    provider = get_payment_provider()
    if inv.mollie_payment_id:  # reuse a still-open checkout instead of creating a duplicate payment
        try:
            existing = provider.get_payment(inv.mollie_payment_id)
            if existing.status == PaymentStatus.OPEN.value and existing.checkout_url and (
                    existing.expires_at is None or existing.expires_at > utcnow()):
                return S.PayResponse(checkout_url=existing.checkout_url, payment_id=existing.id)
        except PaymentProviderError:
            pass  # fall through and create a new payment
    try:
        pp = provider.create_payment(
            amount=inv.total_amount, currency=get_settings().CURRENCY, description=f"Invoice {inv.invoice_number}",
            redirect_url=target, webhook_url=_webhook_url(),
            metadata={"invoice_id": inv.id, "invoice_number": inv.invoice_number},
            idempotency_key=f"sds-invoice-{inv.id}-after-{inv.mollie_payment_id or 'none'}",
        )
    except PaymentProviderError as exc:
        logger.error("payment creation failed", extra={"extra_fields": {"invoice_id": inv.id, "error": str(exc)}})
        raise HTTPException(status_code=502, detail="Couldn't start the payment right now. Please try again.") from None
    if not pp.checkout_url:
        raise HTTPException(status_code=502, detail="Payment provider did not return a checkout URL.")
    inv.mollie_payment_id = pp.id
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


@webhooks.post("/webhooks/mollie", status_code=200, dependencies=[Depends(rate_limit("mollie-webhook", 300, 60))],
               openapi_extra={"requestBody": {"required": True, "content": {
                   "application/x-www-form-urlencoded": {"schema": _MOLLIE_BODY},
                   "application/json": {"schema": _MOLLIE_BODY}}}})
async def mollie_webhook(request: Request, db: Session = Depends(get_db)) -> Response:
    """Mollie posts only a payment id. The request is never trusted: the payment is re-fetched
    from Mollie with our API key, matched to the invoice named in its metadata, validated, and
    applied idempotently (payment_webhooks de-duplicates each payment/status pair). Unknown ids
    get 200 (Mollie recommends not revealing whether an id exists)."""
    payment_id, raw = await _extract_payment_id(request)
    if not verify_signature(raw, request.headers.get("x-mollie-signature")):
        raise HTTPException(status_code=401, detail="Invalid signature.")
    if not payment_id or len(payment_id) > 64 or not payment_id.replace("_", "").isalnum():
        raise HTTPException(status_code=400, detail="Missing payment id.")
    try:
        pp = get_payment_provider().get_payment(payment_id)
    except PaymentProviderError as exc:
        # Non-2xx makes Mollie retry later; a permanent error (unknown id) is acknowledged.
        logger.warning("could not verify payment", extra={"extra_fields": {"payment_id": payment_id, "error": str(exc)}})
        return Response(status_code=503 if exc.transient else 200)
    try:
        invoice_id = int(pp.metadata.get("invoice_id"))
    except (TypeError, ValueError):
        return Response(status_code=200)
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        return Response(status_code=200)
    apply_provider_payment(db, inv, pp)
    return Response(status_code=200)


def apply_provider_payment(db: Session, inv: Invoice, pp) -> None:  # noqa: ANN001
    """Idempotent and order-independent. A paid invoice never moves back."""
    key = f"{pp.id}:{pp.status}"
    seen = db.scalar(select(PaymentWebhook).where(PaymentWebhook.webhook_id == key))
    record = seen or PaymentWebhook(webhook_id=key, invoice_id=inv.id, payment_id=pp.id, status=pp.status,
                                    processed=False)
    if seen is None:
        db.add(record)
        try:
            db.flush()
        except IntegrityError:  # concurrent duplicate delivery
            db.rollback()
            return
    inv = db.get(Invoice, inv.id, with_for_update={"of": Invoice})
    assert inv is not None
    if pp.status == PaymentStatus.PAID.value:
        amount_ok = pp.amount == inv.total_amount and pp.currency == get_settings().CURRENCY
        if not amount_ok:
            logger.error("paid payment does not match invoice; not applied",
                         extra={"extra_fields": {"payment_id": pp.id, "invoice_id": inv.id}})
            db.commit()
            return
        if inv.status != InvoiceStatus.PAID.value:
            inv.status = InvoiceStatus.PAID.value
            inv.paid_at = pp.paid_at or utcnow()
            inv.mollie_payment_id = pp.id
            N.notify(db, [inv.customer_id], type="success", title=f"Payment received for {inv.invoice_number}",
                     entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
            N.notify_staff(db, roles=(Role.ADMIN, Role.FINANCE), type="success",
                           title=f"Invoice {inv.invoice_number} paid", message=f"EUR {inv.total_amount:.2f}",
                           entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
            accounting_sync.kick()
    elif pp.status in (PaymentStatus.FAILED.value, PaymentStatus.EXPIRED.value, PaymentStatus.CANCELED.value):
        if inv.status != InvoiceStatus.PAID.value and seen is None:
            N.notify(db, [inv.customer_id], type="alert", title=f"Payment for {inv.invoice_number} was not completed",
                     message="You can try again from your invoices page.", entity_type=NotificationEntity.INVOICE,
                     entity_id=inv.id)
    record.processed = True
    db.commit()
