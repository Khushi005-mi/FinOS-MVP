import os
import time
from collections import defaultdict, deque
import structlog
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

SENSITIVE_KEYS = {"password", "token", "cookie", "authorization", "mfa_secret", "raw_csv", "narration", "secret", "api_key"}

def scrub_sensitive(_, __, event_dict):
    for k in list(event_dict.keys()):
        if any(s in k.lower() for s in SENSITIVE_KEYS):
            event_dict[k] = "[REDACTED]"
    return event_dict

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        scrub_sensitive,
        structlog.processors.JSONRenderer(),
    ]
)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
        return response

_BUCKETS: dict[str, deque[float]] = defaultdict(deque)

def reset_rate_limits() -> None:
    _BUCKETS.clear()

class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        method = request.method.upper()
        is_prod = os.environ.get("ENV", "development") == "production"

        limit, window = None, 60.0
        if method == "POST" and path.startswith("/api/v1/auth/login"):
            limit = 10
        elif method == "POST" and path.startswith("/api/v1/auth/signup"):
            limit = 5 if is_prod else 15
        elif method == "POST" and path.startswith("/api/v1/vault/"):
            limit = 30
        elif method == "POST" and path.startswith("/api/v1/ask"):
            limit = 20

        if limit is not None:
            client_ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "unknown")).split(",")[0].strip()
            key = f"{client_ip}:{path}"
            now = time.monotonic()
            q = _BUCKETS[key]
            while q and (now - q[0]) > window:
                q.popleft()
            if len(q) >= limit:
                return JSONResponse(status_code=429, content={"detail": "RATE_LIMIT_EXCEEDED"})
            q.append(now)

        return await call_next(request)
