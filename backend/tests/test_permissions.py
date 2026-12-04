"""Role and ownership checks: hidden resources are 404, forbidden actions are 403."""

from __future__ import annotations

from tests.conftest import QUOTE_REQUEST, Actor


def _priced_quote(customer, admin) -> int:  # noqa: ANN001
    qid = customer.post("/quotes/request", json=QUOTE_REQUEST).json()["id"]
    assert admin.post(f"/quotes/{qid}/generate-quote", json={"amount": 999}).status_code == 200
    return qid


def test_customers_are_isolated(client, admin, customer) -> None:  # noqa: ANN001
    other = Actor(client, "customer")
    qid = _priced_quote(customer, admin)
    for path in (f"/quotes/{qid}", f"/quotes/{qid}/pdf"):
        assert other.get(path).status_code == 404
    assert other.post(f"/quotes/{qid}/accept").status_code == 404
    assert other.post(f"/quotes/{qid}/reject").status_code == 404
    assert other.get("/quotes").json() == []
    assert len(customer.get("/quotes").json()) == 1


def test_staff_only_endpoints(client, customer, crew) -> None:  # noqa: ANN001
    for actor in (customer, crew):
        assert actor.get("/account/users").status_code == 403
        assert actor.get("/admin/dashboard").status_code == 403
        assert actor.get("/support/tickets").status_code == 403
        assert actor.get("/contact").status_code == 403
        assert actor.get("/payroll/export/2027/1").status_code == 403
        assert actor.post("/quotes/1/generate-quote", json={"amount": 10}).status_code == 403
        assert actor.patch(f"/account/users/{customer.id}/role", json={"role": "admin"}).status_code == 403


def test_role_scoped_admin_actions(client, admin, customer) -> None:  # noqa: ANN001
    finance = Actor(client, "finance")
    dispatcher = Actor(client, "dispatcher")
    assert finance.get("/account/users").status_code == 200
    assert dispatcher.get("/admin/dashboard").status_code == 200
    assert finance.post("/quotes/1/generate-quote", json={"amount": 10}).status_code == 403
    assert dispatcher.patch(f"/account/users/{customer.id}/role", json={"role": "crew"}).status_code == 403
    r = admin.patch(f"/account/users/{customer.id}/role", json={"role": "crew"})
    assert r.status_code == 200 and r.json()["role"] == "crew"
    assert admin.patch(f"/account/users/{admin.id}/role", json={"role": "customer"}).status_code == 409
    assert admin.patch(f"/account/users/{customer.id}/role", json={"role": "god"}).status_code == 422
    csv = finance.get("/payroll/export/2027/1")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert csv.text.splitlines()[0] == "crew_id,crew_name,job_id,date,started_at,completed_at,hours"


def test_role_change_takes_effect_immediately(client, admin, customer) -> None:  # noqa: ANN001
    assert customer.get("/admin/dashboard").status_code == 403
    admin.patch(f"/account/users/{customer.id}/role", json={"role": "dispatcher"})
    assert customer.get("/admin/dashboard").status_code == 200  # roles come from the DB, not the JWT


def test_crew_can_only_touch_assigned_jobs(client, admin, customer, crew) -> None:  # noqa: ANN001
    qid = _priced_quote(customer, admin)
    job_id = customer.post(f"/quotes/{qid}/accept").json()["job_id"]
    assert crew.put(f"/jobs/{job_id}/status", json={"status": "in_progress"}).status_code == 404
    assert crew.post(f"/jobs/{job_id}/photos-presigned", params={"filename": "a.jpg"}).status_code == 404
    assert customer.put(f"/jobs/{job_id}/status", json={"status": "in_progress"}).status_code == 403
    assert customer.post(f"/jobs/{job_id}/cancel").status_code == 403
    assert crew.get("/jobs").json() == []
    # The contract is not signed yet, so even staff cannot start the job
    assert admin.put(f"/jobs/{job_id}/status", json={"status": "in_progress"}).status_code == 409
    assert admin.put(f"/jobs/{job_id}/status", json={"status": "bogus"}).status_code == 422


def test_admin_user_management_and_anonymisation(client, admin, customer) -> None:  # noqa: ANN001
    assert admin.get(f"/account/users/{customer.id}").json()["email"] == customer.user.email
    r = admin.patch(f"/account/users/{customer.id}", json={"full_name": "Renamed", "phone": None})
    assert r.status_code == 200 and r.json()["full_name"] == "Renamed" and r.json()["phone"] is None
    assert admin.delete(f"/account/users/{admin.id}").status_code == 409
    assert admin.delete(f"/account/users/{customer.id}").status_code == 200
    gone = admin.get(f"/account/users/{customer.id}").json()
    assert gone["is_anonymized"] and not gone["is_active"] and gone["email"].endswith("@anonymized.invalid")
    assert customer.get("/account/me").status_code == 401


def test_self_service_account_deletion(client, admin, customer) -> None:  # noqa: ANN001
    customer.post("/quotes/request", json=QUOTE_REQUEST)
    r = customer.delete("/account/delete")
    assert r.status_code == 200 and "message" in r.json()
    assert customer.get("/account/me").status_code == 401
    (row,) = admin.get("/quotes").json()
    assert row["contact_email"] is None and row["status"] == "rejected" and row["address_from"] == "[removed]"
    assert admin.delete("/account/delete").status_code == 409  # last admin is protected


def test_profile_image_must_be_own_upload(client, customer) -> None:  # noqa: ANN001
    r = customer.put("/account/me", json={"profile_image_url": "https://tracker.example/pixel.png"})
    assert r.status_code == 422
    url = customer.post("/quotes/presigned-url", params={"filename": "me.png", "content_type": "image/png"}).json()["url"]
    assert client.put(url, content=b"\x89PNG", headers={"Content-Type": "image/png"}).status_code == 200
    r = customer.put("/account/me", json={"profile_image_url": url.split("?")[0], "full_name": "Carla C"})
    assert r.status_code == 200 and r.json()["profile_image_url"] == url.split("?")[0]
    other = Actor(client, "customer")
    assert other.put("/account/me", json={"profile_image_url": url.split("?")[0]}).status_code == 422
