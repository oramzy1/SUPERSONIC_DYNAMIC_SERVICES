"""Business workflows spanning several records. Callers own the transaction (commit once).

Data model notes (legacy schema):
* quote_requests (what the customer asked) and quotes (the priced offer) are separate rows,
  1:1 via quotes.quote_request_id. The API always identifies a quote by its REQUEST id.
* Counter-offer "party" is derived from the offerer's role.
* Contract terms are frozen in contracts.terms_snapshot (JSON text); its SHA-256 is the
  document fingerprint shown on the PDF.
"""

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
from app.models import Contract, Invoice, Job, JobStatusHistory, Quote, QuoteRequest, User
from app.security import new_opaque_token
from app.services import notifications as N

TERMS_VERSION = "2026-01"
CONSENT_TEXT = ("I have reviewed the contract above and consent to sign it electronically, agreeing to the "
                "terms and conditions.")


def conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def number(prefix: str, ref_id: int) -> str:
    return f"{prefix}-{utcnow().year}-{ref_id:06d}"


def set_quote_status(req: QuoteRequest, value: QuoteStatus) -> None:
    """quote_requests.status and quotes.status are kept identical."""
    req.status = value.value
    if req.quote is not None:
        req.quote.status = value.value


# ─── Quotes ──────────────────────────────────────────────────


def party_of(user: User | None) -> OfferParty:
    return OfferParty.CUSTOMER if user is None or user.role == Role.CUSTOMER.value else OfferParty.COMPANY


def latest_offer_party(q: Quote | None) -> OfferParty | None:
    if q is None or not q.counter_offers:
        return None
    return party_of(q.counter_offers[-1].offerer)


def ensure_not_expired(req: QuoteRequest) -> None:
    q = req.quote
    if req.status == QuoteStatus.EXPIRED.value or (
            req.status == QuoteStatus.QUOTED.value and q is not None and q.valid_until < utcnow()):
        raise conflict("This quote has expired. Please request a new quote.")


def agreed_amount(q: Quote) -> Decimal:
    if q.status == QuoteStatus.COUNTER_OFFERED.value and q.counter_offers:
        return q.counter_offers[-1].amount
    return q.total_price


def contract_fingerprint(c: Contract) -> str:
    return hashlib.sha256(c.terms_snapshot.encode("utf-8")).hexdigest()


def contract_terms(c: Contract) -> dict:
    try:
        return json.loads(c.terms_snapshot)
    except (TypeError, ValueError):
        return {"text": c.terms_snapshot}


def accept_quote(db: Session, req: QuoteRequest, actor: User) -> tuple[Contract, Job]:
    s = get_settings()
    q = req.quote
    assert q is not None
    amount = agreed_amount(q)
    q.total_price = amount
    set_quote_status(req, QuoteStatus.ACCEPTED)
    customer = req.customer
    now = utcnow()
    snapshot = {
        "terms_version": TERMS_VERSION,
        "terms_url": f"{s.APP_ORIGIN}/terms",
        "company": s.COMPANY_NAME,
        "quote_number": q.quote_number,
        "customer_name": req.contact_name or customer.full_name,
        "customer_email": req.contact_email or customer.email,
        "service_type": req.move_type,
        "additional_services": list(req.additional_services or []),
        "address_from": req.address_from,
        "address_to": req.address_to,
        "move_date": req.move_date.isoformat() if req.move_date else None,
        "delivery_date": req.delivery_date.isoformat() if req.delivery_date else None,
        "amount": f"{amount:.2f}",
        "currency": s.CURRENCY,
        "consent_text": CONSENT_TEXT,
        "accepted_at": now.isoformat(),
    }
    contract = Contract(
        quote_id=q.id, customer_id=req.customer_id, contract_number=number("C", req.id),
        status=ContractStatus.SENT.value, customer_name=snapshot["customer_name"],
        customer_email=snapshot["customer_email"], service_type=req.move_type,
        additional_services=snapshot["additional_services"], move_date=req.move_date,
        delivery_date=req.delivery_date, amount=amount,
        terms_snapshot=json.dumps(snapshot, sort_keys=True, separators=(",", ":")),
        valid_until=now + timedelta(days=s.CONTRACT_VALID_DAYS), signing_token=new_opaque_token(24),
    )
    job = Job(quote_id=q.id, customer_id=req.customer_id, status=JobStatus.CONFIRMED.value,
              tracking_token=new_opaque_token(16), crew_ids=[], photos=[])
    db.add_all([contract, job])
    db.flush()
    db.add(JobStatusHistory(job_id=job.id, status=JobStatus.CONFIRMED.value, changed_by=actor.id,
                            notes="Job created from accepted quote"))
    N.notify(db, [req.customer_id], type="alert", title=f"Contract {contract.contract_number} ready to sign",
             message="Your quote was accepted. Please review and sign the contract.",
             entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    N.notify_staff(db, exclude=actor.id, type="success", title=f"Quote {q.quote_number} accepted",
                   message=f"Agreed amount EUR {amount:.2f}. Contract sent for signing.",
                   entity_type=NotificationEntity.QUOTE, entity_id=req.id)
    db.flush()
    db.refresh(q)
    return contract, job


# ─── Contracts ───────────────────────────────────────────────


def refresh_contract_expiry(c: Contract) -> bool:
    """Lazily expire unsigned contracts. Returns True if the status changed."""
    if c.status == ContractStatus.SENT.value and c.valid_until and c.valid_until < utcnow():
        c.status = ContractStatus.EXPIRED.value
        return True
    return False


# ─── Jobs ────────────────────────────────────────────────────


def crew_ids_of(job: Job) -> list[int]:
    ids = [link.user_id for link in job.crew_links]
    return ids or [int(i) for i in (job.crew_ids or [])]


def transition_job(db: Session, job: Job, new: JobStatus, actor_id: int, notes: str | None = None) -> None:
    current = JobStatus(job.status)
    if new == current:
        return
    if new not in JOB_TRANSITIONS[current]:
        raise conflict(f"Cannot change job status from '{current.value}' to '{new.value}'.")
    job.status = new.value
    if new == JobStatus.CANCELLED:
        job.cancelled_at = utcnow()
    db.add(JobStatusHistory(job_id=job.id, status=new.value, changed_by=actor_id, notes=notes))
    titles = {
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
    db.flush()
    db.refresh(job)


def create_final_invoice(db: Session, job: Job) -> Invoice:
    existing = next((i for i in job.invoices if i.invoice_type == InvoiceType.STANDARD.value
                     and i.status != InvoiceStatus.CANCELLED.value), None)
    if existing:
        return existing
    q = job.quote
    amount = q.contract.amount if q.contract else q.total_price
    inv = Invoice(customer_id=job.customer_id, job_id=job.id, quote_id=q.id, invoice_type=InvoiceType.STANDARD.value,
                  status=InvoiceStatus.DRAFT.value, total_amount=amount, invoice_number=number("INV", job.id))
    db.add(inv)
    db.flush()
    # Moneybird: picked up by the accounting reconciler (any invoice without moneybird_invoice_id).
    from app.services import accounting_sync

    accounting_sync.kick()
    N.notify(db, [job.customer_id], type="alert", title=f"Invoice {inv.invoice_number} is ready",
             message=f"Amount due: EUR {amount:.2f}", entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
    N.notify_staff(db, roles=(Role.ADMIN, Role.FINANCE), type="info", title=f"Invoice {inv.invoice_number} issued",
                   entity_type=NotificationEntity.INVOICE, entity_id=inv.id)
    return inv
