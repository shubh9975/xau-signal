"""JSON logging, request IDs, typed error responses, and a token-bucket rate limiter."""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import sys
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


_SECRET = re.compile(r"(?i)(apikey|api_key|token|access_token)=([^&\s\"']+)")


def redact(text: str) -> str:
    """Never let an API key reach a log line (Twelve Data puts it in the request URL)."""
    return _SECRET.sub(lambda m: f"{m.group(1)}=***", text)


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": round(r.created, 3), "level": r.levelname, "logger": r.name, "msg": redact(r.getMessage())}
        if r.exc_info:
            d["exc"] = redact(self.formatException(r.exc_info))   # tracebacks can hold request URLs
        return json.dumps(d)


def setup_logging(level: str) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "websockets"):   # their request logs include the API key in the URL
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _err(status: int, code: str, message: str, request: Request) -> JSONResponse:
    rid = request.scope.get("state", {}).get("request_id")
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message, "request_id": rid}})


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        return _err(exc.status_code, f"http_{exc.status_code}", str(exc.detail), request)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        return _err(422, "validation_error", msg, request)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        logging.getLogger("api").exception("unhandled error on %s", request.url.path)
        return _err(500, "internal_error", "Something went wrong. The team has been notified.", request)


class RequestContextMiddleware:
    """Pure ASGI (much cheaper than BaseHTTPMiddleware): request id + server-timing headers."""

    def __init__(self, app, hsts: bool = False):
        self.app, self.hsts = app, hsts

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = None
        for k, v in scope.get("headers", ()):
            if k == b"x-request-id":
                rid = "".join(ch for ch in v.decode("latin-1")[:64] if ch.isalnum() or ch in "-_") or None
                break
        rid = rid or uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["request_id"] = rid
        t0 = time.perf_counter()

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                h = list(message.get("headers", []))
                h.append((b"x-request-id", rid.encode()))
                h.append((b"x-content-type-options", b"nosniff"))
                h.append((b"referrer-policy", b"no-referrer"))
                h.append((b"x-frame-options", b"DENY"))
                if self.hsts:
                    h.append((b"strict-transport-security", b"max-age=63072000; includeSubDomains"))
                if not any(k == b"cache-control" for k, _ in h):
                    h.append((b"cache-control", b"no-store"))
                h.append((b"server-timing", f"app;dur={(time.perf_counter() - t0) * 1000:.1f}".encode()))
                message["headers"] = h
            await send(message)

        await self.app(scope, receive, send_wrapper)


class TokenBucket:
    """Per-key token bucket. In-process; put a shared limiter (Redis) in front at scale."""

    def __init__(self, per_minute: int, burst: int | None = None):
        self.rate = per_minute / 60.0
        self.cap = float(burst or max(10, per_minute // 4))
        self._b: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> tuple[bool, float]:
        now = time.monotonic()
        tokens, last = self._b.get(key, (self.cap, now))
        tokens = min(self.cap, tokens + (now - last) * self.rate)
        if tokens < 1.0:
            self._b[key] = (tokens, now)
            return False, (1.0 - tokens) / self.rate
        self._b[key] = (tokens - 1.0, now)
        if len(self._b) > 50_000:                   # bound memory under attack
            self._b.clear()
        return True, 0.0


def scope_client_ip(scope, header: str = "") -> str:
    """Client address used for rate limits and connection caps.

    header=""  → the socket peer as resolved by uvicorn (FORWARDED_ALLOW_IPS, default 127.0.0.1 only).
    header=X   → a header the platform's edge sets and overwrites (Render/Cloudflare: true-client-ip).
    Never X-Forwarded-For: Render appends to it without clearing it, so its first entry is client-controlled."""
    if header:
        name = header.lower().encode()
        for k, v in scope.get("headers") or ():
            if k == name:
                cand = v.decode("latin-1").split(",")[0].strip()
                try:
                    return str(ipaddress.ip_address(cand))
                except ValueError:
                    break                                   # malformed → fall back to the peer address
    client = scope.get("client")
    return client[0] if client else "unknown"


def client_ip(conn, header: str = "") -> str:
    return scope_client_ip(conn.scope, header)


class RateLimitMiddleware:
    """Pure ASGI per-IP token bucket for the API (WebSockets are capped per IP in the hub).

    Only paths under `limited` are counted. The dashboard's own HTML/JS/CSS (served from "/" in the
    one-command local run) is static and never throttled: a few API calls from open tabs used to drain
    the shared localhost bucket and 429 the page's own assets."""

    def __init__(self, app, bucket: TokenBucket, exempt: tuple[str, ...] = ("/healthz", "/readyz"),
                 ip_header: str = "", limited: tuple[str, ...] = ("/api/",)):
        self.app, self.bucket, self.exempt, self.ip_header = app, bucket, exempt, ip_header
        self.limited = limited

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or path.startswith(self.exempt) or not path.startswith(self.limited):
            return await self.app(scope, receive, send)
        ip = scope_client_ip(scope, self.ip_header)
        ok, retry = self.bucket.allow(ip)
        if ok:
            return await self.app(scope, receive, send)
        rid = scope.get("state", {}).get("request_id")
        body = json.dumps({"error": {"code": "rate_limited", "message": "Too many requests, slow down.",
                                     "request_id": rid}}).encode()
        await send({"type": "http.response.start", "status": 429,
                    "headers": [(b"content-type", b"application/json"),
                                (b"retry-after", str(max(1, int(retry))).encode())]})
        await send({"type": "http.response.body", "body": body})
