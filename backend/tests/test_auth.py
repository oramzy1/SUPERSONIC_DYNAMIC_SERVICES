from __future__ import annotations

import jwt

from app.services import mail
from tests.conftest import PASSWORD, login, make_user

REG = {"email": "New.User@Example.com", "password": "longenough1", "password_confirmation": "longenough1",
       "full_name": "New User", "phone": "+31 6 1234"}


def test_register_login_me_shapes(client) -> None:  # noqa: ANN001
    r = client.post("/auth/register", json=REG)
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"user_id", "role", "access_token", "refresh_token"} and body["role"] == "customer"
    me = client.get("/account/me", headers={"Authorization": f"Bearer {body['access_token']}"}).json()
    assert set(me) == {"id", "email", "full_name", "phone", "profile_image_url", "role", "is_active",
                       "is_anonymized", "created_at"}
    assert me["email"] == "new.user@example.com"
    r = client.post("/auth/login", json={"email": "NEW.user@example.com", "password": "longenough1"})
    assert r.status_code == 200 and set(r.json()) == {"role", "access_token", "refresh_token"}
    claims = jwt.decode(r.json()["access_token"], options={"verify_signature": False})
    assert set(claims) == {"sub", "typ", "iat", "exp", "jti"}  # no PII / role in the token
    assert client.post("/auth/register", json=REG).status_code == 409


def test_register_role_rules(client) -> None:  # noqa: ANN001
    crew = client.post("/auth/register", json={**REG, "email": "crew@example.com", "role": "crew"})
    assert crew.status_code == 201 and crew.json()["role"] == "crew"
    for role in ("admin", "dispatcher", "finance", "superuser"):
        r = client.post("/auth/register", json={**REG, "email": f"{role}@example.com", "role": role})
        assert r.status_code == 403
    bad = client.post("/auth/register", json={**REG, "email": "x@example.com", "password_confirmation": "different1"})
    assert bad.status_code == 422 and isinstance(bad.json()["detail"], str)
    assert "longenough1" not in bad.text  # validation errors never echo passwords


def test_invalid_login_is_400_not_401(client) -> None:  # noqa: ANN001
    user = make_user("customer")
    r = client.post("/auth/login", json={"email": user.email, "password": "wrong-password"})
    assert r.status_code == 400 and r.json()["detail"] == "Invalid email or password."
    r = client.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    assert r.status_code == 400 and r.json()["detail"] == "Invalid email or password."


def test_unauthenticated_is_401(client) -> None:  # noqa: ANN001
    assert client.get("/account/me").status_code == 401
    assert client.get("/account/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_stateless_refresh(client) -> None:  # noqa: ANN001
    user = make_user("customer")
    tokens = client.post("/auth/login", json={"email": user.email, "password": PASSWORD}).json()
    r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200 and set(r.json()) == {"access_token", "refresh_token"}
    assert r.json()["refresh_token"] != tokens["refresh_token"]
    assert client.get("/account/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200
    # An access token is not accepted as a refresh token, and garbage is rejected
    assert client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]}).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": "nope"}).status_code == 401
    claims = jwt.decode(tokens["refresh_token"], options={"verify_signature": False})
    assert claims["typ"] == "refresh" and "email" not in claims and "role" not in claims


def test_deactivated_user_loses_access_immediately(client, admin) -> None:  # noqa: ANN001
    user = make_user("customer")
    tokens = client.post("/auth/login", json={"email": user.email, "password": PASSWORD}).json()
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert admin.delete(f"/account/users/{user.id}").status_code == 200
    assert client.get("/account/me", headers=h).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_logout_endpoint(client) -> None:  # noqa: ANN001
    user = make_user("customer")
    h = login(client, user)
    assert client.post("/auth/logout", headers=h).json() == {"message": "Logged out."}
    assert client.post("/auth/logout").status_code == 401


def test_forgot_and_reset_password(client) -> None:  # noqa: ANN001
    user = make_user("customer")
    outbox = mail.get_mailer().outbox  # type: ignore[attr-defined]
    unknown = client.post("/auth/password/forgot", json={"email": "nobody@example.com"})
    known = client.post("/auth/password/forgot", json={"email": user.email})
    assert unknown.status_code == known.status_code == 200
    assert unknown.json() == known.json()  # no account enumeration
    assert len(outbox) == 1
    link = next(line for line in outbox[0].body.splitlines() if "reset-password?token=" in line)
    token = link.split("token=")[1].strip()
    old_refresh = client.post("/auth/login", json={"email": user.email, "password": PASSWORD}).json()["refresh_token"]
    r = client.post("/auth/password/reset", json={"token": token, "new_password": "brand-new-pass",
                                                   "password_confirmation": "brand-new-pass"})
    assert r.status_code == 200
    assert client.post("/auth/password/reset", json={"token": token, "new_password": "another-pass1",
                                                      "password_confirmation": "another-pass1"}).status_code == 400
    assert client.post("/auth/login", json={"email": user.email, "password": "brand-new-pass"}).status_code == 200
    # The reset changed the password hash, so refresh tokens issued before it stop working
    assert client.post("/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401


def test_change_password_invalidates_refresh_tokens(client) -> None:  # noqa: ANN001
    user = make_user("customer")
    tokens = client.post("/auth/login", json={"email": user.email, "password": PASSWORD}).json()
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    r = client.put("/account/me/password", headers=h, json={"current_password": "wrong", "new_password": "whatever123"})
    assert r.status_code == 400
    r = client.put("/account/me/password", headers=h, json={"current_password": PASSWORD, "new_password": "whatever123"})
    assert r.status_code == 200
    assert client.get("/account/me", headers=h).status_code == 200  # access token valid until it expires
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    assert client.post("/auth/login", json={"email": user.email, "password": "whatever123"}).status_code == 200


def test_login_rate_limit(client, monkeypatch) -> None:  # noqa: ANN001
    from app.config import get_settings

    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    codes = [client.post("/auth/login", json={"email": "a@example.test", "password": "x"}).status_code
             for _ in range(12)]
    assert codes[:10] == [400] * 10 and codes[-1] == 429
