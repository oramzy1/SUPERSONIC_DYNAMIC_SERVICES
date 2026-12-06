"""Health, CORS, support, contact, notifications, negotiation edge cases."""

from __future__ import annotations

from tests.conftest import QUOTE_REQUEST, Actor


def test_health_and_request_id(client) -> None:  # noqa: ANN001
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["database"] == "ok"
    assert len(r.headers["x-request-id"]) >= 8


def test_cors_only_for_configured_origins(client) -> None:  # noqa: ANN001
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}
    ok = client.options("/auth/login", headers={"Origin": "http://localhost:3000", **pre})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    bad = client.options("/auth/login", headers={"Origin": "https://evil.example", **pre})
    assert "access-control-allow-origin" not in bad.headers


def test_support_tickets(client, admin, customer) -> None:  # noqa: ANN001
    anon = client.post("/support/ticket", json={"email": "anonymous@helpdesk", "subject": "Help me",
                                                "message": "Something is wrong here."})
    assert anon.status_code == 201 and set(anon.json()) == {"id", "message"}
    mine = customer.post("/support/ticket", json={"email": "c@example.test", "subject": "Invoice question",
                                                  "message": "Please explain the invoice."}).json()
    assert [t["id"] for t in customer.get("/support/my-tickets").json()] == [mine["id"]]
    assert len(admin.get("/support/tickets").json()) == 2
    assert customer.get(f"/support/ticket/{anon.json()['id']}").status_code == 404
    closed = admin.post(f"/support/ticket/{mine['id']}/close").json()
    assert closed["is_resolved"] and closed["resolved_by"] == admin.id and closed["resolved_at"]
    assert [t["id"] for t in admin.get("/support/tickets", params={"is_resolved": False}).json()] == [anon.json()["id"]]
    assert customer.get("/support/my-tickets", params={"is_resolved": True}).json()[0]["is_resolved"] is True


def test_contact_messages(client, admin) -> None:  # noqa: ANN001
    r = client.post("/contact", json={"name": "Visitor", "email": "v@example.com", "subject": "Hi",
                                      "message": "Do you move pianos?"})
    assert r.status_code == 201 and r.json()["is_read"] is False
    listing = admin.get("/contact").json()
    assert listing["total"] == 1 and listing["messages"][0]["name"] == "Visitor"
    assert admin.get("/contact", params={"is_read": True}).json() == {"total": 0, "messages": []}
    assert client.post("/contact", json={"name": "V", "email": "not-an-email", "subject": "s",
                                         "message": "m"}).status_code == 422


def test_notifications_api(client, admin, customer) -> None:  # noqa: ANN001
    for _ in range(3):
        customer.post("/quotes/request", json=QUOTE_REQUEST)
    assert admin.get("/notifications/unread-count").json() == {"unread": 3}
    page = admin.get("/notifications", params={"limit": 2, "offset": 0}).json()
    assert page["total"] == 3 and page["unread"] == 3 and len(page["items"]) == 2
    nid = page["items"][0]["id"]
    assert admin.patch(f"/notifications/{nid}/read").json()["is_read"] is True
    assert customer.patch(f"/notifications/{nid}/read").status_code == 404
    assert admin.get("/notifications", params={"unread_only": True}).json()["total"] == 2
    assert admin.post("/notifications/read-all").json() == {"updated": 2}
    assert admin.get("/notifications", params={"limit": 500}).status_code == 422


def test_negotiation_rules_and_reject(client, admin, customer) -> None:  # noqa: ANN001
    qid = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    assert customer.post(f"/quotes/{qid}/accept").status_code == 409  # nothing to accept yet
    assert admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 0}).status_code == 422
    assert admin.post(f"/quotes/{qid}/generate-quote", json={"amount": "12.345"}).json()["amount"] == "12.35"
    # Re-quote while "quoted" replaces the price
    assert admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 500}).json()["total_price"] == "500.00"
    r = customer.post(f"/quotes/{qid}/reject", json={"reason": "Too expensive"})
    assert r.status_code == 200
    assert r.json() == {"quote_id": qid, "status": "rejected", "message": "Quote rejected.", "reason": "Too expensive"}
    assert customer.post(f"/quotes/{qid}/reject").status_code == 409
    # Reject without a body (frontend sends undefined) works too
    q2 = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    assert admin.post(f"/quotes/{q2}/reject").json()["status"] == "rejected"


def test_admin_accepts_customer_counter_offer(client, admin, customer) -> None:  # noqa: ANN001
    qid = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 800})
    customer.post(f"/quotes/{qid}/counter-offer", json={"amount": "750"})
    r = admin.post(f"/quotes/{qid}/accept")
    assert r.status_code == 200 and r.json()["signing_token"] is None  # token only returned to the owner
    contract = admin.get(f"/contracts/byid/{r.json()['contract_id']}").json()
    assert contract["amount"] == "750.00" and contract["service_type"] == QUOTE_REQUEST["move_type"]


def test_contract_decline_cancels_job(client, admin, customer) -> None:  # noqa: ANN001
    qid = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 800})
    acc = customer.post(f"/quotes/{qid}/accept").json()
    r = client.post(f"/contracts/{acc['signing_token']}/decline", json={"reason": "Changed plans"})
    assert r.status_code == 200 and r.json()["status"] == "declined"
    assert customer.get(f"/jobs/{acc['job_id']}").json()["status"] == "cancelled"
    assert client.get("/contracts/not-a-real-token-123456").status_code == 404


def test_dispatcher_listing_and_job_cancel(client, admin, customer) -> None:  # noqa: ANN001
    dispatcher = Actor(client, "dispatcher")
    qid = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 800})
    job = customer.post(f"/quotes/{qid}/accept").json()["job_id"]
    assert [j["id"] for j in dispatcher.get("/jobs", params={"status": "confirmed"}).json()] == [job]
    assert dispatcher.get("/jobs", params={"status": "scheduled"}).json() == []  # not a legacy status
    assert dispatcher.post(f"/jobs/{job}/cancel").json()["status"] == "cancelled"
    assert dispatcher.post(f"/jobs/{job}/cancel").status_code == 409


def test_error_responses_carry_cors_headers(client) -> None:  # noqa: ANN001
    from app.main import app

    if not any(getattr(r, "path", "") == "/__test_boom" for r in app.routes):
        @app.get("/__test_boom", include_in_schema=False)
        def _boom() -> None:
            raise RuntimeError("boom")

    from fastapi.testclient import TestClient

    r = TestClient(app, raise_server_exceptions=False).get("/__test_boom", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 500
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert r.json()["request_id"] == r.headers["x-request-id"] != "-"


def test_legacy_bcrypt_password_is_accepted_and_upgraded(client) -> None:  # noqa: ANN001
    import bcrypt

    from app import db as dbmod
    from app.models import User

    with dbmod.session_factory()() as s:
        u = User(email="legacy@example.com", full_name="Legacy User", role="customer",
                 password_hash=bcrypt.hashpw(b"old-password-1", bcrypt.gensalt()).decode())
        s.add(u)
        s.commit()
        uid = u.id
    assert client.post("/auth/login", json={"email": "legacy@example.com", "password": "wrong-pass"}).status_code == 400
    assert client.post("/auth/login", json={"email": "legacy@example.com", "password": "old-password-1"}).status_code == 200
    with dbmod.session_factory()() as s:
        assert s.get(User, uid).password_hash.startswith("$argon2id$")
    assert client.post("/auth/login", json={"email": "legacy@example.com", "password": "old-password-1"}).status_code == 200
