"""Edge protections for a public deployment: security headers, a request-body cap, and simple
rate limits that guard model spend.

The limiter is in-process (one Render instance), keyed by a hash of the visitor address taken
from ``CLIENT_IP_HEADER`` when the host's proxy sets it. A restart resets the counters; for a
demo that is acceptable and documented.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

MAX_BODY_BYTES = 16 * 1024
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response


class BodyLimitMiddleware(BaseHTTPMiddleware):
    """Refuse oversized JSON before it is parsed. ``Query.question`` is capped at 2,000 chars
    by its schema; 16 KiB leaves room for the envelope and nothing else."""

    async def dispatch(self, request: Request, call_next) -> Response:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
        return await call_next(request)


class RateLimiter:
    """Per-visitor requests per minute, per-visitor requests per day, and a global daily cap."""

    def __init__(
        self,
        *,
        requests_per_minute: int,
        daily_requests_per_visitor: int,
        daily_request_cap: int,
        clock=time.time,
    ) -> None:
        self.rpm = requests_per_minute
        self.per_visitor = daily_requests_per_visitor
        self.global_cap = daily_request_cap
        self.clock = clock
        self._lock = threading.Lock()
        self._minute: dict[str, deque[float]] = defaultdict(deque)
        self._day: str = ""
        self._visitor_day: dict[str, int] = defaultdict(int)
        self._global_day = 0

    def _roll_day(self) -> None:
        today = datetime.fromtimestamp(self.clock(), tz=UTC).date().isoformat()
        if today != self._day:
            self._day = today
            self._visitor_day.clear()
            self._global_day = 0

    def check(self, visitor: str) -> str | None:
        """Return a refusal reason, or None and count the request."""
        now = self.clock()
        with self._lock:
            self._roll_day()
            window = self._minute[visitor]
            while window and window[0] <= now - 60:
                window.popleft()
            if len(window) >= self.rpm:
                return "rate limit: too many requests this minute"
            if self._visitor_day[visitor] >= self.per_visitor:
                return "rate limit: daily limit for this visitor reached"
            if self._global_day >= self.global_cap:
                return "rate limit: the service's daily budget is used up"
            window.append(now)
            self._visitor_day[visitor] += 1
            self._global_day += 1
            return None


def visitor_id(request: Request, header: str | None) -> str:
    raw = ""
    if header:
        raw = request.headers.get(header, "")
    if not raw and request.client:
        raw = request.client.host
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Applies the limiter to the routes that spend model tokens."""

    def __init__(
        self, app, limiter: RateLimiter, header: str | None, paths=("/ask", "/demo/run")
    ) -> None:
        super().__init__(app)
        self.limiter = limiter
        self.header = header
        self.paths = set(paths)

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "POST" and request.url.path in self.paths:
            refusal = self.limiter.check(visitor_id(request, self.header))
            if refusal:
                return JSONResponse(
                    {"detail": refusal}, status_code=429, headers={"Retry-After": "60"}
                )
        return await call_next(request)
