"""Parses the frontend's real API client (src/lib/api.ts) and checks that every call it makes
is served by this backend with the same method and path shape."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

API_TS = Path(__file__).resolve().parents[2] / "src" / "lib" / "api.ts"
CALL = re.compile(r"\bapi\s*\.\s*(get|post|put|patch|delete)\s*(?:<[^>(]*>)?\s*\(\s*([\"`])(.+?)\2", re.S)


def _norm(path: str) -> str:
    path = re.sub(r"\$\{[^}]+\}", "{}", path)  # template params
    return re.sub(r"\{[^}]+\}", "{}", path)  # FastAPI params


def frontend_calls() -> set[tuple[str, str]]:
    src = API_TS.read_text(encoding="utf-8")
    calls = {(m.upper(), _norm(p)) for m, _, p in CALL.findall(src)}
    if "`${BASE}/auth/refresh`" in src:
        calls.add(("POST", "/auth/refresh"))
    return calls


@pytest.mark.skipif(not API_TS.exists(), reason="frontend source not present")
def test_every_frontend_call_has_a_backend_route() -> None:
    from app.main import app

    served = {(m, _norm(r.path)) for r in app.routes for m in (getattr(r, "methods", None) or [])}
    calls = frontend_calls()
    assert len(calls) >= 55, f"parser found too few calls ({len(calls)}); api.ts format changed?"
    missing = sorted(calls - served)
    assert not missing, f"frontend calls without a backend route: {missing}"


def test_openapi_documents_gap_routes() -> None:
    """Routes the brief says were missing from the legacy OpenAPI are documented now."""
    from app.main import app

    paths = app.openapi()["paths"]
    for p, m in [("/support/tickets", "get"), ("/support/my-tickets", "get"), ("/support/ticket/{ticket_id}", "get"),
                 ("/support/ticket/{ticket_id}/close", "post"), ("/contact", "post"), ("/contact", "get"),
                 ("/jobs/{job_id}/photos-presigned", "post"), ("/jobs/{job_id}/photos", "post"),
                 ("/uploads/{key}", "put")]:
        assert m in paths.get(p, {}), f"{m.upper()} {p} missing from OpenAPI"
    assert "application/pdf" in paths["/quotes/{quote_id}/pdf"]["get"]["responses"]["200"]["content"]
