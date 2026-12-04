"""Payment provider adapter (Mollie) behind an interface, plus a fake for dev/tests.

Mollie's payment webhook only carries the payment id; authenticity is established by
re-fetching the payment from the Mollie API with our secret key (Mollie's documented approach).
Optionally, when MOLLIE_WEBHOOK_SECRET is set, the X-Mollie-Signature HMAC header used by
Mollie's next-gen webhooks is verified as well."""

from __future__ import annotations

import hashlib
import hmac
import itertools
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

import httpx

from app.config import get_settings


class PaymentProviderError(Exception):
    """Raised for provider failures; `transient` tells callers whether a retry may help."""

    def __init__(self, message: str, transient: bool = True) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass
class ProviderPayment:
    id: str
    status: str
    amount: Decimal
    currency: str
    checkout_url: str | None
    metadata: dict[str, Any]
    expires_at: datetime | None = None
    paid_at: datetime | None = None
    amount_refunded: Decimal = Decimal("0")


class PaymentProvider(Protocol):
    name: str

    def create_payment(self, *, amount: Decimal, currency: str, description: str, redirect_url: str,
                       webhook_url: str | None, metadata: dict[str, Any], idempotency_key: str) -> ProviderPayment: ...

    def get_payment(self, payment_id: str) -> ProviderPayment: ...


def _parse_dt(v: str | None) -> datetime | None:
    if not v:
        return None
    return datetime.fromisoformat(v.replace("Z", "+00:00"))


def _from_mollie(d: dict[str, Any]) -> ProviderPayment:
    return ProviderPayment(
        id=d["id"],
        status=d["status"],
        amount=Decimal(d["amount"]["value"]),
        currency=d["amount"]["currency"],
        checkout_url=((d.get("_links") or {}).get("checkout") or {}).get("href"),
        metadata=d.get("metadata") or {},
        expires_at=_parse_dt(d.get("expiresAt")),
        paid_at=_parse_dt(d.get("paidAt")),
        amount_refunded=Decimal((d.get("amountRefunded") or {}).get("value", "0")),
    )


class MollieProvider:
    name = "mollie"
    BASE = "https://api.mollie.com/v2"

    def __init__(self) -> None:
        key = get_settings().MOLLIE_API_KEY
        if key is None:
            raise RuntimeError("MOLLIE_API_KEY is required for PAYMENT_PROVIDER=mollie")
        self._client = httpx.Client(
            base_url=self.BASE,
            headers={"Authorization": f"Bearer {key.get_secret_value()}", "Accept": "application/json"},
            timeout=httpx.Timeout(15.0, connect=5.0),
        )

    def _request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        try:
            resp = self._client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"Mollie unreachable: {exc.__class__.__name__}") from None
        if resp.status_code >= 500 or resp.status_code == 429:
            raise PaymentProviderError(f"Mollie error {resp.status_code}")
        if resp.status_code >= 400:
            # Mollie error bodies contain no secrets; keep only the title/detail.
            body = resp.json() if resp.headers.get("content-type", "").startswith("application") else {}
            raise PaymentProviderError(
                f"Mollie rejected request ({resp.status_code}): {body.get('title', '')} {body.get('detail', '')}".strip(),
                transient=False,
            )
        return resp.json()

    def create_payment(self, *, amount: Decimal, currency: str, description: str, redirect_url: str,
                       webhook_url: str | None, metadata: dict[str, Any], idempotency_key: str) -> ProviderPayment:
        body: dict[str, Any] = {
            "amount": {"currency": currency, "value": f"{amount:.2f}"},
            "description": description[:255],
            "redirectUrl": redirect_url,
            "metadata": metadata,
        }
        if webhook_url:
            body["webhookUrl"] = webhook_url
        return _from_mollie(self._request("POST", "/payments", json=body, headers={"Idempotency-Key": idempotency_key}))

    def get_payment(self, payment_id: str) -> ProviderPayment:
        return _from_mollie(self._request("GET", f"/payments/{payment_id}"))


@dataclass
class FakePaymentProvider:
    """In-memory stand-in for Mollie. Never moves money. Tests drive status changes via
    `set_status`, then call the webhook exactly like Mollie would."""

    name: str = "fake"
    payments: dict[str, ProviderPayment] = field(default_factory=dict)
    _seq: itertools.count = field(default_factory=lambda: itertools.count(1))
    _idem: dict[str, str] = field(default_factory=dict)

    def create_payment(self, *, amount: Decimal, currency: str, description: str, redirect_url: str,
                       webhook_url: str | None, metadata: dict[str, Any], idempotency_key: str) -> ProviderPayment:
        if idempotency_key in self._idem:
            return self.payments[self._idem[idempotency_key]]
        pid = f"tr_fake{next(self._seq):06d}"
        p = ProviderPayment(
            id=pid, status="open", amount=amount, currency=currency,
            checkout_url=f"https://fake-checkout.invalid/pay/{pid}?redirect={redirect_url}",
            metadata=dict(metadata),
        )
        self.payments[pid] = p
        self._idem[idempotency_key] = pid
        return p

    def get_payment(self, payment_id: str) -> ProviderPayment:
        if payment_id not in self.payments:
            raise PaymentProviderError("Payment not found", transient=False)
        return self.payments[payment_id]

    def set_status(self, payment_id: str, status: str, **changes: Any) -> None:
        p = self.payments[payment_id]
        p.status = status
        for k, v in changes.items():
            setattr(p, k, v)


def verify_signature(raw_body: bytes, header_value: str | None) -> bool:
    """Defence in depth for Mollie next-gen webhooks (HMAC-SHA256 of the raw body).

    Classic payment webhooks are unsigned, so a missing header is accepted: the handler never
    trusts the request body and always re-fetches the payment from Mollie. A header that is
    present but does not verify is rejected."""
    secret = get_settings().MOLLIE_WEBHOOK_SECRET
    if secret is None or not header_value:
        return True
    expected = hmac.new(secret.get_secret_value().encode(), raw_body, hashlib.sha256).hexdigest()
    received = header_value.split("=", 1)[1] if header_value.startswith("sha256=") else header_value
    return hmac.compare_digest(expected, received)


_provider: PaymentProvider | None = None


def get_payment_provider() -> PaymentProvider:
    global _provider
    if _provider is None:
        _provider = MollieProvider() if get_settings().PAYMENT_PROVIDER == "mollie" else FakePaymentProvider()
    return _provider


def set_payment_provider(p: PaymentProvider | None) -> None:
    global _provider
    _provider = p
