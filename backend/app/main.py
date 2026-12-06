"""FastAPI application factory. Production start command (Render):

    uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import get_settings
from app.db import session_factory
from app.observability import (
    RequestContextMiddleware,
    UnhandledErrorMiddleware,
    configure_logging,
    install_error_handlers,
)
from app.routers import account, auth, contracts, invoices, jobs, misc, quotes, uploads
from app.services.accounting_sync import AccountingWorker

logger = logging.getLogger("sds")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    worker: AccountingWorker | None = None
    if s.WORKER_ENABLED and s.APP_ENV != "test" and s.ACCOUNTING_PROVIDER != "disabled":
        worker = AccountingWorker(session_factory(), s.WORKER_POLL_SECONDS)
        worker.start()
    logger.info("startup", extra={"extra_fields": {"env": s.APP_ENV, "version": __version__,
                                                   "payments": s.PAYMENT_PROVIDER,
                                                   "accounting": s.ACCOUNTING_PROVIDER,
                                                   "storage": s.STORAGE_BACKEND}})
    yield
    if worker:
        worker.stop()


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.LOG_LEVEL)
    app = FastAPI(
        title="Supersonic Dynamic Services API",
        version=__version__,
        description="Backend for the Supersonic Dynamic Services web app. The contract mirrors "
                    "`src/lib/api.ts` / `src/lib/api-types.ts` in the frontend repository.",
        lifespan=lifespan,
        docs_url="/docs" if not s.is_production else None,
        redoc_url=None,
    )
    # Starlette wraps in reverse order: the first added is innermost. Errors are converted to
    # responses inside CORS so error responses still carry CORS headers.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=False,  # bearer tokens in headers, no cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["Content-Disposition", "X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    app.include_router(misc.health)
    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(misc.admin)
    app.include_router(quotes.router)
    app.include_router(contracts.router)
    app.include_router(jobs.router)
    app.include_router(invoices.router)
    app.include_router(invoices.webhooks)
    app.include_router(misc.support)
    app.include_router(misc.contact)
    app.include_router(misc.notifications)
    app.include_router(misc.payroll)
    app.include_router(uploads.router)
    return app


app = create_app()
