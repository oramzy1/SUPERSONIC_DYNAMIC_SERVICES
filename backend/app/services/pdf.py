"""PDF rendering for quotes, contracts and invoices (fpdf2, pure Python).

Documents are rendered on demand from database state. Contracts render from their immutable
snapshot, so the bytes customers download always reflect exactly what was signed."""

from __future__ import annotations

from decimal import Decimal

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.config import get_settings
from app.enums import InvoiceStatus
from app.models import Contract, Invoice, Quote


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


def quote_pdf(q: Quote) -> bytes:
    d = _Doc(f"Quote {q.quote_number}")
    d.field("Status", q.status.replace("_", " "))
    d.field("Valid until", q.valid_until.strftime("%Y-%m-%d") if q.valid_until else None)
    d.field("Customer", q.contact_name or q.customer.full_name)
    d.field("Company", q.company)
    d.field("Service", q.move_type)
    d.field("From", q.address_from)
    d.field("To", q.address_to)
    d.field("Move date", q.move_date)
    d.field("Delivery date", q.delivery_date)
    if q.additional_services:
        d.field("Additional services", ", ".join(q.additional_services))
    if q.line_items:
        d.section("Breakdown (excl. VAT)")
        for li in q.line_items:
            d.field(f"{li.quantity} x", f"{li.description}  -  {_money(li.unit_amount)} each")
    d.section("Total")
    d.field("Total (incl. VAT)", _money(q.amount))
    d.section("Description")
    d.paragraph(q.description)
    return d.bytes()


def contract_pdf(c: Contract) -> bytes:
    s = get_settings()
    d = _Doc(f"Service Agreement {c.contract_number}")
    d.field("Status", c.status.replace("_", " "))
    d.field("Customer", c.customer_name)
    d.field("E-mail", c.customer_email)
    d.field("Service", c.service_type)
    d.field("From", c.address_from)
    d.field("To", c.address_to)
    d.field("Move date", c.move_date)
    d.field("Delivery date", c.delivery_date)
    if c.additional_services:
        d.field("Additional services", ", ".join(c.additional_services))
    d.field("Agreed price (incl. VAT)", _money(c.amount))
    d.field("Offer valid until", c.valid_until.strftime("%Y-%m-%d %H:%M UTC") if c.valid_until else None)
    d.section("Terms")
    d.paragraph(f"This agreement is governed by the general terms and conditions of {s.COMPANY_NAME} "
                f"(version {c.terms_version}), available at {s.APP_ORIGIN}/terms.")
    d.section("Signatures")
    for sig in c.signatures:
        who = "Customer" if sig.party == "customer" else f"For {s.COMPANY_NAME}"
        d.field(who, f"{sig.signer_name} - signed electronically {sig.signed_at:%Y-%m-%d %H:%M UTC}")
    if not c.signatures:
        d.paragraph("Not yet signed.")
    if c.status == "declined":
        d.field("Declined", c.decline_reason or "No reason given")
    d.ln(2)
    d.set_font("helvetica", "", 7)
    d.multi_cell(0, 4, _t(f"Document fingerprint (SHA-256): {c.document_sha256}"))
    return d.bytes()


def invoice_pdf(inv: Invoice, display_status: str) -> bytes:
    d = _Doc(f"Invoice {inv.invoice_number}")
    d.field("Invoice date", inv.created_at.strftime("%Y-%m-%d"))
    d.field("Due date", inv.due_date)
    d.field("Status", display_status)
    q = inv.quote
    d.field("Bill to", (q.contact_name if q and q.contact_name else inv.customer.full_name))
    if q and q.company:
        d.field("Company", q.company)
    d.field("Reference", f"Quote {q.quote_number}" if q else None)
    d.section("Amount")
    vat_rate = inv.vat_rate
    net = (inv.total_amount / (Decimal(1) + vat_rate / Decimal(100))).quantize(Decimal("0.01"))
    d.field(_t(q.move_type if q else "Service"), _money(net))
    d.field(f"VAT {vat_rate:.0f}%", _money(inv.total_amount - net))
    d.field("Total", _money(inv.total_amount))
    if display_status == InvoiceStatus.PAID.value and inv.paid_at:
        d.field("Paid on", inv.paid_at.strftime("%Y-%m-%d"))
    return d.bytes()
