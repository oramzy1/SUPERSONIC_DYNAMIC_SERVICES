"""Application settings, read exclusively from environment variables.

Never hard-code secrets here. See `.env.example` for descriptions of every variable.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ── Runtime ────────────────────────────────────────────────
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    LOG_LEVEL: str = "INFO"
    # Public origin of the frontend (used for links in e-mails, contract URLs, payment redirects).
    APP_ORIGIN: str = "http://localhost:3000"
    # Public origin of THIS API (used for upload URLs, PDF URLs and the Mollie webhook URL).
    PUBLIC_API_URL: str = "http://localhost:8000"
    # Comma-separated list of browser origins allowed by CORS.
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173,http://localhost:8080"

    # ── Database (Supabase Postgres) ───────────────────────────
    SUPABASE_URL: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: SecretStr | None = None
    SUPABASE_DB_URL: SecretStr = SecretStr("sqlite:///./dev.db")
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5

    # ── Auth ───────────────────────────────────────────────────
    JWT_SECRET: SecretStr = SecretStr("dev-only-insecure-secret-change-me-please-0123456789")
    JWT_ACCESS_TOKEN_TTL: int = 900  # seconds
    JWT_REFRESH_TOKEN_TTL: int = 60 * 60 * 24 * 7  # seconds; stateless tokens cannot be revoked, keep short
    PASSWORD_RESET_TTL: int = 3600  # seconds
    ALLOW_CREW_SELF_REGISTRATION: bool = True

    # ── Object storage (S3-compatible: Supabase Storage S3 endpoint, R2, AWS S3) ─
    STORAGE_BACKEND: Literal["s3", "local"] = "local"
    OBJECT_STORAGE_ENDPOINT: str | None = None
    OBJECT_STORAGE_REGION: str = "eu-central-1"
    OBJECT_STORAGE_BUCKET: str = "sds-uploads"
    OBJECT_STORAGE_ACCESS_KEY: SecretStr | None = None
    OBJECT_STORAGE_SECRET_KEY: SecretStr | None = None
    LOCAL_STORAGE_DIR: str = "./.storage"
    UPLOAD_URL_TTL: int = 900  # seconds a signed upload URL stays valid
    UPLOAD_MAX_IMAGE_BYTES: int = 10 * 1024 * 1024
    UPLOAD_MAX_VIDEO_BYTES: int = 250 * 1024 * 1024

    # ── Payments (Mollie) ──────────────────────────────────────
    PAYMENT_PROVIDER: Literal["mollie", "fake"] = "fake"
    MOLLIE_API_KEY: SecretStr | None = None
    # Optional: signing secret for Mollie next-gen webhooks (X-Mollie-Signature). Classic
    # payment webhooks are verified by re-fetching the payment from the Mollie API.
    MOLLIE_WEBHOOK_SECRET: SecretStr | None = None

    # ── Accounting (Moneybird) ─────────────────────────────────
    ACCOUNTING_PROVIDER: Literal["moneybird", "fake", "disabled"] = "fake"
    MONEYBIRD_API_TOKEN: SecretStr | None = None
    MONEYBIRD_ADMINISTRATION_ID: str | None = None
    MONEYBIRD_TAX_RATE_ID: str | None = None
    MONEYBIRD_LEDGER_ACCOUNT_ID: str | None = None

    # ── Mail ───────────────────────────────────────────────────
    MAIL_PROVIDER: Literal["console", "smtp", "memory"] = "console"
    MAIL_PROVIDER_HOST: str | None = None
    MAIL_PROVIDER_PORT: int = 587
    MAIL_PROVIDER_USERNAME: str | None = None
    MAIL_PROVIDER_PASSWORD: SecretStr | None = None
    MAIL_PROVIDER_USE_TLS: bool = True
    MAIL_FROM: str = "Supersonic Dynamic Services <no-reply@example.com>"

    # ── Background worker (Moneybird reconciler) ───────────────
    WORKER_ENABLED: bool = True
    WORKER_POLL_SECONDS: int = 300

    # ── Business ───────────────────────────────────────────────
    COMPANY_NAME: str = "Supersonic Dynamic Services"
    COMPANY_ADDRESS: str = ""
    COMPANY_EMAIL: str = ""
    COMPANY_KVK: str = ""
    COMPANY_VAT_NUMBER: str = ""
    INVOICE_DUE_DAYS: int = 14
    CONTRACT_VALID_DAYS: int = 14
    CURRENCY: str = "EUR"
    BUSINESS_TIMEZONE: str = "Europe/Amsterdam"  # defines "today" on dashboards and payroll months

    # ── Rate limits (requests per window, per client IP) ───────
    RATE_LIMIT_ENABLED: bool = True

    @field_validator("APP_ORIGIN", "PUBLIC_API_URL")
    @classmethod
    def _strip_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def database_url(self) -> str:
        url = self.SUPABASE_DB_URL.get_secret_value()
        # Normalise driver name so a plain Supabase "postgresql://" string works with psycopg 3.
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.APP_ENV != "production":
            return self
        problems: list[str] = []
        if len(self.JWT_SECRET.get_secret_value()) < 32 or "dev-only" in self.JWT_SECRET.get_secret_value():
            problems.append("JWT_SECRET must be a random value of at least 32 characters")
        if self.database_url.startswith("sqlite"):
            problems.append("SUPABASE_DB_URL must point at Postgres in production")
        if self.PAYMENT_PROVIDER == "fake":
            problems.append("PAYMENT_PROVIDER=fake is not allowed in production")
        if self.ACCOUNTING_PROVIDER == "fake":
            problems.append("ACCOUNTING_PROVIDER=fake is not allowed in production (use moneybird or disabled)")
        if self.STORAGE_BACKEND == "local":
            problems.append("STORAGE_BACKEND=local is not allowed in production (ephemeral disk)")
        if self.MAIL_PROVIDER == "memory":
            problems.append("MAIL_PROVIDER=memory is not allowed in production")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
