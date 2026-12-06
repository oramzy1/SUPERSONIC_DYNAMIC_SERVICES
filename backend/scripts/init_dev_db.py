"""Create a LOCAL development/test copy of the legacy schema (tables + Postgres enum types).

    cd backend && python -m scripts.init_dev_db

This backend never creates or alters tables in a shared database: production uses the existing
legacy schema as-is. This script refuses to run when APP_ENV=production, and refuses to touch a
database that already has a `users` table.
"""

from __future__ import annotations

from sqlalchemy import inspect, text

from app import models  # noqa: F401 - registers tables
from app.config import get_settings
from app.db import Base, get_engine

ENUMS = {
    "userrole": ("customer", "admin", "dispatcher", "crew", "finance"),
    "quoterequeststatus": ("pending", "reviewed", "quoted", "counter_offered", "accepted", "rejected", "expired"),
    "jobstatus": ("confirmed", "in_progress", "completed", "cancelled"),
    "invoicestatus": ("draft", "sent", "paid", "cancelled", "overdue"),
    "invoicetype": ("standard", "cancellation"),
}


def main() -> None:
    if get_settings().APP_ENV == "production":
        raise SystemExit("Refusing to run against production.")
    engine = get_engine()
    if inspect(engine).has_table("users"):
        raise SystemExit("Database already has tables; nothing done.")
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            for name, values in ENUMS.items():
                labels = ", ".join(f"'{v}'" for v in values)
                conn.execute(text(f"CREATE TYPE {name} AS ENUM ({labels})"))
        Base.metadata.create_all(conn)
    print("Local legacy-compatible schema created.")


if __name__ == "__main__":
    main()
