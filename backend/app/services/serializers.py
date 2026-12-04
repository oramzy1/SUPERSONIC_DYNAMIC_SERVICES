"""Model -> response-schema mapping, including viewer-dependent disclosure rules."""

from __future__ import annotations

from datetime import date

from app.config import get_settings
from app.deps import is_staff
from app.enums import ContractStatus, InvoiceStatus, Role
from app.models import Contract, Invoice, Job, Quote, User
from app import schemas as S


def contract_url(c: Contract) -> str:
    return f"{get_settings().APP_ORIGIN}/contracts/sign/{c.signing_token}"


def invoice_display_status(inv: Invoice, today: date | None = None) -> str:
    today = today or date.today()
    if inv.status == InvoiceStatus.PENDING.value and inv.due_date < today:
        return InvoiceStatus.OVERDUE.value
    return inv.status


def final_invoice(job: Job | None) -> Invoice | None:
    if job is None:
        return None
    return next((i for i in job.invoices if i.status != InvoiceStatus.CANCELLED.value), None)


def can_see_contract_link(viewer: User | None, customer_id: int) -> bool:
    return viewer is not None and (viewer.id == customer_id or is_staff(viewer))


# ─── Quotes ──────────────────────────────────────────────────


def _quote_core(q: Quote, viewer: User | None) -> dict:
    s = get_settings()
    job, contract = q.job, q.contract
    inv = final_invoice(job)
    priced = q.amount is not None
    return dict(
        id=q.id,
        quote_number=q.quote_number,
        total_price=q.amount,
        amount=q.amount,
        valid_until=q.valid_until,
        status=q.status,
        pdf_url=f"{s.PUBLIC_API_URL}/quotes/{q.id}/pdf" if priced else None,
        line_items=[S.QuoteLineItemOut(description=li.description, quantity=li.quantity, amount=li.unit_amount)
                    for li in q.line_items],
        quote_request_id=q.id,
        job_id=job.id if job else None,
        tracking_token=job.tracking_token if job else None,
        contract_id=contract.id if contract else None,
        contract_status=contract.status if contract else None,
        invoice_id=inv.id if inv else None,
        invoice_number=inv.invoice_number if inv else None,
        invoice_status=invoice_display_status(inv) if inv else None,
        counter_offers=[
            S.QuoteCounterOfferResponse(
                id=c.id, offered_by=c.offered_by_id or 0,
                offered_by_name=c.offered_by.full_name if c.offered_by else None,
                amount=c.amount, message=c.message, created_at=c.created_at,
            )
            for c in q.counter_offers
        ],
    )


def quote_response(q: Quote, viewer: User | None) -> S.QuoteResponse:
    return S.QuoteResponse(**_quote_core(q, viewer))


def quote_request_fields(q: Quote) -> dict:
    return dict(
        move_type=q.move_type, address_from=q.address_from, address_to=q.address_to, description=q.description,
        video_url=q.video_url, contact_name=q.contact_name, company=q.company, contact_email=q.contact_email,
        contact_phone=q.contact_phone, move_date=q.move_date, delivery_date=q.delivery_date,
        storage_size=q.storage_size, freight_weight=q.freight_weight, additional_services=q.additional_services,
        created_at=q.created_at,
    )


def quote_request_response(q: Quote) -> S.QuoteRequestResponse:
    return S.QuoteRequestResponse(id=q.id, status=q.status, **quote_request_fields(q))


def quote_list_item(q: Quote, viewer: User | None) -> S.QuoteListItem:
    return S.QuoteListItem(**_quote_core(q, viewer), **quote_request_fields(q))


# ─── Jobs ────────────────────────────────────────────────────


def crew_members(job: Job, include_phone: bool) -> list[S.CrewMemberInfo]:
    out = []
    for a in job.assignments:
        u = a.user
        out.append(S.CrewMemberInfo(
            id=u.id, full_name=u.full_name, phone=u.phone if include_phone else None,
            profile_image_url=u.profile_image_url,
        ))
    return out


def photo_urls(job: Job) -> list[str]:
    return [p.url for p in job.photos]


def job_response(job: Job, viewer: User, detail: bool = False) -> S.JobResponse | S.JobDetailResponse:
    q = job.quote
    contract = q.contract if q else None
    inv = final_invoice(job)
    show_contract_link = contract is not None and can_see_contract_link(viewer, job.customer_id)
    data = dict(
        id=job.id,
        status=job.status,
        tracking_token=job.tracking_token,
        scheduled_start=job.scheduled_start,
        scheduled_end=job.scheduled_end,
        crew_ids=[a.user_id for a in job.assignments],
        dispatcher_id=job.dispatcher_id,
        photos=photo_urls(job),
        crew_members=crew_members(job, include_phone=True),
        move_from=q.address_from if q else None,
        move_to=q.address_to if q else None,
        move_date=q.move_date if q else None,
        delivery_date=q.delivery_date if q else None,
        customer_contact=S.CustomerContactInfo(
            full_name=(q.contact_name if q and q.contact_name else job.customer.full_name),
            phone=(q.contact_phone if q and q.contact_phone else job.customer.phone),
            email=(q.contact_email if q and q.contact_email else job.customer.email),
            company=q.company if q else None,
        ),
        quote_id=q.id if q else None,
        quote_number=q.quote_number if q else None,
        invoice_id=inv.id if inv else None,
        invoice_number=inv.invoice_number if inv else None,
        invoice_status=invoice_display_status(inv) if inv else None,
        contract_id=contract.id if contract else None,
        contract_status=contract.status if contract else None,
        contract_url=contract_url(contract) if show_contract_link and contract else None,
    )
    if detail:
        return S.JobDetailResponse(**data, notes=job.notes)
    return S.JobResponse(**data)


def tracking_response(job: Job, viewer: User | None) -> S.TrackingResponse:
    """Public by tracking token: only customer-safe data. Addresses, customer contact details,
    crew phone numbers and the contract signing link are disclosed only to the authenticated
    job owner or staff."""
    trusted = viewer is not None and (viewer.id == job.customer_id or is_staff(viewer)
                                       or any(a.user_id == viewer.id for a in job.assignments))
    owner_or_staff = can_see_contract_link(viewer, job.customer_id)
    contract = job.quote.contract if job.quote else None
    members = crew_members(job, include_phone=trusted)
    if not trusted:  # first name only for anonymous viewers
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
        move_date=job.quote.move_date if job.quote else None,
        delivery_date=job.quote.delivery_date if job.quote else None,
        contract_id=contract.id if (contract and owner_or_staff) else None,
        contract_status=contract.status if (contract and owner_or_staff) else None,
        contract_url=contract_url(contract) if (contract and owner_or_staff) else None,
    )


# ─── Contracts / invoices ────────────────────────────────────


def contract_response(c: Contract, include_url: bool) -> S.ContractResponse:
    cust = next((x for x in c.signatures if x.party == "customer"), None)
    comp = next((x for x in c.signatures if x.party == "company"), None)
    return S.ContractResponse(
        id=c.id, contract_number=c.contract_number or "", status=c.status, customer_name=c.customer_name,
        customer_email=c.customer_email, service_type=c.service_type, additional_services=c.additional_services or [],
        move_date=c.move_date, delivery_date=c.delivery_date, amount=c.amount, valid_until=c.valid_until,
        customer_signed=S.SignatureInfo(name=cust.signer_name if cust else None, at=cust.signed_at if cust else None),
        company_signed=S.CompanySignatureInfo(
            name=comp.signer_name if comp else None, at=comp.signed_at if comp else None,
            by=comp.signer_user_id if comp else None,
        ),
        terms_url=f"{get_settings().APP_ORIGIN}/terms",
        created_at=c.created_at,
        contract_url=contract_url(c) if include_url else None,
    )


def invoice_response(inv: Invoice) -> S.InvoiceResponse:
    return S.InvoiceResponse(
        id=inv.id, invoice_number=inv.invoice_number or "", total_amount=inv.total_amount,
        status=invoice_display_status(inv), invoice_type=inv.invoice_type,
        pdf_url=f"{get_settings().PUBLIC_API_URL}/invoices/{inv.id}/pdf",
        job_id=inv.job_id, quote_id=inv.quote_id, quote_number=inv.quote.quote_number if inv.quote else None,
        created_at=inv.created_at,
    )


def is_contract_signed(c: Contract | None) -> bool:
    return c is not None and c.status == ContractStatus.SIGNED.value


def is_role(user: User, *roles: Role) -> bool:
    return user.role in {r.value for r in roles}
