"""PDF rendering for quotes, contracts and invoices (fpdf2, pure Python).

Documents are rendered on demand from database state. Contracts render from their immutable
snapshot, so the bytes customers download always reflect exactly what was signed."""

from __future__ import annotations

from decimal import Decimal

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.config import get_settings
from app.enums import InvoiceStatus
from app.models import Contract, Invoice, QuoteRequest

VAT_RATE = Decimal("21")


def _t(value: object) -> str:
    """Core PDF fonts are Latin-1; replace anything else rather than failing."""
    text = "" if value is None else str(value)
    text = text.replace("€", "EUR ").replace("–", "-").replace("—", "-").replace("’", "'")
    return text.encode("latin-1", "replace").decode("latin-1")


def _money(v: Decimal | None) -> str:
    return "-" if v is None else f"EUR {v:,.2f}"


class _Doc(FPDF):
    def __init__(self, title: str) -> None:
        super().__init__(format="A4")
        self.doc_title = title
        self.set_auto_page_break(auto=True, margin=18)
        self.set_title(_t(title))
        self.set_author(_t(get_settings().COMPANY_NAME))
        self.add_page()

    def header(self) -> None:
        s = get_settings()
        self.set_font("helvetica", "B", 15)
        self.cell(0, 8, _t(s.COMPANY_NAME), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font("helvetica", "", 8)
        meta = " | ".join(x for x in [s.COMPANY_ADDRESS, s.COMPANY_EMAIL,
                                      f"KvK {s.COMPANY_KVK}" if s.COMPANY_KVK else "",
                                      f"VAT {s.COMPANY_VAT_NUMBER}" if s.COMPANY_VAT_NUMBER else ""] if x)
        if meta:
            self.cell(0, 4, _t(meta), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(4)
        self.set_font("helvetica", "B", 13)
        self.cell(0, 8, _t(self.doc_title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("helvetica", "I", 7)
        self.cell(0, 5, _t(f"{self.doc_title} - page {self.page_no()}"), align="C")

    def field(self, label: str, value: object) -> None:
        self.set_font("helvetica", "B", 9)
        self.cell(48, 6, _t(label))
        self.set_font("helvetica", "", 9)
        self.multi_cell(0, 6, _t(value if value not in (None, "") else "-"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def section(self, title: str) -> None:
        self.ln(3)
        self.set_font("helvetica", "B", 10)
        self.cell(0, 7, _t(title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def paragraph(self, text: str) -> None:
        self.set_font("helvetica", "", 9)
        self.multi_cell(0, 5, _t(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def bytes(self) -> bytes:
        return bytes(self.output())


def quote_pdf(req: QuoteRequest) -> bytes:
    q = req.quote
    assert q is not None
    d = _Doc(f"Quote {q.quote_number}")
    d.field("Status", req.status.replace("_", " "))
    d.field("Valid until", q.valid_until.strftime("%Y-%m-%d"))
    d.field("Customer", req.contact_name or req.customer.full_name)
    d.field("Company", req.company)
    d.field("Service", req.move_type)
    d.field("From", req.address_from)
    d.field("To", req.address_to)
    d.field("Move date", req.move_date)
    d.field("Delivery date", req.delivery_date)
    if req.additional_services:
        d.field("Additional services", ", ".join(req.additional_services))
    items = [li for li in (q.line_items or []) if isinstance(li, dict)]
    if items:
        d.section("Breakdown (excl. VAT)")
        for li in items:
            d.field(f"{li.get('quantity') or 1} x",
                    f"{li.get('description', '')}  -  {_money(Decimal(str(li.get('amount', '0'))))} each")
    d.section("Total")
    d.field("Total (incl. VAT)", _money(q.total_price))
    d.section("Description")
    d.paragraph(req.description)
    return d.bytes()


def contract_pdf(c: Contract) -> bytes:
    from app.services.workflow import contract_fingerprint, contract_terms

    s = get_settings()
    terms = contract_terms(c)
    d = _Doc(f"Service Agreement {c.contract_number}")
    d.field("Status", c.status.replace("_", " "))
    d.field("Customer", c.customer_name)
    d.field("E-mail", c.customer_email)
    d.field("Service", c.service_type)
    d.field("From", terms.get("address_from"))
    d.field("To", terms.get("address_to"))
    d.field("Move date", c.move_date)
    d.field("Delivery date", c.delivery_date)
    if c.additional_services:
        d.field("Additional services", ", ".join(c.additional_services))
    d.field("Agreed price (incl. VAT)", _money(c.amount))
    d.field("Offer valid until", c.valid_until.strftime("%Y-%m-%d %H:%M UTC") if c.valid_until else None)
    d.section("Terms")
    d.paragraph(f"This agreement is governed by the general terms and conditions of {s.COMPANY_NAME} "
                f"(version {terms.get('terms_version', '-')}), available at {s.APP_ORIGIN}/terms.")
    d.section("Signatures")
    if c.customer_signed_name and c.customer_signed_at:
        d.field("Customer", f"{c.customer_signed_name} - signed electronically {c.customer_signed_at:%Y-%m-%d %H:%M UTC}")
    if c.company_signed_name and c.company_signed_at:
        d.field(f"For {s.COMPANY_NAME}",
                f"{c.company_signed_name} - signed electronically {c.company_signed_at:%Y-%m-%d %H:%M UTC}")
    if not c.customer_signed_name and not c.company_signed_name:
        d.paragraph("Not yet signed.")
    if c.status == "declined":
        d.field("Declined", c.decline_reason or "No reason given")
    d.ln(2)
    d.set_font("helvetica", "", 7)
    d.multi_cell(0, 4, _t(f"Document fingerprint (SHA-256): {contract_fingerprint(c)}"))
    return d.bytes()


def invoice_pdf(inv: Invoice, display_status: str) -> bytes:
    from app.services.serializers import invoice_due_date

    d = _Doc(f"Invoice {inv.invoice_number}")
    d.field("Invoice date", inv.created_at.strftime("%Y-%m-%d"))
    d.field("Due date", invoice_due_date(inv))
    d.field("Status", display_status)
    req = inv.quote.request if inv.quote else None
    d.field("Bill to", (req.contact_name if req and req.contact_name else inv.customer.full_name))
    if req and req.company:
        d.field("Company", req.company)
    d.field("Reference", f"Quote {inv.quote.quote_number}" if inv.quote else None)
    d.section("Amount")
    net = (inv.total_amount / (Decimal(1) + VAT_RATE / Decimal(100))).quantize(Decimal("0.01"))
    d.field(_t(req.move_type if req else "Service"), _money(net))
    d.field(f"VAT {VAT_RATE:.0f}%", _money(inv.total_amount - net))
    d.field("Total", _money(inv.total_amount))
    if display_status == InvoiceStatus.PAID.value and inv.paid_at:
        d.field("Paid on", inv.paid_at.strftime("%Y-%m-%d"))
    return d.bytes()
