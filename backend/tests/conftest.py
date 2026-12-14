"""Test fixtures. Every test gets a fresh database and fresh provider fakes.

* Default database: a temporary SQLite file. Set TEST_DATABASE_URL to run against Postgres
  (e.g. a disposable local container) - never point it at a real Supabase project.
* Payments, accounting, mail and storage use in-process fakes: no network, no real money.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="sds-tests-"))
os.environ.update({
    "APP_ENV": "test",
    "SUPABASE_DB_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite:///{(_TMP / 'test.db').as_posix()}"),
    "JWT_SECRET": "test-secret-" + "x" * 40,
    "APP_ORIGIN": "http://localhost:3000",
    "PUBLIC_API_URL": "http://testserver",
    "CORS_ORIGINS": "http://localhost:3000",
    "PAYMENT_PROVIDER": "fake",
    "ACCOUNTING_PROVIDER": "fake",
    "MAIL_PROVIDER": "memory",
    "STORAGE_BACKEND": "local",
    "OBJECT_STORAGE_BUCKET": "sds-uploads",
    "LOCAL_STORAGE_DIR": str(_TMP / "storage"),
    "RATE_LIMIT_ENABLED": "false",
    "WORKER_ENABLED": "false",
    "LOG_LEVEL": "WARNING",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbmod  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base  # noqa: E402
from app.models import User  # noqa: E402
from app.ratelimit import limiter  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services import accounting, accounting_sync, mail, payments, storage  # noqa: E402

PASSWORD = "Sup3r-secret-pass"


@pytest.fixture(autouse=True)
def fresh_env(tmp_path: Path) -> Iterator[None]:
    get_settings.cache_clear()
    dbmod.configure(get_settings().database_url)
    engine = dbmod.get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    payments.set_payment_provider(payments.FakePaymentProvider())
    accounting.set_accounting_provider(accounting.FakeAccountingProvider())
    mail.set_mailer(mail.MemoryMailer())
    storage.set_storage(storage.LocalStorage(str(tmp_path / "storage")))
    limiter.reset()
    accounting_sync.reset_state()
    yield
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():  # noqa: ANN201
    with dbmod.session_factory()() as session:
        yield session


def make_user(role: str, email: str | None = None, name: str | None = None) -> User:
    with dbmod.session_factory()() as s:
        u = User(email=email or f"{role}-{os.urandom(3).hex()}@example.com", password_hash=hash_password(PASSWORD),
                 full_name=name or f"Test {role.title()}", role=role, phone="+31600000000")
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
        return u


def login(client: TestClient, user: User) -> dict[str, str]:
    r = client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class Actor:
    def __init__(self, client: TestClient, role: str, name: str | None = None) -> None:
        self.user = make_user(role, name=name)
        self.headers = login(client, self.user)
        self.client = client

    @property
    def id(self) -> int:
        return self.user.id

    def get(self, url: str, **kw):  # noqa: ANN003, ANN201
        return self.client.get(url, headers=self.headers, **kw)

    def post(self, url: str, **kw):  # noqa: ANN003, ANN201
        return self.client.post(url, headers=self.headers, **kw)

    def put(self, url: str, **kw):  # noqa: ANN003, ANN201
        return self.client.put(url, headers=self.headers, **kw)

    def patch(self, url: str, **kw):  # noqa: ANN003, ANN201
        return self.client.patch(url, headers=self.headers, **kw)

    def delete(self, url: str, **kw):  # noqa: ANN003, ANN201
        return self.client.delete(url, headers=self.headers, **kw)


@pytest.fixture
def admin(client: TestClient) -> Actor:
    return Actor(client, "admin", "Ada Admin")


@pytest.fixture
def customer(client: TestClient) -> Actor:
    return Actor(client, "customer", "Carla Customer")


@pytest.fixture
def crew(client: TestClient) -> Actor:
    return Actor(client, "crew", "Chris Crew")


QUOTE_REQUEST = {
    "move_type": "residential-moving",
    "address_from": "Kerkstraat 1, 1017 GA Amsterdam",
    "address_to": "Oudegracht 99, 3511 AB Utrecht",
    "description": "Two bedroom apartment, third floor, no elevator, piano.",
    "contact_name": "Carla Customer",
    "contact_email": "carla@example.test",
    "contact_phone": "+31611111111",
    "move_date": "2027-02-01",
    "delivery_date": "2027-02-02",
    "additional_services": ["packing", "storage"],
}
