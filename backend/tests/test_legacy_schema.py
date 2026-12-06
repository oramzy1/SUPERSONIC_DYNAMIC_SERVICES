"""The ORM must mirror the production (legacy) schema exactly, so this backend and the previous
one can run against the same database. The fixture is a structure-only dump of production
(information_schema.columns; no data)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import JSON, Boolean, Date, Enum, Integer, Numeric, String, Text

from app.db import Base, Money, UTCDateTime

FIXTURE = Path(__file__).parent / "fixtures" / "legacy_schema.txt"


def _production_columns() -> dict[str, dict[str, tuple[str, str, int | None, bool]]]:
    tables: dict[str, dict] = {}
    section = None
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.startswith("=="):
            section = line
            continue
        if not section or "COLUMNS" not in section:
            continue
        parts = [p.strip() for p in line.split("|")]
        table, col, data_type, udt, length, *_rest = parts
        nullable = parts[7] == "YES"
        tables.setdefault(table, {})[col] = (data_type, udt, int(length) if length else None, nullable)
    return tables


def _orm_type(col) -> tuple[str, str | None, int | None]:  # noqa: ANN001
    t = col.type
    if isinstance(t, UTCDateTime):
        return "timestamp with time zone", None, None
    if isinstance(t, Money):
        return "numeric", None, None
    if isinstance(t, Enum):
        return "USER-DEFINED", t.name, None
    if isinstance(t, JSON):
        return "json", None, None
    if isinstance(t, Boolean):
        return "boolean", None, None
    if isinstance(t, Date):
        return "date", None, None
    if isinstance(t, Text):
        return "text", None, None
    if isinstance(t, String):
        return "character varying", None, t.length
    if isinstance(t, Integer):
        return "integer", None, None
    if isinstance(t, Numeric):
        return "numeric", None, None
    raise AssertionError(f"unmapped type {t!r}")


def test_orm_matches_production_schema_exactly() -> None:
    prod = _production_columns()
    orm = {t.name: t for t in Base.metadata.sorted_tables}
    assert set(orm) == set(prod), f"table set differs: orm-only={set(orm) - set(prod)} prod-only={set(prod) - set(orm)}"
    problems = []
    for name, table in orm.items():
        cols = {c.name: c for c in table.columns}
        if set(cols) != set(prod[name]):
            problems.append(f"{name}: columns differ orm-only={set(cols) - set(prod[name])} "
                            f"prod-only={set(prod[name]) - set(cols)}")
            continue
        for cname, col in cols.items():
            p_type, p_udt, p_len, p_null = prod[name][cname]
            o_type, o_udt, o_len = _orm_type(col)
            if o_type != p_type or (o_udt and o_udt != p_udt) or (o_len and o_len != p_len):
                problems.append(f"{name}.{cname}: orm={o_type}/{o_udt}/{o_len} prod={p_type}/{p_udt}/{p_len}")
            if bool(col.nullable) != p_null and not col.primary_key:
                problems.append(f"{name}.{cname}: nullable orm={col.nullable} prod={p_null}")
    assert not problems, "\n".join(problems)


def test_enum_values_match_production() -> None:
    from scripts.init_dev_db import ENUMS

    text = FIXTURE.read_text(encoding="utf-8")
    for name, values in ENUMS.items():
        assert f"{name} | {','.join(values)}" in text
