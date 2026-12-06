"""Moneybird reconciler: keeps Moneybird in step with the invoices table, using no extra tables.

Each pass:
1. Every invoice without `moneybird_invoice_id` (and not cancelled): find or create the
   Moneybird contact (by customer_id "SDS-<user id>"), find the sales invoice by reference or
   create it, store its id, and mark it sent ("Manual" delivery: Moneybird does not e-mail).
2. Recently created or recently paid invoices that have a Moneybird id: if Moneybird still shows
   them as draft, mark them sent; if they are paid here but not in Moneybird, register the payment.

Every step first asks Moneybird for the current state, so passes are idempotent: a crash or an
outage simply means the next pass finishes the work. Transient errors are retried on the next
pass; permanent errors are logged and retried with backoff (in memory) to avoid hammering the API.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import utcnow
from app.enums import InvoiceStatus
from app.models import Invoice, User
from app.services.accounting import AccountingError, ContactData, InvoiceLine, get_accounting_provider

logger = logging.getLogger("sds.accounting")

RECHECK_WINDOW = timedelta(days=30)
BATCH = 50

_wake = threading.Event()
_backoff: dict[int, tuple[int, float]] = {}  # invoice id -> (failures, retry-after monotonic time)
_settled: set[int] = set()  # invoice ids already confirmed fully in sync during this process


def kick() -> None:
    """Ask the worker to run a pass soon (e.g. right after an invoice is created or paid)."""
    _wake.set()


def _blocked(invoice_id: int) -> bool:
    entry = _backoff.get(invoice_id)
    return entry is not None and entry[1] > time.monotonic()


def _failed(invoice_id: int, exc: Exception) -> None:
    failures = _backoff.get(invoice_id, (0, 0.0))[0] + 1
    delay = min(60 * (2 ** (failures - 1)), 6 * 3600)
    _backoff[invoice_id] = (failures, time.monotonic() + delay)
    level = logging.WARNING if getattr(exc, "transient", True) else logging.ERROR
    logger.log(level, "moneybird sync failed", extra={"extra_fields": {
        "invoice_id": invoice_id, "failures": failures, "retry_in_s": delay, "error": str(exc)[:300]}})


def _contact_for(inv: Invoice) -> ContactData:
    customer: User = inv.customer
    req = inv.quote.request if inv.quote else None
    return ContactData(
        customer_ref=f"SDS-{customer.id}",
        full_name=(req.contact_name if req and req.contact_name else customer.full_name),
        email=(req.contact_email if req and req.contact_email else customer.email),
        phone=(req.contact_phone if req and req.contact_phone else customer.phone),
        company=req.company if req else None,
    )


def sync_invoice(db: Session, inv: Invoice) -> None:
    provider = get_accounting_provider()
    if provider is None:
        return
    if not inv.moneybird_invoice_id:
        contact_id = provider.ensure_contact(_contact_for(inv))
        existing = provider.find_sales_invoice(contact_id=contact_id, reference=inv.invoice_number)
        if existing is None:
            service = inv.quote.request.move_type if inv.quote else "Service"
            existing = provider.create_sales_invoice(
                contact_id=contact_id, reference=inv.invoice_number,
                lines=[InvoiceLine(description=f"{service} - {inv.invoice_number}", price_incl_vat=inv.total_amount)],
            )
        inv.moneybird_invoice_id = existing
        db.commit()  # persist immediately; the reference lookup above covers a crash before this
    state = provider.sales_invoice_state(inv.moneybird_invoice_id)
    if state == "draft":
        provider.finalize_sales_invoice(inv.moneybird_invoice_id)
        state = "open"
    if inv.status == InvoiceStatus.PAID.value and state != "paid":
        provider.register_payment(invoice_id=inv.moneybird_invoice_id, amount=inv.total_amount,
                                  payment_date=(inv.paid_at or utcnow()).date(),
                                  transaction_id=inv.mollie_payment_id or inv.invoice_number)
        state = "paid"
    if state == "paid" or (inv.status != InvoiceStatus.PAID.value and state not in ("", "draft")):
        if state == "paid":
            _settled.add(inv.id)


def run_pass(factory: sessionmaker[Session]) -> int:
    if get_accounting_provider() is None:
        return 0
    since = utcnow() - RECHECK_WINDOW
    with factory() as db:
        rows = db.scalars(
            select(Invoice).where(
                Invoice.status != InvoiceStatus.CANCELLED.value,
                or_(Invoice.moneybird_invoice_id.is_(None),
                    Invoice.created_at >= since,
                    Invoice.paid_at >= since),
            ).order_by(Invoice.id).limit(500)
        ).unique().all()
        todo = [i for i in rows if i.id not in _settled and not _blocked(i.id)][:BATCH]
        done = 0
        for inv in todo:
            try:
                sync_invoice(db, inv)
                _backoff.pop(inv.id, None)
                done += 1
            except AccountingError as exc:
                db.rollback()
                _failed(inv.id, exc)
            except Exception as exc:  # noqa: BLE001 - never let one invoice stop the loop
                db.rollback()
                logger.exception("moneybird sync crashed", extra={"extra_fields": {"invoice_id": inv.id}})
                _failed(inv.id, exc)
        return done


def reset_state() -> None:
    """Tests only."""
    _backoff.clear()
    _settled.clear()


class AccountingWorker:
    def __init__(self, factory: sessionmaker[Session], poll_seconds: int) -> None:
        self.factory = factory
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="moneybird-sync", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        _wake.set()
        self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                run_pass(self.factory)
            except Exception:  # noqa: BLE001
                logger.exception("moneybird worker loop error")
            _wake.wait(self.poll_seconds)
            _wake.clear()
