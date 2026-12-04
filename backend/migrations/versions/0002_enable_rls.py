"""Enable Row Level Security on every application table (Supabase hardening).

Supabase exposes the `public` schema through its auto-generated REST/GraphQL API using the
public anon key. With RLS enabled and no policies, the `anon` and `authenticated` roles can
read/write nothing; this API connects as the table owner, which bypasses RLS. No-op on SQLite.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = [
    "users", "refresh_sessions", "password_reset_tokens", "uploaded_assets", "quotes", "quote_line_items",
    "quote_counter_offers", "contracts", "contract_signatures", "jobs", "job_crew_assignments",
    "job_status_history", "job_photos", "invoices", "payments", "provider_events", "outbox_jobs",
    "support_tickets", "contact_messages", "notifications",
]


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t in TABLES:
        op.execute(f'ALTER TABLE public."{t}" ENABLE ROW LEVEL SECURITY')
    op.execute("""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon';
          END IF;
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM authenticated';
          END IF;
        END $$;
    """)


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t in TABLES:
        op.execute(f'ALTER TABLE public."{t}" DISABLE ROW LEVEL SECURITY')
