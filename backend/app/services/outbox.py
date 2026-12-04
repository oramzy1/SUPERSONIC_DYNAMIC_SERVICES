"""Durable outbox for provider synchronisation (Moneybird).

Jobs are inserted in the same transaction as the business change that requires them (so they
are never lost), then processed by a background worker with lease-based claiming, exponential
backoff for transient failures, and a dead-letter state (`failed`) after OUTBOX_MAX_ATTEMPTS or a
permanent error. Handlers are idempotent: they persist external ids immediately and skip steps
that already happened, so a retry after a crash does not create duplicates."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db import utcnow
from app.enums import OutboxStatus
from app.models import Invoice, OutboxJob, Payment, User
from app.services.accounting import AccountingError, ContactData, InvoiceLine, get_accounting_provider

logger = logging.getLogger("sds.outbox")

LEASE = timedelta(minutes=5)
SYNC_INVOICE = "moneybird.sync_invoice"
REGISTER_PAYMENT = "moneybird.register_payment"


def enqueue(db: Session, kind: str, dedupe_key: str, payload: dict[str, Any]) -> None:
    """Add a job unless one with the same dedupe key exists. Caller commits."""
    if get_settings().ACCOUNTING_PROVIDER == "disabled" and kind.startswith("moneybird."):
        return
    if db.scalar(select(OutboxJob.id).where(OutboxJob.dedupe_key == dedupe_key)) is None:
        db.add(OutboxJob(kind=kind, dedupe_key=dedupe_key, payload=payload, status=OutboxStatus.PENDING.value,
                         next_attempt_at=utcnow()))


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(30 * (2 ** max(attempts - 1, 0)), 6 * 3600))


# ─── Handlers ────────────────────────────────────────────────


def _sync_invoice(db: Session, payload: dict[str, Any]) -> None:
    provider = get_accounting_provider()
    if provider is None:
        return
    invoice = db.get(Invoice, payload["invoice_id"])
    if invoice is None:
        return
    customer = db.get(User, invoice.customer_id)
    assert customer is not None
    if not customer.moneybird_contact_id:
        quote = invoice.quote
        customer.moneybird_contact_id = provider.ensure_contact(ContactData(
            customer_ref=f"SDS-{customer.id}",
            full_name=(quote.contact_name if quote and quote.contact_name else customer.full_name),
            email=(quote.contact_email if quote and quote.contact_email else customer.email),
            phone=(quote.contact_phone if quote and quote.contact_phone else customer.phone),
            company=quote.company if quote else None,
        ))
        db.commit()
    if not invoice.moneybird_invoice_id:
        description = f"{invoice.quote.move_type if invoice.quote else 'Service'} - {invoice.invoice_number}"
        invoice.moneybird_invoice_id = provider.create_sales_invoice(
            contact_id=customer.moneybird_contact_id, reference=invoice.invoice_number or str(invoice.id),
            lines=[InvoiceLine(description=description, price_incl_vat=invoice.total_amount)],
        )
        db.commit()  # persist immediately: a retry must never create a second sales invoice
    if invoice.moneybird_synced_at is None:
        provider.finalize_sales_invoice(invoice.moneybird_invoice_id)
        invoice.moneybird_synced_at = utcnow()
        db.commit()


def _register_payment(db: Session, payload: dict[str, Any]) -> None:
    provider = get_accounting_provider()
    if provider is None:
        return
    payment = db.get(Payment, payload["payment_id"])
    if payment is None or payment.moneybird_payment_id:
        return
    invoice = db.get(Invoice, payment.invoice_id)
    assert invoice is not None
    if not invoice.moneybird_invoice_id or invoice.moneybird_synced_at is None:
        raise AccountingError("invoice not yet synced to Moneybird", transient=True)
    payment.moneybird_payment_id = provider.register_payment(
        invoice_id=invoice.moneybird_invoice_id, amount=payment.amount,
        payment_date=(payment.paid_at or utcnow()).date(), transaction_id=payment.provider_payment_id,
    )
    db.commit()


HANDLERS: dict[str, Callable[[Session, dict[str, Any]], None]] = {
    SYNC_INVOICE: _sync_invoice,
    REGISTER_PAYMENT: _register_payment,
}


# ─── Processing ──────────────────────────────────────────────


def _claim(factory: sessionmaker[Session]) -> int | None:
    with factory() as db:
        now = utcnow()
        q = (select(OutboxJob).where(OutboxJob.status == OutboxStatus.PENDING.value, OutboxJob.next_attempt_at <= now)
             .order_by(OutboxJob.id).limit(1))
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            q = q.with_for_update(skip_locked=True)
        job = db.scalar(q)
        if job is None:
            return None
        job.next_attempt_at = now + LEASE  # lease: other workers skip it while we run
        job.attempts += 1
        db.commit()
        return job.id


def process_due_jobs(factory: sessionmaker[Session], limit: int = 50) -> int:
    processed = 0
    max_attempts = get_settings().OUTBOX_MAX_ATTEMPTS
    for _ in range(limit):
        job_id = _claim(factory)
        if job_id is None:
            break
        processed += 1
        with factory() as db:
            job = db.get(OutboxJob, job_id)
            assert job is not None
            kind, payload, attempts = job.kind, dict(job.payload), job.attempts
            handler = HANDLERS.get(kind)
            try:
                if handler is None:
                    raise AccountingError(f"unknown job kind {kind}", transient=False)
                handler(db, payload)
            except AccountingError as exc:
                db.rollback()
                job = db.get(OutboxJob, job_id)
                assert job is not None
                job.last_error = str(exc)[:1000]
                if not exc.transient or attempts >= max_attempts:
                    job.status = OutboxStatus.FAILED.value
                    logger.error("outbox job failed permanently",
                                 extra={"extra_fields": {"job_id": job_id, "kind": kind, "error": str(exc)[:300]}})
                else:
                    job.next_attempt_at = utcnow() + backoff(attempts)
                    logger.warning("outbox job will retry",
                                   extra={"extra_fields": {"job_id": job_id, "kind": kind, "attempts": attempts}})
                db.commit()
                continue
            except Exception as exc:  # noqa: BLE001 - unexpected bug: retry with backoff, never crash the worker
                db.rollback()
                job = db.get(OutboxJob, job_id)
                assert job is not None
                job.last_error = f"{exc.__class__.__name__}: {str(exc)[:500]}"
                job.status = OutboxStatus.FAILED.value if attempts >= max_attempts else OutboxStatus.PENDING.value
                job.next_attempt_at = utcnow() + backoff(attempts)
                logger.exception("outbox job crashed", extra={"extra_fields": {"job_id": job_id, "kind": kind}})
                db.commit()
                continue
            job = db.get(OutboxJob, job_id)
            assert job is not None
            job.status = OutboxStatus.DONE.value
            job.last_error = None
            db.commit()
    return processed


class OutboxWorker:
    def __init__(self, factory: sessionmaker[Session], poll_seconds: int) -> None:
        self.factory = factory
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="outbox-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                process_due_jobs(self.factory)
            except Exception:  # noqa: BLE001
                logger.exception("outbox worker loop error")
            self._stop.wait(self.poll_seconds)
