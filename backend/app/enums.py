"""Roles, statuses and allowed state transitions.

The values are those of the legacy Postgres enum types shared with the previous backend
(userrole, quoterequeststatus, jobstatus, invoicestatus, invoicetype). Never add a value
here that the database enum does not contain: both backends must be able to read every row.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):  # pg enum "userrole"
    CUSTOMER = "customer"
    ADMIN = "admin"
    DISPATCHER = "dispatcher"
    CREW = "crew"
    FINANCE = "finance"


STAFF_ROLES = frozenset({Role.ADMIN, Role.DISPATCHER, Role.FINANCE})
OPERATIONS_ROLES = frozenset({Role.ADMIN, Role.DISPATCHER})  # quote pricing + job management
FINANCE_ROLES = frozenset({Role.ADMIN, Role.FINANCE})
SELF_REGISTER_ROLES = frozenset({Role.CUSTOMER, Role.CREW})


class QuoteStatus(StrEnum):  # pg enum "quoterequeststatus" (used by quote_requests and quotes)
    PENDING = "pending"
    REVIEWED = "reviewed"  # legacy value; never set by this backend
    QUOTED = "quoted"
    COUNTER_OFFERED = "counter_offered"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"


QUOTE_OPEN_STATUSES = frozenset({QuoteStatus.PENDING, QuoteStatus.REVIEWED, QuoteStatus.QUOTED,
                                 QuoteStatus.COUNTER_OFFERED})


class OfferParty(StrEnum):
    """Derived from the offerer's role (the legacy table has no party column)."""

    CUSTOMER = "customer"
    COMPANY = "company"


class ContractStatus(StrEnum):  # contracts.status is a plain varchar
    SENT = "sent"
    CUSTOMER_SIGNED = "customer_signed"
    SIGNED = "signed"
    DECLINED = "declined"
    EXPIRED = "expired"


class JobStatus(StrEnum):  # pg enum "jobstatus"
    CONFIRMED = "confirmed"  # created when the quote is accepted
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


JOB_ACTIVE_STATUSES = frozenset({JobStatus.CONFIRMED, JobStatus.IN_PROGRESS})

JOB_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.CONFIRMED: frozenset({JobStatus.IN_PROGRESS, JobStatus.CANCELLED}),
    JobStatus.IN_PROGRESS: frozenset({JobStatus.COMPLETED, JobStatus.CANCELLED}),
    JobStatus.COMPLETED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}


class InvoiceStatus(StrEnum):  # pg enum "invoicestatus"
    DRAFT = "draft"
    SENT = "sent"
    PAID = "paid"
    CANCELLED = "cancelled"
    OVERDUE = "overdue"


# "draft" is what the frontend's Pay button expects for a new invoice.
PAYABLE_INVOICE_STATUSES = frozenset({InvoiceStatus.DRAFT, InvoiceStatus.SENT, InvoiceStatus.OVERDUE})


class InvoiceType(StrEnum):  # pg enum "invoicetype"
    STANDARD = "standard"
    CANCELLATION = "cancellation"


class PaymentStatus(StrEnum):
    """Mollie payment statuses (stored in payment_webhooks.status, a varchar)."""

    OPEN = "open"
    PENDING = "pending"
    AUTHORIZED = "authorized"
    PAID = "paid"
    CANCELED = "canceled"
    EXPIRED = "expired"
    FAILED = "failed"


class UploadPurpose(StrEnum):
    QUOTE_MEDIA = "quote_media"
    JOB_PHOTO = "job_photo"


class NotificationEntity(StrEnum):
    QUOTE = "quote"
    JOB = "job"
    INVOICE = "invoice"
    CONTRACT = "contract"
    SUPPORT_TICKET = "support_ticket"
    ACCOUNT = "account"
