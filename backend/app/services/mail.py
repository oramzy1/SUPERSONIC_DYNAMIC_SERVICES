"""Transactional e-mail behind a small interface (console for dev, SMTP for production,
in-memory for tests). Sending happens after the response via FastAPI BackgroundTasks."""

from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from app.config import get_settings

logger = logging.getLogger("sds.mail")


@dataclass
class Mail:
    to: str
    subject: str
    body: str


class Mailer(Protocol):
    def send(self, mail: Mail) -> None: ...


class ConsoleMailer:
    """Development only: logs recipient/subject; prints the body only outside production."""

    def send(self, mail: Mail) -> None:
        s = get_settings()
        extra = {"to": mail.to, "subject": mail.subject}
        if s.APP_ENV in ("development", "test"):
            extra["body_dev_only"] = mail.body
        logger.info("mail (console)", extra={"extra_fields": extra})


@dataclass
class MemoryMailer:
    outbox: list[Mail] = field(default_factory=list)

    def send(self, mail: Mail) -> None:
        self.outbox.append(mail)


class SmtpMailer:
    def send(self, mail: Mail) -> None:
        s = get_settings()
        if not s.MAIL_PROVIDER_HOST:
            raise RuntimeError("MAIL_PROVIDER_HOST is not configured")
        msg = EmailMessage()
        msg["From"] = s.MAIL_FROM
        msg["To"] = mail.to
        msg["Subject"] = mail.subject
        msg.set_content(mail.body)
        with smtplib.SMTP(s.MAIL_PROVIDER_HOST, s.MAIL_PROVIDER_PORT, timeout=20) as smtp:
            if s.MAIL_PROVIDER_USE_TLS:
                smtp.starttls(context=ssl.create_default_context())
            if s.MAIL_PROVIDER_USERNAME and s.MAIL_PROVIDER_PASSWORD:
                smtp.login(s.MAIL_PROVIDER_USERNAME, s.MAIL_PROVIDER_PASSWORD.get_secret_value())
            smtp.send_message(msg)


_mailer: Mailer | None = None


def get_mailer() -> Mailer:
    global _mailer
    if _mailer is None:
        provider = get_settings().MAIL_PROVIDER
        _mailer = SmtpMailer() if provider == "smtp" else MemoryMailer() if provider == "memory" else ConsoleMailer()
    return _mailer


def set_mailer(mailer: Mailer | None) -> None:
    global _mailer
    _mailer = mailer


def send_safely(mail: Mail) -> None:
    """Never let an e-mail failure break a request; log without the body (may hold tokens)."""
    try:
        get_mailer().send(mail)
    except Exception:  # noqa: BLE001
        logger.exception("mail delivery failed", extra={"extra_fields": {"to": mail.to, "subject": mail.subject}})
