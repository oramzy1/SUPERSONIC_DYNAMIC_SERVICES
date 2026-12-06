"""Authentication. Stateless: access and refresh tokens are signed JWTs; nothing about sessions
is stored, so the legacy database is used unchanged.

* Refresh tokens carry a fingerprint of the user's password hash, so a password change or
  reset invalidates all of them.
* Deactivated or anonymised users are rejected on every request and refresh.
* Logout is client-side (the frontend discards its tokens); the endpoint exists for
  compatibility.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import schemas as S
from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import get_current_user
from app.enums import SELF_REGISTER_ROLES, NotificationEntity, Role
from app.models import PasswordResetToken, User
from app.ratelimit import check_key, rate_limit
from app.security import (
    constant_time_equals,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    new_opaque_token,
    password_fingerprint,
    password_needs_rehash,
    sha256_hex,
    verify_password,
)
from app.services import notifications as N
from app.services.mail import Mail, send_safely

router = APIRouter(prefix="/auth", tags=["Authentication"])

GENERIC_FORGOT = "If an account exists for that e-mail address, a password reset link has been sent."


def issue_tokens(user: User) -> tuple[str, str]:
    return create_access_token(user.id), create_refresh_token(user.id, user.password_hash)


@router.post("/register", response_model=S.RegisterResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("register", 10, 3600))])
def register(body: S.RegisterRequest, db: Session = Depends(get_db)) -> S.RegisterResponse:
    if body.password != body.password_confirmation:
        raise HTTPException(status_code=422, detail="Passwords do not match.")
    role = (body.role or Role.CUSTOMER.value).strip().lower()
    if role not in {r.value for r in SELF_REGISTER_ROLES}:
        raise HTTPException(status_code=403, detail="This role cannot be self-assigned.")
    if role == Role.CREW.value and not get_settings().ALLOW_CREW_SELF_REGISTRATION:
        raise HTTPException(status_code=403, detail="Crew registration is currently closed.")
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="An account with this e-mail address already exists.")
    user = User(email=email, password_hash=hash_password(body.password), full_name=body.full_name,
                phone=body.phone or None, role=role)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this e-mail address already exists.") from None
    if role == Role.CREW.value:
        N.notify_staff(db, roles=(Role.ADMIN,), type="alert", title="New crew member registered",
                       message=f"{user.full_name} created a crew account.",
                       entity_type=NotificationEntity.ACCOUNT, entity_id=user.id)
    db.commit()
    access, refresh = issue_tokens(user)
    return S.RegisterResponse(user_id=user.id, role=user.role, access_token=access, refresh_token=refresh)


@router.post("/login", response_model=S.LoginResponse, dependencies=[Depends(rate_limit("login", 10, 60))])
def login(body: S.LoginRequest, db: Session = Depends(get_db)) -> S.LoginResponse:
    email = body.email.strip().lower()
    check_key("login-email", email, 10, 900)
    user = db.scalar(select(User).where(User.email == email))
    # 400 rather than 401: the frontend's axios interceptor treats every 401 as an expired
    # session and redirects, which would hide this message from the login form.
    invalid = HTTPException(status_code=400, detail="Invalid email or password.")
    if not verify_password(body.password, user.password_hash if user else None) or user is None:
        raise invalid
    if not user.is_active or user.is_anonymized:
        raise invalid
    if password_needs_rehash(user.password_hash):  # e.g. legacy bcrypt -> Argon2id
        user.password_hash = hash_password(body.password)
        db.commit()
    access, refresh = issue_tokens(user)
    return S.LoginResponse(role=user.role, access_token=access, refresh_token=refresh)


@router.post("/refresh", response_model=S.RefreshResponse, dependencies=[Depends(rate_limit("refresh", 60, 60))])
def refresh(body: S.RefreshRequest, db: Session = Depends(get_db)) -> S.RefreshResponse:
    unauthorized = HTTPException(status_code=401, detail="Invalid or expired refresh token.",
                                 headers={"WWW-Authenticate": "Bearer"})
    decoded = decode_refresh_token(body.refresh_token)
    if decoded is None:
        raise unauthorized
    user_id, fingerprint = decoded
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.is_anonymized:
        raise unauthorized
    if not constant_time_equals(fingerprint, password_fingerprint(user.password_hash)):
        raise unauthorized  # password changed since the token was issued
    access, new_refresh = issue_tokens(user)
    return S.RefreshResponse(access_token=access, refresh_token=new_refresh)


@router.post("/logout", response_model=S.MessageResponse)
def logout(_: User = Depends(get_current_user)) -> S.MessageResponse:
    return S.MessageResponse(message="Logged out.")


@router.post("/password/forgot", response_model=S.ForgotPasswordResponse,
             dependencies=[Depends(rate_limit("forgot", 5, 900))])
def password_forgot(body: S.ForgotPasswordRequest, background: BackgroundTasks,
                    db: Session = Depends(get_db)) -> S.ForgotPasswordResponse:
    s = get_settings()
    email = body.email.lower()
    check_key("forgot-email", email, 3, 3600)
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and user.is_active and not user.is_anonymized:
        db.execute(update(PasswordResetToken).where(PasswordResetToken.user_id == user.id,
                                                    PasswordResetToken.used.is_(False)).values(used=True))
        token = new_opaque_token(32)
        db.add(PasswordResetToken(user_id=user.id, token_hash=sha256_hex(token), used=False,
                                  expires_at=utcnow() + timedelta(seconds=s.PASSWORD_RESET_TTL)))
        db.commit()
        link = f"{s.APP_ORIGIN}/reset-password?token={token}"
        background.add_task(send_safely, Mail(
            to=user.email, subject="Reset your password",
            body=(f"Hello {user.full_name},\n\nUse this link to choose a new password (valid for "
                  f"{s.PASSWORD_RESET_TTL // 60} minutes):\n{link}\n\nIf you did not request this, ignore this e-mail.\n\n"
                  f"{s.COMPANY_NAME}"),
        ))
    # Identical response whether or not the account exists (no account enumeration).
    return S.ForgotPasswordResponse(message=GENERIC_FORGOT)


@router.post("/password/reset", response_model=S.ResetPasswordResponse,
             dependencies=[Depends(rate_limit("reset", 10, 900))])
def password_reset(body: S.ResetPasswordRequest, db: Session = Depends(get_db)) -> S.ResetPasswordResponse:
    if body.new_password != body.password_confirmation:
        raise HTTPException(status_code=422, detail="Passwords do not match.")
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == sha256_hex(body.token)))
    if row is None or row.used or row.expires_at < utcnow():
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired.")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.is_anonymized:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired.")
    row.used = True
    user.password_hash = hash_password(body.new_password)  # also invalidates all refresh tokens
    db.commit()
    return S.ResetPasswordResponse(message="Your password has been reset. You can now sign in.")
