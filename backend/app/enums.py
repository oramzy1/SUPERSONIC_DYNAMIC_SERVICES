"""Central definitions of roles, statuses and allowed state transitions.

String values match exactly what the frontend renders/compares against.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    CREW = "crew"
    DISPATCHER = "dispatcher"
    FINANCE = "finance"
    ADMIN = "admin"


STAFF_ROLES = frozenset({Role.ADMIN, Role.DISPATCHER, Role.FINANCE})
OPERATIONS_ROLES = frozenset({Role.ADMIN, Role.DISPATCHER})  # quote pricing + job management
FINANCE_ROLES = frozenset({Role.ADMIN, Role.FINANCE})
SELF_REGISTER_ROLES = frozenset({Role.CUSTOMER, Role.CREW})


class QuoteStatus(StrEnum):
    PENDING = "pending"  # request submitted, not yet priced
    QUOTED = "quoted"  # priced by staff, awaiting customer
    COUNTER_OFFERED = "counter_offered"  # negotiation in progress
    ACCEPTED = "accepted"
    REJECTED = "rejected"


QUOTE_OPEN_STATUSES = frozenset({QuoteStatus.PENDING, QuoteStatus.QUOTED, QuoteStatus.COUNTER_OFFERED})


class OfferParty(StrEnum):
    CUSTOMER = "customer"
    COMPANY = "company"


class ContractStatus(StrEnum):
    SENT = "sent"
    CUSTOMER_SIGNED = "customer_signed"
    SIGNED = "signed"  # fully executed (customer + company)
    DECLINED = "declined"
    EXPIRED = "expired"


CONTRACT_TRANSITIONS: dict[ContractStatus, frozenset[ContractStatus]] = {
    ContractStatus.SENT: frozenset({ContractStatus.CUSTOMER_SIGNED, ContractStatus.DECLINED, ContractStatus.EXPIRED}),
    ContractStatus.CUSTOMER_SIGNED: frozenset({ContractStatus.SIGNED}),
    ContractStatus.SIGNED: frozenset(),
    ContractStatus.DECLINED: frozenset(),
    ContractStatus.EXPIRED: frozenset(),
}


class JobStatus(StrEnum):
    PENDING = "pending"  # created on quote acceptance, contract not fully signed yet
    CONFIRMED = "confirmed"  # contract fully signed
    SCHEDULED = "scheduled"  # date/crew planned
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


JOB_ACTIVE_STATUSES = frozenset({JobStatus.PENDING, JobStatus.CONFIRMED, JobStatus.SCHEDULED, JobStatus.IN_PROGRESS})

JOB_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.PENDING: frozenset({JobStatus.CONFIRMED, JobStatus.SCHEDULED, JobStatus.IN_PROGRESS, JobStatus.CANCELLED}),
    JobStatus.CONFIRMED: frozenset({JobStatus.SCHEDULED, JobStatus.IN_PROGRESS, JobStatus.CANCELLED}),
    JobStatus.SCHEDULED: frozenset({JobStatus.IN_PROGRESS, JobStatus.CANCELLED}),
    JobStatus.IN_PROGRESS: frozenset({JobStatus.COMPLETED, JobStatus.CANCELLED}),
    JobStatus.COMPLETED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}


class InvoiceStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"
    OVERDUE = "overdue"  # derived at read time from due_date; never stored
    CANCELLED = "cancelled"


PAYABLE_INVOICE_STATUSES = frozenset({InvoiceStatus.PENDING, InvoiceStatus.OVERDUE})


class InvoiceType(StrEnum):
    FINAL = "final"


class PaymentStatus(StrEnum):
    """Mirrors Mollie payment statuses."""

    OPEN = "open"
    PENDING = "pending"
    AUTHORIZED = "authorized"
    PAID = "paid"
    CANCELED = "canceled"
    EXPIRED = "expired"
    FAILED = "failed"


PAYMENT_FINAL_STATUSES = frozenset({PaymentStatus.PAID, PaymentStatus.CANCELED, PaymentStatus.EXPIRED, PaymentStatus.FAILED})


class UploadPurpose(StrEnum):
    QUOTE_MEDIA = "quote_media"  # quote videos and profile images share the generic endpoint
    JOB_PHOTO = "job_photo"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class NotificationEntity(StrEnum):
    QUOTE = "quote"
    JOB = "job"
    INVOICE = "invoice"
    CONTRACT = "contract"
    SUPPORT_TICKET = "support_ticket"
    ACCOUNT = "account"
