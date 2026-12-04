"""Authentication and authorisation dependencies."""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enums import FINANCE_ROLES, OPERATIONS_ROLES, STAFF_ROLES, Role
from app.models import RefreshSession, User
from app.security import AccessClaims, decode_access_token

bearer = HTTPBearer(auto_error=False, description="Access token from /auth/login or /auth/refresh")

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


class AuthContext:
    def __init__(self, user: User, claims: AccessClaims) -> None:
        self.user = user
        self.claims = claims


def _resolve(db: Session, creds: HTTPAuthorizationCredentials | None) -> AuthContext | None:
    if creds is None or creds.scheme.lower() != "bearer":
        return None
    claims = decode_access_token(creds.credentials)
    if claims is None:
        return None
    user = db.get(User, claims.user_id)
    if user is None or not user.is_active or user.is_anonymized or user.token_version != claims.token_version:
        return None
    # A revoked login (logout / password change / reuse detection) invalidates its access tokens too.
    revoked = db.scalar(
        select(RefreshSession.id).where(
            RefreshSession.family_id == claims.session_family, RefreshSession.revoked_at.is_not(None)
        ).limit(1)
    )
    if revoked is not None:
        return None
    return AuthContext(user, claims)


def get_auth(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> AuthContext:
    ctx = _resolve(db, creds)
    if ctx is None:
        raise _UNAUTHORIZED
    return ctx


def get_current_user(ctx: AuthContext = Depends(get_auth)) -> User:
    return ctx.user


def get_optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User | None:
    """For public endpoints: an invalid/expired token is treated as anonymous (never 401), so a
    stale token in the browser cannot bounce a visitor of a public page to /login."""
    ctx = _resolve(db, creds)
    return ctx.user if ctx else None


def require_roles(*roles: Role | Iterable[Role]):
    allowed: set[str] = set()
    for r in roles:
        if isinstance(r, Role):
            allowed.add(r.value)
        else:
            allowed.update(x.value for x in r)

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission to do this.")
        return user

    return dependency


def is_staff(user: User | None) -> bool:
    return user is not None and user.role in {r.value for r in STAFF_ROLES}


def is_operations(user: User | None) -> bool:
    return user is not None and user.role in {r.value for r in OPERATIONS_ROLES}


def is_finance(user: User | None) -> bool:
    return user is not None and user.role in {r.value for r in FINANCE_ROLES}


require_staff = require_roles(STAFF_ROLES)
require_operations = require_roles(OPERATIONS_ROLES)
require_finance = require_roles(FINANCE_ROLES)
require_admin = require_roles(Role.ADMIN)
