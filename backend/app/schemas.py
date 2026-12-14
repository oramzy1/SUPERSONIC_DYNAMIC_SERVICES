"""Request/response schemas.

Field names, optionality and nesting mirror `src/lib/api-types.ts` (primary contract) and the
legacy OpenAPI (secondary). Money is `Decimal`, serialised as a JSON string (e.g. "1250.00"),
which is what the frontend types declare (`amount: string`, `total_price: string`, ...)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, field_validator

MAX_MONEY = Decimal("1000000")


def _money(v: Decimal) -> Decimal:
    if v <= 0:
        raise ValueError("must be greater than 0")
    if v > MAX_MONEY:
        raise ValueError("is too large")
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _display_url(v: str | None) -> str | None:
    from app.services.uploads import display_url

    return display_url(v)


def _display_urls(v: list[Any] | None) -> list[Any] | None:
    return [(_display_url(x) if isinstance(x, str) else x) for x in v] if v else v


# Stored file URL as served to the browser (legacy raw-R2 URLs rewritten to /uploads/...).
FileUrl = Annotated[str | None, AfterValidator(_display_url)]
FileUrls = Annotated[list[Any] | None, AfterValidator(_display_urls)]


# Accepts JSON numbers or numeric strings (frontend sends both), rejects <= 0.
MoneyIn = Annotated[Decimal, Field(allow_inf_nan=False), AfterValidator(_money)]


def _strip(v: str | None) -> str | None:
    return v.strip() if isinstance(v, str) else v


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MessageResponse(BaseModel):
    message: str


# ─── Health ───────────────────────────────────────────────────


class HealthResponse(BaseModel):
    status: str
    database: str
    version: str


# ─── Auth ─────────────────────────────────────────────────────


class RegisterRequest(BaseModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    password_confirmation: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    # Sent by the crew registration page. Only "customer" and "crew" may be self-assigned.
    role: str | None = None

    _strip_name = field_validator("full_name", "phone")(_strip)


class RegisterResponse(BaseModel):
    user_id: int
    role: str
    access_token: str
    refresh_token: str


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)


class LoginResponse(BaseModel):
    role: str
    access_token: str
    refresh_token: str


class RefreshRequest(BaseModel):
    refresh_token: str = Field(max_length=512)


class RefreshResponse(BaseModel):
    access_token: str
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    message: str


class ResetPasswordRequest(BaseModel):
    token: str = Field(max_length=512)
    new_password: str = Field(min_length=8, max_length=128)
    password_confirmation: str = Field(min_length=8, max_length=128)


class ResetPasswordResponse(BaseModel):
    message: str


# ─── Account ──────────────────────────────────────────────────


class ProfileResponse(Out):
    id: int
    email: str
    full_name: str
    phone: str | None
    profile_image_url: FileUrl
    role: str
    is_active: bool
    is_anonymized: bool
    created_at: datetime


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    profile_image_url: str | None = Field(default=None, max_length=1024)


class RoleUpdateRequest(BaseModel):
    role: str = Field(min_length=1, max_length=50)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class PersonalDataExport(BaseModel):
    email: str
    full_name: str
    phone: str | None
    quotes: list[Any]
    jobs: list[Any]
    invoices: list[Any]
    support_tickets: list[Any]
    created_at: datetime


class DeleteResponse(BaseModel):
    message: str


class DashboardQuote(BaseModel):
    id: int
    quote_number: str
    amount: Decimal | None = None
    status: str
    valid_until: datetime | None = None
    pdf_url: str | None = None
    job_id: int | None = None
    invoice_id: int | None = None


class DashboardInvoice(BaseModel):
    id: int
    invoice_number: str
    total_amount: Decimal
    status: str
    invoice_type: str
    pdf_url: str | None = None
    payment_url: str | None = None
    job_id: int | None = None
    quote_id: int | None = None
    quote_number: str | None = None


class UserDashboardJob(BaseModel):
    id: int
    status: str
    tracking_token: str
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    photos: list[Any] | None = None
    crew_members: list[Any] = []
    quote_id: int | None = None
    quote_number: str | None = None
    invoice_id: int | None = None


class UserDashboardResponse(BaseModel):
    quotes: list[DashboardQuote]
    invoices: list[DashboardInvoice]
    jobs: list[UserDashboardJob]


# ─── Admin dashboard ──────────────────────────────────────────


class DashboardJob(BaseModel):
    id: int
    customer_name: str
    status: str
    scheduled_start: datetime | None = None
    address_from: str | None = None
    address_to: str | None = None


class DashboardResponse(BaseModel):
    today_jobs: list[DashboardJob]
    upcoming_jobs: list[DashboardJob]
    overdue_jobs: list[DashboardJob]
    total_active: int


# ─── Uploads ──────────────────────────────────────────────────


class PresignedUrlResponse(BaseModel):
    url: str = Field(description="Signed URL: PUT the raw file bytes here with the same Content-Type. "
                     "The URL without its query string is the permanent file URL.")
    fields: dict[str, Any] | None = None


# ─── Quotes ───────────────────────────────────────────────────


class QuoteRequestCreate(BaseModel):
    move_type: str = Field(min_length=1, max_length=100)
    address_from: str = Field(min_length=3, max_length=1000)
    address_to: str = Field(min_length=3, max_length=1000)
    description: str = Field(min_length=15, max_length=10000)
    video_url: str | None = Field(default=None, max_length=1024)
    contact_name: str | None = Field(default=None, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=50)
    move_date: date | None = None
    delivery_date: date | None = None
    storage_size: str | None = Field(default=None, max_length=100)
    freight_weight: str | None = Field(default=None, max_length=100)
    additional_services: list[Annotated[str, Field(max_length=100)]] | None = Field(default=None, max_length=30)

    _strip_fields = field_validator("move_type", "address_from", "address_to", "description")(_strip)

    @field_validator("video_url", "contact_name", "company", "contact_email", "contact_phone",
                     "storage_size", "freight_weight", mode="before")
    @classmethod
    def _empty_to_none(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v.strip() if isinstance(v, str) else v


class QuoteRequestResponse(BaseModel):
    id: int
    move_type: str
    address_from: str
    address_to: str
    description: str
    video_url: FileUrl = None
    contact_name: str | None = None
    company: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    move_date: date | None = None
    delivery_date: date | None = None
    storage_size: str | None = None
    freight_weight: str | None = None
    additional_services: list[str] | None = None
    status: str
    created_at: datetime


class QuoteLineItemIn(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    quantity: int = Field(default=1, ge=1, le=10000)
    amount: MoneyIn  # unit price


class QuoteLineItemOut(BaseModel):
    description: str
    quantity: int
    amount: Decimal  # unit price


class QuoteCounterOfferResponse(BaseModel):
    id: int
    offered_by: int
    offered_by_name: str | None = None
    amount: Decimal
    message: str | None = None
    created_at: datetime


class QuoteResponse(BaseModel):
    id: int
    quote_number: str | None
    total_price: Decimal | None
    amount: Decimal | None
    valid_until: datetime | None
    status: str
    pdf_url: str | None = None
    line_items: list[QuoteLineItemOut] = []
    quote_request_id: int | None = None
    job_id: int | None = None
    tracking_token: str | None = None
    contract_id: int | None = None
    contract_status: str | None = None
    invoice_id: int | None = None
    invoice_number: str | None = None
    invoice_status: str | None = None
    counter_offers: list[QuoteCounterOfferResponse] = []


class QuoteListItem(QuoteResponse):
    """`GET /quotes` row. The frontend reads the same endpoint both as `QuoteResponse[]` and as
    `QuoteRequestResponse[]`, so each row carries the union of both shapes (same id)."""

    move_type: str
    address_from: str
    address_to: str
    description: str
    video_url: FileUrl = None
    contact_name: str | None = None
    company: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    move_date: date | None = None
    delivery_date: date | None = None
    storage_size: str | None = None
    freight_weight: str | None = None
    additional_services: list[str] | None = None
    created_at: datetime


class QuoteGenerateRequest(BaseModel):
    amount: MoneyIn
    valid_until_days: int = Field(default=14, ge=1, le=90)
    line_items: list[QuoteLineItemIn] | None = Field(default=None, max_length=100)


class QuoteCounterRequest(BaseModel):
    amount: MoneyIn
    message: str | None = Field(default=None, max_length=2000)


class QuoteRejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class QuoteAcceptResponse(BaseModel):
    contract_id: int
    contract_status: str
    signing_token: str | None = None
    message: str = "Quote accepted. Contract sent for signing."
    job_id: int | None = None


class QuoteRejectResponse(BaseModel):
    quote_id: int
    status: str
    message: str
    reason: str | None = None


# ─── Contracts ────────────────────────────────────────────────


class SignatureInfo(BaseModel):
    name: str | None = None
    at: datetime | None = None


class CompanySignatureInfo(SignatureInfo):
    by: int | None = None


class ContractResponse(BaseModel):
    id: int
    contract_number: str
    status: str
    customer_name: str = ""
    customer_email: str = ""
    service_type: str
    additional_services: list[str] = []
    move_date: date | None = None
    delivery_date: date | None = None
    amount: Decimal
    valid_until: datetime | None = None
    customer_signed: SignatureInfo
    company_signed: CompanySignatureInfo
    terms_url: str
    created_at: datetime
    contract_url: str | None = None


class ContractSignRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    consent: bool = Field(description="Must be true to sign the contract")


class ContractDeclineRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


# ─── Jobs ─────────────────────────────────────────────────────


class CrewMemberInfo(BaseModel):
    id: int
    full_name: str
    phone: str | None = None
    profile_image_url: FileUrl = None


class CustomerContactInfo(BaseModel):
    full_name: str
    phone: str | None = None
    email: str | None = None
    company: str | None = None


class JobResponse(BaseModel):
    id: int
    status: str
    tracking_token: str
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    crew_ids: list[int] | None = None
    dispatcher_id: int | None = None
    photos: FileUrls = None
    crew_members: list[CrewMemberInfo] = []
    move_from: str | None = None
    move_to: str | None = None
    move_date: date | None = None
    delivery_date: date | None = None
    customer_contact: CustomerContactInfo | None = None
    quote_id: int | None = None
    quote_number: str | None = None
    invoice_id: int | None = None
    invoice_number: str | None = None
    invoice_status: str | None = None
    contract_id: int | None = None
    contract_status: str | None = None
    contract_url: str | None = None


class JobDetailResponse(JobResponse):
    notes: str | None = None


class JobAssignmentRequest(BaseModel):
    crew_ids: list[int] | None = Field(default=None, max_length=50)
    dispatcher_id: int | None = None


class JobUnassignRequest(BaseModel):
    user_id: int | None = None
    unassign_dispatcher: bool = False


class JobUpdateRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)


class StatusUpdateRequest(BaseModel):
    status: str = Field(pattern=r"^(in_progress|completed)$")
    notes: str | None = Field(default=None, max_length=2000)


class ScheduleRequest(BaseModel):
    scheduled_start: datetime
    scheduled_end: datetime
    crew_ids: list[int] | None = Field(default=None, max_length=50)


class StatusHistoryItem(BaseModel):
    status: str
    timestamp: datetime | None = None
    created_at: datetime
    notes: str | None = None


class TrackingResponse(BaseModel):
    status: str
    history: list[StatusHistoryItem]
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    photos: FileUrls = None
    crew_members: list[CrewMemberInfo] = []
    move_date: date | None = None
    delivery_date: date | None = None
    # Only populated for the authenticated job owner or staff (the token alone is not enough):
    contract_id: int | None = None
    contract_status: str | None = None
    contract_url: str | None = None


# ─── Invoices ─────────────────────────────────────────────────


class InvoiceResponse(BaseModel):
    id: int
    invoice_number: str
    total_amount: Decimal
    status: str
    invoice_type: str
    pdf_url: str | None = None
    job_id: int | None = None
    quote_id: int | None = None
    quote_number: str | None = None
    created_at: datetime


class PayResponse(BaseModel):
    checkout_url: str
    payment_id: str


class MollieWebhookPayload(BaseModel):
    id: str


# ─── Support / contact ────────────────────────────────────────


class TicketCreate(BaseModel):
    # Not validated as an e-mail address: the public helpdesk form may send an identifier.
    email: str = Field(min_length=1, max_length=255)
    subject: str = Field(min_length=3, max_length=255)
    message: str = Field(min_length=10, max_length=10000)


class TicketResponse(BaseModel):
    id: int
    message: str


class TicketDetail(Out):
    id: int
    customer_id: int | None = None
    email: str
    subject: str
    message: str
    is_resolved: bool
    resolved_at: datetime | None = None
    resolved_by: int | None = None
    created_at: datetime


class ContactMessageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=50)
    subject: str = Field(min_length=1, max_length=255)
    message: str = Field(min_length=1, max_length=10000)


class ContactMessageResponse(Out):
    id: int
    name: str
    email: str
    phone: str | None = None
    subject: str
    message: str
    is_read: bool
    created_at: datetime


class ContactMessageListResponse(BaseModel):
    total: int
    messages: list[ContactMessageResponse]


# ─── Notifications ────────────────────────────────────────────


class NotificationResponse(Out):
    id: int
    type: str
    title: str
    message: str | None = None
    entity_type: str | None = None
    entity_id: int | None = None
    is_read: bool
    created_at: datetime


class NotificationListResponse(BaseModel):
    items: list[NotificationResponse]
    total: int
    unread: int


class UnreadCountResponse(BaseModel):
    unread: int


class MarkAllReadResponse(BaseModel):
    updated: int
