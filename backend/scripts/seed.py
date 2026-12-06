"""Seed a LOCAL development database with fake data.

    cd backend && python -m scripts.init_dev_db && python -m scripts.seed

Refuses to run unless the database is SQLite or on localhost - the real database is shared
with the previous backend and must never receive fake data.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import select

from app.config import get_settings
from app.db import session_factory, utcnow
from app.models import Quote, QuoteRequest, User
from app.security import hash_password

DEV_PASSWORD = "dev-password-123"


def _is_local(url: str) -> bool:
    if url.startswith("sqlite"):
        return True
    host = urlparse(url.replace("+psycopg", "")).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1")


def main() -> None:
    s = get_settings()
    if s.APP_ENV == "production" or not _is_local(s.database_url):
        raise SystemExit("Refusing to seed: only local databases (SQLite or localhost) can be seeded.")
    with session_factory()() as db:
        users = {}
        for role in ("admin", "dispatcher", "finance", "crew", "customer"):
            email = f"{role}@example.com"
            u = db.scalar(select(User).where(User.email == email))
            if u is None:
                u = User(email=email, password_hash=hash_password(DEV_PASSWORD), full_name=f"Demo {role.title()}",
                         role=role, phone="+31600000000")
                db.add(u)
            users[role] = u
        db.flush()
        if db.scalar(select(QuoteRequest.id).limit(1)) is None:
            now = utcnow()
            req = QuoteRequest(customer_id=users["customer"].id, status="quoted", move_type="residential-moving",
                               address_from="Damrak 1, 1012 LG Amsterdam", address_to="Neude 1, 3512 AD Utrecht",
                               description="Demo request: one-bedroom apartment, second floor.",
                               contact_name="Demo Customer")
            db.add(req)
            db.flush()
            db.add(Quote(quote_request_id=req.id, customer_id=req.customer_id, quote_number=f"Q-{now.year}-{req.id:06d}",
                         total_price=Decimal("950.00"), valid_until=now + timedelta(days=14), status="quoted",
                         line_items=[{"description": "Movers", "quantity": 2, "amount": "392.56"}]))
        db.commit()
    print("Seeded fake users (admin|dispatcher|finance|crew|customer)@example.com with password:", DEV_PASSWORD)


if __name__ == "__main__":
    main()
