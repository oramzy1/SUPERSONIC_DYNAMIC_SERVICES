"""ORM mapping of the LEGACY database schema shared with the previous backend.

Rules (so both backends can run against the same data, and switching back needs no change):
* Every table, column, type, length and nullability here mirrors the production database
  exactly - tests/test_legacy_schema.py checks this against a captured structure dump.
* This backend never creates, alters or drops tables, columns or enum types in production.
* Values written must be valid for the old backend too (enum labels, JSON shapes).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, JSONType, Money, UTCDateTime, pg_enum, utcnow
from app.enums import InvoiceStatus, InvoiceType, JobStatus, QuoteStatus, Role

USER_ROLE = pg_enum(Role, "userrole")
QUOTE_STATUS = pg_enum(QuoteStatus, "quoterequeststatus")
JOB_STATUS = pg_enum(JobStatus, "jobstatus")
INVOICE_STATUS = pg_enum(InvoiceStatus, "invoicestatus")
INVOICE_TYPE = pg_enum(InvoiceType, "invoicetype")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(USER_ROLE, nullable=False, default=Role.CUSTOMER.value)
    phone: Mapped[str | None] = mapped_column(String(50))
    profile_image_url: Mapped[str | None] = mapped_column(String(1024))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_anonymized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


# ─── Quotes ───────────────────────────────────────────────────


class QuoteRequest(Base):
    """A customer's request. Its id is the id the frontend uses for every /quotes/{id} call."""

    __tablename__ = "quote_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    move_type: Mapped[str] = mapped_column(String(100), nullable=False)
    address_from: Mapped[str] = mapped_column(Text, nullable=False)
    address_to: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    video_url: Mapped[str | None] = mapped_column(String(500))
    contact_name: Mapped[str | None] = mapped_column(String(255))
    company: Mapped[str | None] = mapped_column(String(255))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    contact_phone: Mapped[str | None] = mapped_column(String(50))
    move_date: Mapped[date | None] = mapped_column(Date)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    storage_size: Mapped[str | None] = mapped_column(String(50))
    freight_weight: Mapped[str | None] = mapped_column(String(50))
    additional_services: Mapped[list[str] | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(QUOTE_STATUS, nullable=False, default=QuoteStatus.PENDING.value)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)

    customer: Mapped[User] = relationship(lazy="joined")
    quote: Mapped["Quote | None"] = relationship(back_populates="request", uselist=False, lazy="selectin")


class Quote(Base):
    """The priced quote for a request (1:1, created when staff first prices the request)."""

    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    quote_request_id: Mapped[int] = mapped_column(ForeignKey("quote_requests.id"), unique=True, index=True,
                                                  nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    quote_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    total_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    valid_until: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    pdf_url: Mapped[str | None] = mapped_column(String(500))
    # [{"description": str, "quantity": int, "amount": "12.34"}]
    line_items: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType)
    moneybird_quote_id: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(QUOTE_STATUS, nullable=False)
    reject_reason: Mapped[str | None] = mapped_column(Text)
    rejected_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)

    request: Mapped[QuoteRequest] = relationship(back_populates="quote", lazy="joined")
    counter_offers: Mapped[list["QuoteCounterOffer"]] = relationship(
        back_populates="quote", order_by="QuoteCounterOffer.id", lazy="selectin")
    job: Mapped["Job | None"] = relationship(back_populates="quote", uselist=False, lazy="selectin")
    contract: Mapped["Contract | None"] = relationship(back_populates="quote", uselist=False, lazy="selectin")


class QuoteCounterOffer(Base):
    __tablename__ = "quote_counter_offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True, nullable=False)
    offered_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    quote: Mapped[Quote] = relationship(back_populates="counter_offers")
    offerer: Mapped[User] = relationship(lazy="joined")


# ─── Contracts ────────────────────────────────────────────────


class Contract(Base):
    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), unique=True, index=True, nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    contract_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_email: Mapped[str] = mapped_column(String(255), nullable=False)
    service_type: Mapped[str] = mapped_column(String(100), nullable=False)
    additional_services: Mapped[list[str] | None] = mapped_column(JSONType)
    move_date: Mapped[date | None] = mapped_column(Date)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    # Immutable JSON snapshot of the agreed terms; its SHA-256 is the document fingerprint.
    terms_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    signing_token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    decline_reason: Mapped[str | None] = mapped_column(Text)
    customer_signed_name: Mapped[str | None] = mapped_column(String(255))
    customer_signed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    customer_signed_ip: Mapped[str | None] = mapped_column(String(64))
    customer_user_agent: Mapped[str | None] = mapped_column(String(500))
    company_signed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    company_signed_name: Mapped[str | None] = mapped_column(String(255))
    company_signed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    pdf_key: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)

    quote: Mapped[Quote] = relationship(back_populates="contract", lazy="joined")


# ─── Jobs ─────────────────────────────────────────────────────


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), unique=True, nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(JOB_STATUS, nullable=False, default=JobStatus.CONFIRMED.value)
    scheduled_start: Mapped[datetime | None] = mapped_column(UTCDateTime)
    scheduled_end: Mapped[datetime | None] = mapped_column(UTCDateTime)
    crew_ids: Mapped[list[int] | None] = mapped_column(JSONType)  # kept in sync with jobs_crew
    dispatcher_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    tracking_token: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    photos: Mapped[list[str] | None] = mapped_column(JSONType)  # list of photo URLs
    notes: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)

    quote: Mapped[Quote] = relationship(back_populates="job", lazy="joined")
    customer: Mapped[User] = relationship(foreign_keys=[customer_id], lazy="joined")
    crew_links: Mapped[list["JobCrew"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobCrew.id", lazy="selectin")
    history: Mapped[list["JobStatusHistory"]] = relationship(
        back_populates="job", order_by="JobStatusHistory.id", lazy="selectin")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="job", order_by="Invoice.id", lazy="selectin")


class JobCrew(Base):
    __tablename__ = "jobs_crew"
    __table_args__ = (UniqueConstraint("job_id", "user_id", name="uq_jobs_crew_job_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    job: Mapped[Job] = relationship(back_populates="crew_links")
    user: Mapped[User] = relationship(lazy="joined")


class JobStatusHistory(Base):
    __tablename__ = "job_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(JOB_STATUS, nullable=False)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    job: Mapped[Job] = relationship(back_populates="history")


# ─── Invoices & payments ──────────────────────────────────────


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"), index=True)
    quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    invoice_type: Mapped[str] = mapped_column(INVOICE_TYPE, nullable=False, default=InvoiceType.STANDARD.value)
    total_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # incl. VAT
    status: Mapped[str] = mapped_column(INVOICE_STATUS, nullable=False, default=InvoiceStatus.DRAFT.value)
    moneybird_invoice_id: Mapped[str | None] = mapped_column(String(100))
    pdf_url: Mapped[str | None] = mapped_column(String(500))
    mollie_payment_id: Mapped[str | None] = mapped_column(String(100))  # latest payment attempt
    paid_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)

    job: Mapped[Job | None] = relationship(back_populates="invoices")
    quote: Mapped[Quote | None] = relationship(lazy="joined")
    customer: Mapped[User] = relationship(foreign_keys=[customer_id], lazy="joined")


class PaymentWebhook(Base):
    """Log + de-duplication of Mollie webhook deliveries: one row per (payment, status)."""

    __tablename__ = "payment_webhooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    webhook_id: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), nullable=False)
    payment_id: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    processed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


# ─── Support, contact, notifications ──────────────────────────


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class ContactMessage(Base):
    __tablename__ = "contact_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50))
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
