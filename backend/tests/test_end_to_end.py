"""Full happy path through the API in the order the frontend drives it:
upload -> quote request -> pricing -> negotiation -> accept -> contract signing -> scheduling ->
crew work + photos -> completion -> invoice -> Mollie (fake) payment -> webhook -> Moneybird (fake) sync."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app import db as dbmod
from app.models import Invoice, JobCrew, PaymentWebhook, QuoteRequest
from app.services import accounting, payments
from app.services.accounting_sync import run_pass
from tests.conftest import QUOTE_REQUEST


def upload(actor, presign_url: str, content: bytes, ctype: str, **params) -> str:  # noqa: ANN001
    r = actor.post(presign_url, params={**params, "content_type": ctype})
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    assert r.json()["fields"] is None
    put = actor.client.put(url, content=content, headers={"Content-Type": ctype})  # no auth, like fetch()
    assert put.status_code == 200, put.text
    clean = url.split("?")[0]
    got = actor.client.get(clean)
    assert got.status_code == 200 and got.content == content
    return clean


def test_full_lifecycle(client, admin, customer, crew) -> None:  # noqa: ANN001, PLR0915
    # ── Customer uploads a video and requests a quote ──
    video_url = upload(customer, "/quotes/presigned-url", b"\x00\x00\x00 ftypmp4", "video/mp4", filename="my move.mp4")
    r = customer.post("/quotes/request", json={**QUOTE_REQUEST, "video_url": video_url})
    assert r.status_code == 201, r.text
    req = r.json()
    qid = req["id"]
    assert req["status"] == "pending" and req["video_url"] == video_url and req["move_date"] == "2027-02-01"

    # Admin sees it via listAllRequests (status-filtered calls) and quotesApi.get(id)
    assert [x["id"] for x in admin.get("/quotes", params={"status": "pending"}).json()] == [qid]
    assert admin.get("/quotes", params={"status": "quoted"}).json() == []
    unpriced = admin.get(f"/quotes/{qid}").json()
    assert unpriced["total_price"] is None and unpriced["quote_number"] is None and unpriced["status"] == "pending"
    assert admin.get(f"/quotes/{qid}/pdf").status_code == 404  # "PDF hasn't been generated yet"

    # Admin notification for the new request deep-links to the quote
    notes = admin.get("/notifications").json()
    assert notes["unread"] >= 1 and notes["items"][0]["entity_type"] == "quote"

    # ── Admin prices the quote (GeneralQuoteModal payload) ──
    r = admin.post(f"/quotes/{qid}/generate-quote", json={
        "amount": "1512.50", "valid_until_days": 14,
        "line_items": [{"description": "Movers (3x8h)", "quantity": 3, "amount": 350},
                       {"description": "Truck", "quantity": 1, "amount": 200}]})
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["status"] == "quoted" and q["total_price"] == "1512.50" and q["amount"] == "1512.50"
    assert q["line_items"][0] == {"description": "Movers (3x8h)", "quantity": 3, "amount": "350.00"}
    assert q["pdf_url"].endswith(f"/quotes/{qid}/pdf") and q["quote_request_id"] == qid
    assert q["id"] == qid and q["quote_number"].startswith("Q-")
    # Stored in the legacy layout: a quote_requests row and a 1:1 quotes row, same status
    with dbmod.session_factory()() as s_:
        req = s_.get(QuoteRequest, qid)
        assert req.status == "quoted" and req.quote.status == "quoted"
        assert req.quote.line_items[0] == {"description": "Movers (3x8h)", "quantity": 3, "amount": "350.00"}

    # Customer's GET /quotes rows satisfy both QuoteResponse and QuoteRequestResponse
    row = customer.get("/quotes").json()[0]
    for k in ("id", "quote_number", "total_price", "valid_until", "status", "counter_offers", "move_type",
              "address_from", "description", "created_at", "line_items"):
        assert k in row
    pdf = customer.get(f"/quotes/{qid}/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    # ── Negotiation: customer counters, admin answers with a new offer, customer accepts ──
    r = customer.post(f"/quotes/{qid}/counter-offer", json={"amount": 1300, "message": "Can you do 1300?"})
    assert r.status_code == 200 and r.json()["status"] == "counter_offered"
    assert r.json()["counter_offers"][-1]["offered_by"] == customer.id
    assert customer.post(f"/quotes/{qid}/counter-offer", json={"amount": 1200}).status_code == 409  # not their turn
    r = admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 1400, "valid_until_days": 7})
    assert r.status_code == 200 and r.json()["status"] == "counter_offered"
    last = r.json()["counter_offers"][-1]
    assert last["offered_by"] == admin.id and last["amount"] == "1400.00" and last["offered_by_name"] == "Ada Admin"
    assert admin.post(f"/quotes/{qid}/accept").status_code == 409  # admin cannot accept its own offer

    r = customer.post(f"/quotes/{qid}/accept")
    assert r.status_code == 200, r.text
    acc = r.json()
    assert acc["contract_status"] == "sent" and acc["signing_token"] and acc["job_id"]
    token, job_id = acc["signing_token"], acc["job_id"]
    assert customer.post(f"/quotes/{qid}/accept").status_code == 409  # idempotency guard

    q = customer.get(f"/quotes/{qid}").json()
    assert q["status"] == "accepted" and q["amount"] == "1400.00" and q["job_id"] == job_id
    assert q["contract_status"] == "sent" and q["tracking_token"]

    # ── Tracking: anonymous gets customer-safe data only; owner also gets the contract link ──
    anon = client.get(f"/jobs/track/{q['tracking_token']}").json()
    assert anon["contract_url"] is None and anon["status"] == "confirmed"
    assert "move_from" not in anon and "customer_contact" not in anon
    own = customer.get(f"/jobs/track/{q['tracking_token']}").json()
    assert own["contract_url"] == f"http://localhost:3000/contracts/sign/{token}"
    assert client.get("/jobs/track/does-not-exist-123").status_code == 404

    # ── Contract signing (public token) and company countersignature ──
    c = client.get(f"/contracts/{token}").json()
    assert c["status"] == "sent" and c["amount"] == "1400.00" and c["terms_url"] == "http://localhost:3000/terms"
    assert c["customer_signed"] == {"name": None, "at": None}
    assert client.post(f"/contracts/{token}/sign", json={"full_name": "Carla Customer", "consent": False}).status_code == 422
    assert admin.post(f"/contracts/{c['id']}/company-sign").status_code == 409  # customer first
    r = client.post(f"/contracts/{token}/sign", json={"full_name": "Carla Customer", "consent": True})
    assert r.status_code == 200 and r.json()["status"] == "customer_signed"
    assert r.json()["customer_signed"]["name"] == "Carla Customer" and r.json()["customer_signed"]["at"]
    assert client.post(f"/contracts/{token}/sign", json={"full_name": "X Y", "consent": True}).status_code == 409
    assert customer.post(f"/contracts/{c['id']}/company-sign").status_code == 403
    r = admin.post(f"/contracts/{c['id']}/company-sign")
    assert r.status_code == 200 and r.json()["status"] == "signed"
    assert r.json()["company_signed"]["by"] == admin.id
    assert admin.post(f"/contracts/{c['id']}/company-sign").status_code == 409  # "already fully signed"
    cpdf = client.get(f"/contracts/{token}/pdf")
    assert cpdf.status_code == 200 and cpdf.content.startswith(b"%PDF")
    assert admin.get(f"/contracts/byid/{c['id']}").json()["contract_url"].endswith(token)

    # ── Scheduling and crew assignment ──
    assert crew.get(f"/jobs/{job_id}").status_code == 404  # not assigned yet
    r = admin.put(f"/jobs/{job_id}/schedule", json={
        "scheduled_start": "2027-02-01T08:00:00.000Z", "scheduled_end": "2027-02-01T16:00:00.000Z",
        "crew_ids": [crew.id]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "confirmed" and j["crew_ids"] == [crew.id]
    with dbmod.session_factory()() as s_:  # both legacy representations of the crew are written
        assert [c.user_id for c in s_.scalars(select(JobCrew).where(JobCrew.job_id == job_id))] == [crew.id]
    assert j["crew_members"][0]["full_name"] == "Chris Crew" and j["contract_status"] == "signed"
    assert j["scheduled_start"].startswith("2027-02-01T08:00:00")
    assert admin.put(f"/jobs/{job_id}/schedule", json={
        "scheduled_start": "2027-02-01T16:00:00Z", "scheduled_end": "2027-02-01T08:00:00Z"}).status_code == 422
    r = admin.put(f"/jobs/{job_id}/assign", json={"crew_ids": [crew.id], "dispatcher_id": admin.id})
    assert r.status_code == 200 and r.json()["dispatcher_id"] == admin.id
    assert admin.patch(f"/jobs/{job_id}", json={"notes": "Bring piano dolly"}).json()["notes"] == "Bring piano dolly"

    crew_jobs = crew.get("/jobs").json()
    assert [x["id"] for x in crew_jobs] == [job_id]
    assert crew.get("/notifications").json()["items"][0]["entity_type"] == "job"

    # ── Crew works the job, uploads a photo ──
    r = crew.put(f"/jobs/{job_id}/status", json={"status": "in_progress"})
    assert r.status_code == 200 and r.json()["status"] == "in_progress"
    photo = upload(crew, f"/jobs/{job_id}/photos-presigned", b"\xff\xd8\xff\xe0jpeg", "image/jpeg",
                   filename="IMG_0001.JPG")
    r = crew.post(f"/jobs/{job_id}/photos", json=[photo])
    assert r.status_code == 200 and r.json()["photos"] == [photo]
    assert crew.post(f"/jobs/{job_id}/photos", json=[photo]).json()["photos"] == [photo]  # no duplicates
    r = crew.put(f"/jobs/{job_id}/status", json={"status": "completed", "notes": "All delivered"})
    assert r.status_code == 200 and r.json()["status"] == "completed" and r.json()["invoice_id"]
    invoice_id = r.json()["invoice_id"]

    history = client.get(f"/jobs/track/{q['tracking_token']}").json()["history"]
    assert [h["status"] for h in history] == ["confirmed", "in_progress", "completed"]
    assert history[-1]["notes"] == "All delivered"

    # ── Invoice + payment ──
    inv = customer.get(f"/invoices/{invoice_id}").json()
    assert inv["status"] == "draft" and inv["total_amount"] == "1400.00" and inv["invoice_type"] == "standard"
    assert inv["invoice_number"].startswith("INV-") and inv["quote_id"] == qid and inv["job_id"] == job_id
    assert customer.get(f"/invoices/{invoice_id}/pdf").content.startswith(b"%PDF")
    assert customer.get(f"/jobs/{job_id}").json()["invoice_status"] == "draft"

    assert customer.post(f"/invoices/{invoice_id}/pay",
                         params={"redirect_url": "https://evil.example/phish"}).status_code == 422
    r = customer.post(f"/invoices/{invoice_id}/pay", params={"redirect_url": "http://localhost:3000/payment/success"})
    assert r.status_code == 200, r.text
    pay = r.json()
    assert pay["checkout_url"].startswith("https://") and pay["payment_id"].startswith("tr_")
    # A second click reuses the open checkout rather than creating a duplicate payment
    assert customer.post(f"/invoices/{invoice_id}/pay").json()["payment_id"] == pay["payment_id"]
    assert admin.post(f"/invoices/{invoice_id}/pay").status_code == 403

    fake = payments.get_payment_provider()
    assert isinstance(fake, payments.FakePaymentProvider)
    fake.set_status(pay["payment_id"], "paid")
    for _ in range(2):  # Mollie may deliver the same webhook more than once
        wh = client.post("/webhooks/mollie", data={"id": pay["payment_id"]})
        assert wh.status_code == 200
    assert customer.get(f"/invoices/{invoice_id}").json()["status"] == "paid"
    assert customer.post(f"/invoices/{invoice_id}/pay").status_code == 409

    with dbmod.session_factory()() as s_:
        assert [w.webhook_id for w in s_.scalars(select(PaymentWebhook))] == [f"{pay['payment_id']}:paid"]
        assert s_.get(Invoice, invoice_id).mollie_payment_id == pay["payment_id"]

    # ── Moneybird sync by the reconciler: contact, invoice and payment exactly once ──
    run_pass(dbmod.session_factory())
    run_pass(dbmod.session_factory())
    mb = accounting.get_accounting_provider()
    assert isinstance(mb, accounting.FakeAccountingProvider)
    assert mb.calls.count("create_sales_invoice") == 1
    assert mb.calls.count("register_payment") == 1
    (mb_invoice,) = mb.invoices.values()
    assert mb_invoice["state"] == "paid" and mb_invoice["reference"] == inv["invoice_number"]
    assert mb.payments[0]["amount"] == Decimal("1400.00") and mb.payments[0]["transaction_id"] == pay["payment_id"]
    with dbmod.session_factory()() as s_:
        assert s_.get(Invoice, invoice_id).moneybird_invoice_id is not None

    # ── Dashboards reflect it ──
    assert admin.get("/admin/dashboard").status_code == 200
    dash = customer.get("/account/dashboard").json()
    assert dash["invoices"][0]["status"] == "paid" and dash["jobs"][0]["id"] == job_id
    export = customer.get("/account/export").json()
    assert len(export["quotes"]) == 1 and len(export["invoices"]) == 1
