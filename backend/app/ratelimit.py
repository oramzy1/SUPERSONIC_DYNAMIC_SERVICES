"""Small in-process sliding-window rate limiter used as a FastAPI dependency.

State is per process. The Render deployment runs a single process per instance; if you scale
to multiple instances, front the API with a shared limiter (e.g. Redis) - see README."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import get_settings


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                retry_after = int(window_seconds - (now - q[0])) + 1
                return False, retry_after
            q.append(now)
            if len(self._hits) > 50_000:  # crude memory bound
                for k in [k for k, v in self._hits.items() if not v][:10_000]:
                    self._hits.pop(k, None)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    # Uvicorn runs with --proxy-headers behind Render's proxy, so request.client is the real client.
    return request.client.host if request.client else "unknown"


def rate_limit(name: str, limit: int, window_seconds: int):
    def dependency(request: Request) -> None:
        if not get_settings().RATE_LIMIT_ENABLED:
            return
        ok, retry_after = limiter.hit(f"{name}:{client_ip(request)}", limit, window_seconds)
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency


def check_key(name: str, key: str, limit: int, window_seconds: int) -> None:
    """Rate limit on an arbitrary key (e.g. a normalised e-mail address)."""
    if not get_settings().RATE_LIMIT_ENABLED:
        return
    ok, retry_after = limiter.hit(f"{name}:{key}", limit, window_seconds)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
