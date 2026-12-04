"""Alembic environment. Uses SUPABASE_DB_URL (via app settings) unless a connection is supplied
programmatically (tests pass one through `config.attributes["connection"]`)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from app import models  # noqa: F401 - registers tables on Base.metadata
from app.config import get_settings
from app.db import Base

config = context.config
target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):  # noqa: ANN001, ANN201
    """Render app TypeDecorators as plain SQLAlchemy types so migrations never import app code."""
    if type_ == "type":
        name = obj.__class__.__name__
        if name == "UTCDateTime":
            return "sa.DateTime(timezone=True)"
        if name == "Money":
            return "sa.Numeric(12, 2)"
    return False


def _configure(**kw) -> None:  # noqa: ANN003
    context.configure(target_metadata=target_metadata, render_item=render_item, compare_type=True,
                      compare_server_default=True, **kw)


def run_migrations_offline() -> None:
    _configure(url=get_settings().database_url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = engine_from_config({"sqlalchemy.url": get_settings().database_url}, prefix="sqlalchemy.",
                                poolclass=pool.NullPool)
    with engine.connect() as conn:
        _configure(connection=conn)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
