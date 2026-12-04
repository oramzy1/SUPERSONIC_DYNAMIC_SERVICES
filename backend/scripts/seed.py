"""Seed a DEVELOPMENT database with fake data. Refuses to run when APP_ENV=production.

    cd backend && python -m scripts.seed

Creates one account per role (password printed below, all fake @example.com addresses) and a
priced quote so the UI has something to show."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.config import get_settings
from app.db import session_factory, utcnow
from app.models import Quote, User
from app.security import hash_password

DEV_PASSWORD = "dev-password-123"


def main() -> None:
    s = get_settings()
    if s.APP_ENV == "production":
        raise SystemExit("Refusing to seed a production database.")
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
        if db.scalar(select(Quote.id).limit(1)) is None:
            now = utcnow()
            q = Quote(customer_id=users["customer"].id, status="quoted", move_type="residential-moving",
                      address_from="Damrak 1, 1012 LG Amsterdam", address_to="Neude 1, 3512 AD Utrecht",
                      description="Demo request: one-bedroom apartment, second floor.", contact_name="Demo Customer",
                      amount=Decimal("950.00"), valid_until=now + timedelta(days=14), quoted_at=now,
                      quoted_by_id=users["admin"].id)
            db.add(q)
            db.flush()
            q.quote_number = f"Q-{now.year}-{q.id:06d}"
        db.commit()
    print("Seeded fake users (admin|dispatcher|finance|crew|customer)@example.com with password:", DEV_PASSWORD)


if __name__ == "__main__":
    main()
