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


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


@dataclass(frozen=True)
class AccessClaims:
    user_id: int
    session_family: str
    token_version: int


def create_access_token(user_id: int, session_family: str, token_version: int) -> str:
    """Access tokens carry only identifiers - never roles, e-mail or other personal data.
    Roles are loaded from the database on every request so changes apply immediately."""
    s = get_settings()
    now = utcnow()
    payload = {
        "sub": str(user_id),
        "typ": ACCESS_TOKEN_TYPE,
        "sid": session_family,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=s.JWT_ACCESS_TOKEN_TTL)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, s.JWT_SECRET.get_secret_value(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> AccessClaims | None:
    s = get_settings()
    try:
        payload = jwt.decode(
            token,
            s.JWT_SECRET.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "iat", "sub", "typ"]},
        )
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != ACCESS_TOKEN_TYPE:
        return None
    try:
        return AccessClaims(
            user_id=int(payload["sub"]),
            session_family=str(payload.get("sid", "")),
            token_version=int(payload.get("ver", 0)),
        )
    except (TypeError, ValueError):
        return None


def sign_value(value: str) -> str:
    """HMAC-SHA256 (hex) with a key derived from JWT_SECRET; used for upload URL signatures."""
    key = hashlib.sha256(b"upload-signing:" + get_settings().JWT_SECRET.get_secret_value().encode()).digest()
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()
