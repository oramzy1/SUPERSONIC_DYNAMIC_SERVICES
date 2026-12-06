"""Accounting provider adapter (Moneybird API v2) behind an interface, plus a fake.

All calls run from the background reconciler (services/accounting_sync.py), never inside a user
request, so a Moneybird outage cannot break checkout. Nothing extra is stored locally; duplicate
prevention relies on Moneybird itself:
* contacts: looked up by our stable `customer_id` ("SDS-<user id>") before creating one;
* sales invoices: looked up by `reference` (our invoice number) for that contact before
  creating one; the id is then stored in invoices.moneybird_invoice_id;
* payments: registered only while Moneybird does not already show the invoice as paid.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

import httpx

from app.config import get_settings


class AccountingError(Exception):
    def __init__(self, message: str, transient: bool = True) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass
class ContactData:
    customer_ref: str
    full_name: str
    email: str
    phone: str | None = None
    company: str | None = None


@dataclass
class InvoiceLine:
    description: str
    price_incl_vat: Decimal
    quantity: int = 1


class AccountingProvider(Protocol):
    def ensure_contact(self, contact: ContactData) -> str: ...
    def find_sales_invoice(self, *, contact_id: str, reference: str) -> str | None: ...
    def sales_invoice_state(self, invoice_id: str) -> str: ...
    def create_sales_invoice(self, *, contact_id: str, reference: str, lines: list[InvoiceLine]) -> str: ...
    def finalize_sales_invoice(self, invoice_id: str) -> None: ...
    def register_payment(self, *, invoice_id: str, amount: Decimal, payment_date: date, transaction_id: str) -> str: ...


class MoneybirdProvider:
    def __init__(self) -> None:
        s = get_settings()
        if not (s.MONEYBIRD_API_TOKEN and s.MONEYBIRD_ADMINISTRATION_ID):
            raise RuntimeError("MONEYBIRD_API_TOKEN and MONEYBIRD_ADMINISTRATION_ID are required")
        self.tax_rate_id = s.MONEYBIRD_TAX_RATE_ID
        self.ledger_account_id = s.MONEYBIRD_LEDGER_ACCOUNT_ID
        self._client = httpx.Client(
            base_url=f"https://moneybird.com/api/v2/{s.MONEYBIRD_ADMINISTRATION_ID}",
            headers={"Authorization": f"Bearer {s.MONEYBIRD_API_TOKEN.get_secret_value()}",
                     "Accept": "application/json"},
            timeout=httpx.Timeout(20.0, connect=5.0),
        )

    def _request(self, method: str, path: str, *, allow_404: bool = False, **kw: Any) -> dict[str, Any] | None:
        try:
            resp = self._client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise AccountingError(f"Moneybird unreachable: {exc.__class__.__name__}") from None
        if allow_404 and resp.status_code == 404:
            return None
        if resp.status_code == 429 or resp.status_code >= 500:
            raise AccountingError(f"Moneybird error {resp.status_code}")
        if resp.status_code >= 400:
            raise AccountingError(f"Moneybird rejected request ({resp.status_code}): {resp.text[:300]}", transient=False)
        return resp.json() if resp.content else {}

    def ensure_contact(self, contact: ContactData) -> str:
        existing = self._request("GET", f"/contacts/customer_id/{contact.customer_ref}.json", allow_404=True)
        if existing and existing.get("id"):
            return str(existing["id"])
        first, _, last = contact.full_name.partition(" ")
        body = {"contact": {
            "customer_id": contact.customer_ref,
            "company_name": contact.company or "",
            "firstname": first,
            "lastname": last,
            "send_invoices_to_email": contact.email,
            "phone": contact.phone or "",
        }}
        created = self._request("POST", "/contacts.json", json=body)
        return str(created["id"])  # type: ignore[index]

    def find_sales_invoice(self, *, contact_id: str, reference: str) -> str | None:
        page = 1
        while page <= 20:
            rows = self._request("GET", "/sales_invoices.json",
                                 params={"filter": f"contact_id:{contact_id},state:all", "per_page": 100, "page": page})
            for inv in rows or []:
                if inv.get("reference") == reference:
                    return str(inv["id"])
            if not rows or len(rows) < 100:
                return None
            page += 1
        return None

    def sales_invoice_state(self, invoice_id: str) -> str:
        row = self._request("GET", f"/sales_invoices/{invoice_id}.json")
        return str((row or {}).get("state", ""))

    def create_sales_invoice(self, *, contact_id: str, reference: str, lines: list[InvoiceLine]) -> str:
        details = []
        for line in lines:
            d: dict[str, Any] = {"description": line.description, "price": f"{line.price_incl_vat:.2f}",
                                 "amount": str(line.quantity)}
            if self.tax_rate_id:
                d["tax_rate_id"] = self.tax_rate_id
            if self.ledger_account_id:
                d["ledger_account_id"] = self.ledger_account_id
            details.append(d)
        body = {"sales_invoice": {"contact_id": contact_id, "reference": reference,
                                  "prices_are_incl_tax": True, "details_attributes": details}}
        created = self._request("POST", "/sales_invoices.json", json=body)
        return str(created["id"])  # type: ignore[index]

    def finalize_sales_invoice(self, invoice_id: str) -> None:
        # "Manual" marks the invoice as sent (books it) without Moneybird e-mailing the customer;
        # customers receive invoices from this platform instead.
        self._request("PATCH", f"/sales_invoices/{invoice_id}/send_invoice.json",
                      json={"sales_invoice_sending": {"delivery_method": "Manual"}})

    def register_payment(self, *, invoice_id: str, amount: Decimal, payment_date: date, transaction_id: str) -> str:
        body = {"payment": {"payment_date": payment_date.isoformat(), "price": f"{amount:.2f}",
                            "transaction_identifier": transaction_id}}
        created = self._request("POST", f"/sales_invoices/{invoice_id}/payments.json", json=body)
        return str((created or {}).get("id", transaction_id))


@dataclass
class FakeAccountingProvider:
    contacts: dict[str, str] = field(default_factory=dict)  # customer_ref -> id
    invoices: dict[str, dict[str, Any]] = field(default_factory=dict)
    payments: list[dict[str, Any]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    fail_next: int = 0  # simulate transient outages in tests
    _seq: itertools.count = field(default_factory=lambda: itertools.count(1000))

    def _maybe_fail(self) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise AccountingError("simulated outage", transient=True)

    def ensure_contact(self, contact: ContactData) -> str:
        self._maybe_fail()
        self.calls.append("ensure_contact")
        if contact.customer_ref not in self.contacts:
            self.contacts[contact.customer_ref] = str(next(self._seq))
        return self.contacts[contact.customer_ref]

    def find_sales_invoice(self, *, contact_id: str, reference: str) -> str | None:
        self._maybe_fail()
        return next((i for i, v in self.invoices.items()
                     if v["contact_id"] == contact_id and v["reference"] == reference), None)

    def sales_invoice_state(self, invoice_id: str) -> str:
        self._maybe_fail()
        return self.invoices[invoice_id]["state"]

    def create_sales_invoice(self, *, contact_id: str, reference: str, lines: list[InvoiceLine]) -> str:
        self._maybe_fail()
        self.calls.append("create_sales_invoice")
        iid = str(next(self._seq))
        self.invoices[iid] = {"contact_id": contact_id, "reference": reference, "lines": lines, "state": "draft"}
        return iid

    def finalize_sales_invoice(self, invoice_id: str) -> None:
        self._maybe_fail()
        self.calls.append("finalize_sales_invoice")
        self.invoices[invoice_id]["state"] = "open"

    def register_payment(self, *, invoice_id: str, amount: Decimal, payment_date: date, transaction_id: str) -> str:
        self._maybe_fail()
        self.calls.append("register_payment")
        self.payments.append({"invoice_id": invoice_id, "amount": amount, "transaction_id": transaction_id})
        self.invoices[invoice_id]["state"] = "paid"
        return str(next(self._seq))


_provider: AccountingProvider | None = None


def get_accounting_provider() -> AccountingProvider | None:
    """None when ACCOUNTING_PROVIDER=disabled."""
    global _provider
    kind = get_settings().ACCOUNTING_PROVIDER
    if kind == "disabled":
        return None
    if _provider is None:
        _provider = MoneybirdProvider() if kind == "moneybird" else FakeAccountingProvider()
    return _provider


def set_accounting_provider(p: AccountingProvider | None) -> None:
    global _provider
    _provider = p
