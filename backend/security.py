"""HTTP hardening for the API and dashboard: rate limits, body size cap, security headers.

Kept in one place so the threat model is easy to review:

- Cost abuse. The demo is public; endpoints that call Groq or run the benchmark are rate limited
  per client so nobody can drain the model quota or pin the CPU.
- Oversized bodies. Requests above MAX_BODY are refused before they are parsed.
- Browser attacks on the dashboard. A strict Content-Security-Policy (no third-party scripts,
  no inline scripts), no framing, no MIME sniffing, no referrer leakage.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

MAX_BODY = 256 * 1024  # largest legitimate request (a 50k-character guard check) is well under this

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self' data:; connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)


class RateLimiter:
    """Sliding-window limiter keyed by client and bucket. In-process, which matches the single-instance deploy."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, bucket: str, limit: int, window_s: float) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 20_000:  # bound memory under a flood of distinct clients
                self._hits.clear()
            q = self._hits.setdefault((key, bucket), deque())
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                retry = max(1, int(window_s - (now - q[0])))
                raise HTTPException(429, f"rate limit: {limit} per {int(window_s)}s for {bucket}", headers={"Retry-After": str(retry)})
            q.append(now)


limiter = RateLimiter()


def client_id(request: Request) -> str:
    # Railway terminates TLS and sets X-Forwarded-For; uvicorn runs with --proxy-headers, so client.host is the real IP.
    return request.client.host if request.client else "unknown"


def limit(bucket: str, n: int, window_s: float = 60):
    """FastAPI dependency: `dependencies=[Depends(limit("agent", 10))]`."""

    def dep(request: Request) -> None:
        limiter.check(client_id(request), bucket, n, window_s)

    return dep


class HardeningMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > MAX_BODY:
            return JSONResponse({"detail": "request body too large"}, status_code=413)
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if h.get("content-type", "").startswith("text/html"):
            h.setdefault("Content-Security-Policy", CSP)
        if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response
