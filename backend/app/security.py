"""Password hashing, JWT access tokens and opaque refresh/reset tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings
from app.db import utcnow

_hasher = PasswordHasher()  # Argon2id with library-recommended parameters
# Used to equalise timing when the e-mail address is unknown (prevents user enumeration by timing).
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")

ACCESS_TOKEN_TYPE = "access"
JWT_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def _is_bcrypt(password_hash: str) -> bool:
    return password_hash.startswith(("$2a$", "$2b$", "$2y$"))


def verify_password(password: str, password_hash: str | None) -> bool:
    # Accounts created by the previous backend use bcrypt; they are upgraded to Argon2id on the
    # next successful login (see password_needs_rehash).
    if password_hash and _is_bcrypt(password_hash):
        import bcrypt

        try:
            return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("utf-8"))
        except ValueError:
            return False
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _is_bcrypt(password_hash) or _hasher.check_needs_rehash(password_hash)


def new_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


REFRESH_TOKEN_TYPE = "refresh"


@dataclass(frozen=True)
class AccessClaims:
    user_id: int


def password_fingerprint(password_hash: str) -> str:
    """Short, non-reversible tag of the current password hash. Embedded in refresh tokens so a
    password change or reset invalidates every outstanding refresh token without server state."""
    return hashlib.sha256(("pwf:" + password_hash).encode()).hexdigest()[:16]


def _encode(payload: dict, ttl_seconds: int) -> str:
    s = get_settings()
    now = utcnow()
    payload = {**payload, "iat": int(now.timestamp()),
               "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()), "jti": uuid.uuid4().hex}
    return jwt.encode(payload, s.JWT_SECRET.get_secret_value(), algorithm=JWT_ALGORITHM)


def _decode(token: str, expected_type: str) -> dict | None:
    try:
        payload = jwt.decode(token, get_settings().JWT_SECRET.get_secret_value(), algorithms=[JWT_ALGORITHM],
                             options={"require": ["exp", "iat", "sub", "typ"]})
    except jwt.PyJWTError:
        return None
    return payload if payload.get("typ") == expected_type else None


def create_access_token(user_id: int) -> str:
    """Identifiers only - never roles, e-mail or other personal data. Roles are read from the
    database on every request, so role changes and deactivation apply immediately."""
    return _encode({"sub": str(user_id), "typ": ACCESS_TOKEN_TYPE}, get_settings().JWT_ACCESS_TOKEN_TTL)


def create_refresh_token(user_id: int, password_hash: str) -> str:
    return _encode({"sub": str(user_id), "typ": REFRESH_TOKEN_TYPE, "pwf": password_fingerprint(password_hash)},
                   get_settings().JWT_REFRESH_TOKEN_TTL)


def decode_access_token(token: str) -> AccessClaims | None:
    payload = _decode(token, ACCESS_TOKEN_TYPE)
    try:
        return AccessClaims(user_id=int(payload["sub"])) if payload else None
    except (TypeError, ValueError):
        return None


def decode_refresh_token(token: str) -> tuple[int, str] | None:
    """Returns (user_id, password fingerprint) for a valid refresh token."""
    payload = _decode(token, REFRESH_TOKEN_TYPE)
    try:
        return (int(payload["sub"]), str(payload.get("pwf", ""))) if payload else None
    except (TypeError, ValueError):
        return None


def sign_value(value: str) -> str:
    """HMAC-SHA256 (hex) with a key derived from JWT_SECRET; used for upload URL signatures."""
    key = hashlib.sha256(b"upload-signing:" + get_settings().JWT_SECRET.get_secret_value().encode()).digest()
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()
