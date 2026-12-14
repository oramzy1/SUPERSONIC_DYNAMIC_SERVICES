"""Upload signing, Mollie webhook robustness and Moneybird reconciler retries."""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal

from app import db as dbmod
from app.config import get_settings
from app.models import Invoice
from app.services import accounting, accounting_sync, payments
from tests.conftest import QUOTE_REQUEST

# ─── Uploads ─────────────────────────────────────────────────


def _presign(actor, ctype="image/jpeg", filename="a.jpg"):  # noqa: ANN001, ANN202
    return actor.post("/quotes/presigned-url", params={"filename": filename, "content_type": ctype})


def test_upload_rules(client, customer) -> None:  # noqa: ANN001
    assert _presign(customer, "text/html", "x.html").status_code == 422
    assert _presign(customer, "image/svg+xml", "x.svg").status_code == 422
    assert client.post("/quotes/presigned-url", params={"filename": "a.jpg"}).status_code == 401

    url = _presign(customer).json()["url"]
    assert "/uploads/media/" in url and "sig=" in url
    assert client.put(url, content=b"data", headers={"Content-Type": "image/png"}).status_code == 415
    tampered = url.replace("max=", "max=9")
    assert client.put(tampered, content=b"data", headers={"Content-Type": "image/jpeg"}).status_code == 403
    assert client.put(url, content=b"", headers={"Content-Type": "image/jpeg"}).status_code == 422
    assert client.put(url, content=b"data", headers={"Content-Type": "image/jpeg"}).status_code == 200
    assert client.put(url, content=b"data", headers={"Content-Type": "image/jpeg"}).status_code == 409  # single use
    got = client.get(url.split("?")[0])
    assert got.headers["content-type"] == "image/jpeg" and got.headers["x-content-type-options"] == "nosniff"


def test_upload_size_limit(client, customer, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("UPLOAD_MAX_IMAGE_BYTES", "10")
    get_settings.cache_clear()
    url = _presign(customer).json()["url"]
    assert client.put(url, content=b"x" * 11, headers={"Content-Type": "image/jpeg"}).status_code == 413


def test_expired_upload_url(client, customer, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("UPLOAD_URL_TTL", "-1")
    get_settings.cache_clear()
    url = _presign(customer).json()["url"]
    assert client.put(url, content=b"x", headers={"Content-Type": "image/jpeg"}).status_code == 403


def test_quote_video_must_be_own_upload(client, customer) -> None:  # noqa: ANN001
    r = customer.post("/quotes/request", json={**QUOTE_REQUEST, "video_url": "https://elsewhere.example/v.mp4"})
    assert r.status_code == 422
    r = customer.post("/quotes/request", json={**QUOTE_REQUEST, "description": "too short"})
    assert r.status_code == 422


# ─── Payments ────────────────────────────────────────────────


def _invoice_with_payment(admin, customer, crew) -> tuple[int, str]:  # noqa: ANN001
    qid = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    admin.post(f"/quotes/{qid}/generate-quote", json={"amount": "250.00"})
    acc = customer.post(f"/quotes/{qid}/accept").json()
    customer.client.post(f"/contracts/{acc['signing_token']}/sign", json={"full_name": "Carla C", "consent": True})
    admin.post(f"/contracts/{acc['contract_id']}/company-sign")
    job = acc["job_id"]
    admin.put(f"/jobs/{job}/assign", json={"crew_ids": [crew.id]})
    crew.put(f"/jobs/{job}/status", json={"status": "in_progress"})
    inv = crew.put(f"/jobs/{job}/status", json={"status": "completed"}).json()["invoice_id"]
    pid = customer.post(f"/invoices/{inv}/pay").json()["payment_id"]
    return inv, pid


def test_webhook_out_of_order_and_unknown(client, admin, customer, crew) -> None:  # noqa: ANN001
    inv, pid = _invoice_with_payment(admin, customer, crew)
    fake = payments.get_payment_provider()
    assert client.post("/webhooks/mollie", data={"id": "tr_unknown"}).status_code == 200
    assert client.post("/webhooks/mollie", data={}).status_code == 400
    # Browser redirect alone never marks anything paid; the webhook re-fetches the payment.
    assert customer.get(f"/invoices/{inv}").json()["status"] == "draft"
    fake.set_status(pid, "paid")  # type: ignore[attr-defined]
    assert client.post("/webhooks/mollie", json={"id": pid}).status_code == 200  # JSON body also accepted
    fake.set_status(pid, "failed")  # type: ignore[attr-defined]  # late/out-of-order event
    assert client.post("/webhooks/mollie", data={"id": pid}).status_code == 200
    assert customer.get(f"/invoices/{inv}").json()["status"] == "paid"


def test_webhook_amount_mismatch_is_not_applied(client, admin, customer, crew) -> None:  # noqa: ANN001
    inv, pid = _invoice_with_payment(admin, customer, crew)
    fake = payments.get_payment_provider()
    fake.set_status(pid, "paid", amount=Decimal("1.00"))  # type: ignore[attr-defined]
    assert client.post("/webhooks/mollie", data={"id": pid}).status_code == 200
    assert customer.get(f"/invoices/{inv}").json()["status"] == "draft"


def test_webhook_signature_when_configured(client, admin, customer, crew, monkeypatch) -> None:  # noqa: ANN001
    inv, pid = _invoice_with_payment(admin, customer, crew)
    monkeypatch.setenv("MOLLIE_WEBHOOK_SECRET", "whsec-test")
    get_settings.cache_clear()
    payments.get_payment_provider().set_status(pid, "paid")  # type: ignore[attr-defined]
    body = f"id={pid}".encode()
    bad = client.post("/webhooks/mollie", content=body, headers={"Content-Type": "application/x-www-form-urlencoded",
                                                                  "X-Mollie-Signature": "sha256=deadbeef"})
    assert bad.status_code == 401
    sig = hmac.new(b"whsec-test", body, hashlib.sha256).hexdigest()
    ok = client.post("/webhooks/mollie", content=body, headers={"Content-Type": "application/x-www-form-urlencoded",
                                                                 "X-Mollie-Signature": f"sha256={sig}"})
    assert ok.status_code == 200 and customer.get(f"/invoices/{inv}").json()["status"] == "paid"


def test_failed_payment_can_be_retried(client, admin, customer, crew) -> None:  # noqa: ANN001
    inv, pid = _invoice_with_payment(admin, customer, crew)
    payments.get_payment_provider().set_status(pid, "expired")  # type: ignore[attr-defined]
    client.post("/webhooks/mollie", data={"id": pid})
    second = customer.post(f"/invoices/{inv}/pay").json()["payment_id"]
    assert second != pid


# ─── Moneybird reconciler ────────────────────────────────────


def test_reconciler_retries_transient_failures_without_duplicates(client, admin, customer, crew) -> None:  # noqa: ANN001
    inv, pid = _invoice_with_payment(admin, customer, crew)
    mb = accounting.get_accounting_provider()
    mb.fail_next = 1  # type: ignore[attr-defined]
    factory = dbmod.session_factory()
    assert accounting_sync.run_pass(factory) == 0  # outage: nothing synced, invoice backed off
    with factory() as s:
        assert s.get(Invoice, inv).moneybird_invoice_id is None
    accounting_sync.reset_state()  # skip the backoff delay
    assert accounting_sync.run_pass(factory) == 1
    accounting_sync.run_pass(factory)
    with factory() as s:
        assert s.get(Invoice, inv).moneybird_invoice_id is not None
    assert mb.calls.count("create_sales_invoice") == 1  # type: ignore[attr-defined]


def test_reconciler_finds_invoice_created_before_a_crash(client, admin, customer, crew) -> None:  # noqa: ANN001
    """If Moneybird created the invoice but we crashed before storing its id, the next pass must
    find it by reference instead of creating a duplicate."""
    inv, _ = _invoice_with_payment(admin, customer, crew)
    mb = accounting.get_accounting_provider()
    with dbmod.session_factory()() as s:
        number = s.get(Invoice, inv).invoice_number
        cust = s.get(Invoice, inv).customer_id
    contact = mb.ensure_contact(accounting.ContactData(customer_ref=f"SDS-{cust}", full_name="x", email="x@x"))
    pre = mb.create_sales_invoice(contact_id=contact, reference=number, lines=[])  # type: ignore[attr-defined]
    accounting_sync.run_pass(dbmod.session_factory())
    with dbmod.session_factory()() as s:
        assert s.get(Invoice, inv).moneybird_invoice_id == pre
    assert mb.calls.count("create_sales_invoice") == 1  # only the pre-crash one  # type: ignore[attr-defined]


def test_legacy_r2_urls_are_served_through_the_api(client, customer) -> None:  # noqa: ANN001
    """Pictures stored by the previous backend as raw R2 API URLs are rewritten for the browser
    and served via /uploads, without changing the stored value."""
    import io

    from app.models import User
    from app.services.storage import get_storage

    get_storage().put("uploads/abc123_Old Photo (1).png", io.BytesIO(b"\x89PNGold"), "image/png")
    raw = ("https://3421986a.r2.cloudflarestorage.com/sds-uploads/"
           "uploads/abc123_Old%20Photo%20%281%29.png")
    with dbmod.session_factory()() as s:
        s.get(User, customer.id).profile_image_url = raw
        s.commit()
    shown = customer.get("/account/me").json()["profile_image_url"]
    assert shown.startswith("http://testserver/uploads/uploads/abc123_Old")
    got = client.get(shown)
    assert got.status_code == 200 and got.content == b"\x89PNGold"
    # Saving the profile with the (rewritten) unchanged picture keeps the stored legacy value
    assert customer.put("/account/me", json={"full_name": "Carla New", "profile_image_url": shown}).status_code == 200
    with dbmod.session_factory()() as s:
        assert s.get(User, customer.id).profile_image_url == raw
    # Other bucket areas (e.g. contract PDFs) are never served
    get_storage().put("contracts/secret.pdf", io.BytesIO(b"%PDF"), "application/pdf")
    assert client.get("http://testserver/uploads/contracts/secret.pdf").status_code == 404
