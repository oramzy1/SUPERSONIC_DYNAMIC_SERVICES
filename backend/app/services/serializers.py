"""Legacy rows -> response schemas (shapes from src/lib/api-types.ts), with viewer-dependent
disclosure rules. API quote ids are always quote_requests.id."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import object_session

from app import schemas as S
from app.config import get_settings
from app.deps import is_staff
from app.enums import InvoiceStatus, InvoiceType
from app.models import Contract, Invoice, Job, QuoteRequest, User
from app.services.workflow import crew_ids_of


def contract_url(c: Contract) -> str:
    return f"{get_settings().APP_ORIGIN}/contracts/sign/{c.signing_token}"


def invoice_due_date(inv: Invoice) -> date:
    return inv.created_at.date() + timedelta(days=get_settings().INVOICE_DUE_DAYS)


def invoice_display_status(inv: Invoice, today: date | None = None) -> str:
    today = today or date.today()
    if inv.status in (InvoiceStatus.DRAFT.value, InvoiceStatus.SENT.value) and invoice_due_date(inv) < today:
        return InvoiceStatus.OVERDUE.value
    return inv.status


def final_invoice(job: Job | None) -> Invoice | None:
    if job is None:
        return None
    return next((i for i in job.invoices if i.invoice_type == InvoiceType.STANDARD.value
                 and i.status != InvoiceStatus.CANCELLED.value), None)


def can_see_contract_link(viewer: User | None, customer_id: int) -> bool:
    return viewer is not None and (viewer.id == customer_id or is_staff(viewer))


def _line_items(raw: list | None) -> list[S.QuoteLineItemOut]:
    out = []
    for li in raw or []:
        if not isinstance(li, dict) or "description" not in li or "amount" not in li:
            continue
        out.append(S.QuoteLineItemOut(description=str(li["description"]), quantity=int(li.get("quantity") or 1),
                                      amount=Decimal(str(li["amount"])).quantize(Decimal("0.01"))))
    return out


# ─── Quotes ──────────────────────────────────────────────────


def _quote_core(req: QuoteRequest) -> dict:
    s = get_settings()
    q = req.quote
    job = q.job if q else None
    contract = q.contract if q else None
    inv = final_invoice(job)
    return dict(
        id=req.id,
        quote_number=q.quote_number if q else None,
        total_price=q.total_price if q else None,
        amount=q.total_price if q else None,
        valid_until=q.valid_until if q else None,
        status=req.status,
        pdf_url=f"{s.PUBLIC_API_URL}/quotes/{req.id}/pdf" if q else None,
        line_items=_line_items(q.line_items) if q else [],
        quote_request_id=req.id,
        job_id=job.id if job else None,
        tracking_token=job.tracking_token if job else None,
        contract_id=contract.id if contract else None,
        contract_status=contract.status if contract else None,
        invoice_id=inv.id if inv else None,
        invoice_number=inv.invoice_number if inv else None,
        invoice_status=invoice_display_status(inv) if inv else None,
        counter_offers=[
            S.QuoteCounterOfferResponse(
                id=c.id, offered_by=c.offered_by, offered_by_name=c.offerer.full_name if c.offerer else None,
                amount=c.amount, message=c.message, created_at=c.created_at,
            )
            for c in (q.counter_offers if q else [])
        ],
    )


def quote_response(req: QuoteRequest) -> S.QuoteResponse:
    return S.QuoteResponse(**_quote_core(req))


def quote_request_fields(req: QuoteRequest) -> dict:
    return dict(
        move_type=req.move_type, address_from=req.address_from, address_to=req.address_to,
        description=req.description, video_url=req.video_url, contact_name=req.contact_name, company=req.company,
        contact_email=req.contact_email, contact_phone=req.contact_phone, move_date=req.move_date,
        delivery_date=req.delivery_date, storage_size=req.storage_size, freight_weight=req.freight_weight,
        additional_services=req.additional_services, created_at=req.created_at,
    )


def quote_request_response(req: QuoteRequest) -> S.QuoteRequestResponse:
    return S.QuoteRequestResponse(id=req.id, status=req.status, **quote_request_fields(req))


def quote_list_item(req: QuoteRequest) -> S.QuoteListItem:
    return S.QuoteListItem(**_quote_core(req), **quote_request_fields(req))


# ─── Jobs ────────────────────────────────────────────────────


def crew_users(job: Job) -> list[User]:
    users = [link.user for link in job.crew_links]
    if users or not job.crew_ids:
        return users
    session = object_session(job)  # rows written by the legacy backend may only have crew_ids
    if session is None:
        return []
    ids = [int(i) for i in job.crew_ids]
    found = {u.id: u for u in session.scalars(select(User).where(User.id.in_(ids)))}
    return [found[i] for i in ids if i in found]


def crew_members(job: Job, include_phone: bool) -> list[S.CrewMemberInfo]:
    return [S.CrewMemberInfo(id=u.id, full_name=u.full_name, phone=u.phone if include_phone else None,
                             profile_image_url=u.profile_image_url) for u in crew_users(job)]


def photo_urls(job: Job) -> list[str]:
    return [p if isinstance(p, str) else str((p or {}).get("url", "")) for p in (job.photos or []) if p]


def job_response(job: Job, viewer: User, detail: bool = False) -> S.JobResponse | S.JobDetailResponse:
    q = job.quote
    req = q.request if q else None
    contract = q.contract if q else None
    inv = final_invoice(job)
    show_link = contract is not None and can_see_contract_link(viewer, job.customer_id)
    data = dict(
        id=job.id,
        status=job.status,
        tracking_token=job.tracking_token,
        scheduled_start=job.scheduled_start,
        scheduled_end=job.scheduled_end,
        crew_ids=crew_ids_of(job),
        dispatcher_id=job.dispatcher_id,
        photos=photo_urls(job),
        crew_members=crew_members(job, include_phone=True),
        move_from=req.address_from if req else None,
        move_to=req.address_to if req else None,
        move_date=req.move_date if req else None,
        delivery_date=req.delivery_date if req else None,
        customer_contact=S.CustomerContactInfo(
            full_name=(req.contact_name if req and req.contact_name else job.customer.full_name),
            phone=(req.contact_phone if req and req.contact_phone else job.customer.phone),
            email=(req.contact_email if req and req.contact_email else job.customer.email),
            company=req.company if req else None,
        ),
        quote_id=req.id if req else None,
        quote_number=q.quote_number if q else None,
        invoice_id=inv.id if inv else None,
        invoice_number=inv.invoice_number if inv else None,
        invoice_status=invoice_display_status(inv) if inv else None,
        contract_id=contract.id if contract else None,
        contract_status=contract.status if contract else None,
        contract_url=contract_url(contract) if show_link and contract else None,
    )
    if detail:
        return S.JobDetailResponse(**data, notes=job.notes)
    return S.JobResponse(**data)


def tracking_response(job: Job, viewer: User | None) -> S.TrackingResponse:
    """Public by tracking token: only customer-safe data. Crew phone numbers and full names and
    the contract signing link are disclosed only to the authenticated owner/staff/assigned crew."""
    crew_ids = crew_ids_of(job)
    trusted = viewer is not None and (viewer.id == job.customer_id or is_staff(viewer) or viewer.id in crew_ids)
    owner_or_staff = can_see_contract_link(viewer, job.customer_id)
    q = job.quote
    req = q.request if q else None
    contract = q.contract if q else None
    members = crew_members(job, include_phone=trusted)
    if not trusted:
        for m in members:
            m.full_name = m.full_name.split(" ")[0]
    return S.TrackingResponse(
        status=job.status,
        history=[S.StatusHistoryItem(status=h.status, timestamp=h.created_at, created_at=h.created_at, notes=h.notes)
                 for h in job.history],
        scheduled_start=job.scheduled_start,
        scheduled_end=job.scheduled_end,
        photos=photo_urls(job),
        crew_members=members,
        move_date=req.move_date if req else None,
        delivery_date=req.delivery_date if req else None,
        contract_id=contract.id if (contract and owner_or_staff) else None,
        contract_status=contract.status if (contract and owner_or_staff) else None,
        contract_url=contract_url(contract) if (contract and owner_or_staff) else None,
    )


# ─── Contracts / invoices ────────────────────────────────────


def contract_response(c: Contract, include_url: bool) -> S.ContractResponse:
    return S.ContractResponse(
        id=c.id, contract_number=c.contract_number, status=c.status, customer_name=c.customer_name,
        customer_email=c.customer_email, service_type=c.service_type, additional_services=c.additional_services or [],
        move_date=c.move_date, delivery_date=c.delivery_date, amount=c.amount, valid_until=c.valid_until,
        customer_signed=S.SignatureInfo(name=c.customer_signed_name, at=c.customer_signed_at),
        company_signed=S.CompanySignatureInfo(name=c.company_signed_name, at=c.company_signed_at,
                                              by=c.company_signed_by),
        terms_url=f"{get_settings().APP_ORIGIN}/terms",
        created_at=c.created_at,
        contract_url=contract_url(c) if include_url else None,
    )


def invoice_response(inv: Invoice) -> S.InvoiceResponse:
    return S.InvoiceResponse(
        id=inv.id, invoice_number=inv.invoice_number, total_amount=inv.total_amount,
        status=invoice_display_status(inv), invoice_type=inv.invoice_type,
        pdf_url=f"{get_settings().PUBLIC_API_URL}/invoices/{inv.id}/pdf",
        job_id=inv.job_id, quote_id=inv.quote.quote_request_id if inv.quote else None,
        quote_number=inv.quote.quote_number if inv.quote else None, created_at=inv.created_at,
    )
