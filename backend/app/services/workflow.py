"""Business workflows spanning several records. Callers own the transaction (commit once)."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import utcnow
from app.enums import (
    JOB_TRANSITIONS,
    ContractStatus,
    InvoiceStatus,
    InvoiceType,
    JobStatus,
    NotificationEntity,
    OfferParty,
    QuoteStatus,
    Role,
)
from app.models import Contract, Invoice, Job, JobStatusHistory, Quote, User
from app.security import new_opaque_token
from app.services import notifications as N
from app.services import outbox

TERMS_VERSION = "2026-01"


def conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def assign_number(prefix: str, obj_id: int, created_year: int) -> str:
    return f"{prefix}-{created_year}-{obj_id:06d}"


# ─── Quotes ──────────────────────────────────────────────────


def latest_offer_party(q: Quote) -> str | None:
    return q.counter_offers[-1].party if q.counter_offers else None


def ensure_not_expired(q: Quote) -> None:
    if q.status == QuoteStatus.QUOTED.value and q.valid_until and q.valid_until < utcnow():
        raise conflict("This quote has expired. Please request a new quote.")


def agreed_amount(q: Quote) -> Decimal:
    if q.status == QuoteStatus.COUNTER_OFFERED.value and q.counter_offers:
        return q.counter_offers[-1].amount
    assert q.amount is not None
    return q.amount


def contract_fingerprint(c: Contract) -> str:
    doc = {
        "contract_number": c.contract_number, "customer_name": c.customer_name, "customer_email": c.customer_email,
        "service_type": c.service_type, "additional_services": c.additional_services or [],
        "address_from": c.address_from, "address_to": c.address_to,
        "move_date": c.move_date.isoformat() if c.move_date else None,
        "delivery_date": c.delivery_date.isoformat() if c.delivery_date else None,
        "amount": f"{c.amount:.2f}", "terms_version": c.terms_version,
    }
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def accept_quote(db: Session, q: Quote, actor: User) -> tuple[Contract, Job]:
    s = get_settings()
    now = utcnow()
    amount = agreed_amount(q)
    q.amount = amount
    q.status = QuoteStatus.ACCEPTED.value
    q.accepted_at = now
    q.accepted_by_id = actor.id

    customer = q.customer
    contract = Contract(
        quote_id=q.id, customer_id=q.customer_id, signing_token=new_opaque_token(24),
        status=ContractStatus.SENT.value,
        customer_name=q.contact_name or customer.full_name, customer_email=q.contact_email or customer.email,
        service_type=q.move_type, additional_services=list(q.additional_services or []),
        address_from=q.address_from, address_to=q.address_to, move_date=q.move_date, delivery_date=q.delivery_date,
        amount=amount, valid_until=now + timedelta(days=s.CONTRACT_VALID_DAYS), terms_version=TERMS_VERSION,
        document_sha256="pending",
    )
    db.add(contract)
    job = Job(quote_id=q.id, customer_id=q.customer_id, status=JobStatus.PENDING.value,
              tracking_token=new_opaque_token(16))
    db.add(job)
    db.flush()
    contract.contract_number = assign_number("C", contract.id, now.year)
    contract.document_sha256 = contract_fingerprint(contract)
    job.history.append(JobStatusHistory(status=JobStatus.PENDING.value, notes="Job created from accepted quote",
                                        changed_by_id=actor.id))
    q.contract = contract
    q.job = job
    N.notify(db, [q.customer_id], type="alert", title=f"Contract {contract.contract_number} ready to sign",
             message="Your quote was accepted. Please review and sign the contract.",
             entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    N.notify_staff(db, exclude=actor.id, type="success", title=f"Quote {q.quote_number} accepted",
                   message=f"Agreed amount EUR {amount:.2f}. Contract sent for signing.",
                   entity_type=NotificationEntity.QUOTE, entity_id=q.id)
    return contract, job


def actor_party(user: User) -> OfferParty:
    return OfferParty.CUSTOMER if user.role == Role.CUSTOMER.value else OfferParty.COMPANY


# ─── Contracts ───────────────────────────────────────────────


def refresh_contract_expiry(c: Contract) -> bool:
    """Lazily expire unsigned contracts. Returns True if the status changed."""
    if c.status == ContractStatus.SENT.value and c.valid_until and c.valid_until < utcnow():
        c.status = ContractStatus.EXPIRED.value
        return True
    return False


# ─── Jobs ────────────────────────────────────────────────────


def transition_job(db: Session, job: Job, new: JobStatus, actor: User | None, notes: str | None = None) -> None:
    current = JobStatus(job.status)
    if new == current:
        return
    if new not in JOB_TRANSITIONS[current]:
        raise conflict(f"Cannot change job status from '{current.value}' to '{new.value}'.")
    now = utcnow()
    job.status = new.value
    if new == JobStatus.IN_PROGRESS:
        job.started_at = now
    elif new == JobStatus.COMPLETED:
        job.completed_at = now
    elif new == JobStatus.CANCELLED:
        job.cancelled_at = now
    job.history.append(JobStatusHistory(status=new.value, notes=notes, changed_by_id=actor.id if actor else None))
    titles = {
        JobStatus.CONFIRMED: "Your move is confirmed",
        JobStatus.SCHEDULED: "Your move has been scheduled",
        JobStatus.IN_PROGRESS: "Your move has started",
        JobStatus.COMPLETED: "Your move is completed",
        JobStatus.CANCELLED: "Your move was cancelled",
    }
    if new in titles:
        N.notify(db, [job.customer_id], type="alert" if new == JobStatus.CANCELLED else "info",
                 title=f"{titles[new]} (job #{job.id})", message=notes,
                 entity_type=NotificationEntity.JOB, entity_id=job.id)
    if new == JobStatus.COMPLETED:
        create_final_invoice(db, job)


def create_final_invoice(db: Session, job: Job) -> Invoice:
    existing = next((i for i in job.invoices if i.invoice_type == InvoiceType.FINAL.value), None)
    if existing:
        return existing
    s = get_settings()
    q = job.quote
    amount = q.contract.amount if q.contract else q.amount
    if amount is None:
        raise conflict("Cannot invoice a job without an agreed price.")
    now = utcnow()
    inv = Invoice(customer_id=job.customer_id, job_id=job.id, quote_id=q.id, invoice_type=InvoiceType.FINAL.value,
                  status=InvoiceStatus.PENDING.value, total_amount=amount, currency=s.CURRENCY,
                  due_date=(now + timedelta(days=s.INVOICE_DUE_DAYS)).date())
    db.add(inv)
    db.flush()
    inv.invoice_number = assign_number("INV", inv.id, now.year)
    job.invoices.append(inv)
    outbox.enqueue(db, outbox.SYNC_INVOICE, f"mb-invoice-{inv.id}", {"invoice_id": inv.id})
    N.notify(db, [job.customer_id], type="alert", title=f"Invoice {inv.invoice_number} is ready",
             message=f"Amount due: EUR {amount:.2f}", entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
    N.notify_staff(db, roles=(Role.ADMIN, Role.FINANCE), type="info", title=f"Invoice {inv.invoice_number} issued",
                   entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
    return inv
