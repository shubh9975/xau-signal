"""FastAPI entrypoint.

ROLE=all     one process: feed + engine + API (simplest deploy)
ROLE=worker  feed + engine only, publishes to Redis (run exactly one)
ROLE=api     API + WebSocket only, reads Redis (scale horizontally)
"""
from __future__ import annotations

from pathlib import Path

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.routes import health, router
from app.api.ws import Hub
from app.api.ws import router as ws_router
from app.config import LIVE_ENV_LINES, Settings, get_settings, live_config_error
from app.core.cache import Store
from app.core.observability import (RateLimitMiddleware, RequestContextMiddleware, TokenBucket,
                                    install_error_handlers, setup_logging)
from app.workers.engine_runner import K_FEED, EngineRunner

log = logging.getLogger("app")


def _check_production(s: Settings) -> None:
    if s.environment != "production":
        return
    problems = []
    if s.allow_mock_fallback:
        problems.append("ALLOW_MOCK_FALLBACK must be false")
    if "mock" in s.feeds:
        problems.append("FEEDS must not include mock")
    if s.role != "api" and not (s.twelvedata_api_key or (s.oanda_api_token and s.oanda_account_id)):
        problems.append("a live feed is required: OANDA_API_TOKEN + OANDA_ACCOUNT_ID and/or TWELVEDATA_API_KEY")
    if s.role in ("api", "worker") and not s.redis_url:
        problems.append("REDIS_URL is required when API and worker run separately")
    if s.role != "worker" and any(o == "*" or o.startswith("http://") for o in s.cors_origins):
        problems.append("CORS_ORIGINS must list your https:// app origin(s), never * or http://")
    if s.dev_tools:
        problems.append("DEV_TOOLS must be false")
    if s.auth_mode == "jwt" and not (s.jwt_jwks_url or s.jwt_hs_secret):
        problems.append("AUTH_MODE=jwt needs JWT_JWKS_URL or JWT_HS_SECRET")
    if s.jwt_hs_secret and len(s.jwt_hs_secret) < 32:
        problems.append("JWT_HS_SECRET must be at least 32 characters")
    if any(f.startswith("twelvedata") for f in s.feeds):
        if s.twelvedata_plan == "basic":
            problems.append("TWELVEDATA_PLAN=basic is for development only (800 credits/day cap and a "
                            "non-display licence); use grow or pro in production")
        if "twelvedata_ws" in s.feeds and s.twelvedata_plan != "pro":
            problems.append("twelvedata_ws needs TWELVEDATA_PLAN=pro (lower plans only get trial WebSocket symbols)")
        peak = 60 / s.td_poll_s + (6 if s.td_close_reconcile else 0)
        if peak > s.td_credits_per_min - 1:
            problems.append(f"POLL_INTERVAL_S={s.td_poll_s:g} needs ~{peak:.0f} credits/min; plan "
                            f"{s.twelvedata_plan} allows {s.td_credits_per_min}")
    if s.mock_fail_every_s:
        problems.append("MOCK_FAIL_EVERY_S must be 0")
    if s.role != "worker" and not s.client_ip_header and not os.environ.get("FORWARDED_ALLOW_IPS"):
        problems.append("set CLIENT_IP_HEADER (Render: true-client-ip) or FORWARDED_ALLOW_IPS (your proxy's IPs); "
                        "otherwise every client shares the proxy's IP and per-IP limits block the whole site")
    if s.role != "worker" and s.auth_mode == "none":
        log.warning("AUTH_MODE=none: the signal stream is public (no login/subscription check)")
    if problems:
        raise RuntimeError("Unsafe production config: " + "; ".join(problems))


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or get_settings()
    setup_logging(s.log_level)
    _check_production(s)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = s
        app.state.store = Store(s.redis_url)
        app.state.hub = Hub(app.state.store, s.ws_max_per_ip, s)
        app.state.runner = None
        app.state.config_error = err = live_config_error(s) if s.role in ("all", "worker") else None
        if err:
            # loud in the terminal, and on screen via /api/v1/status; NO engine, NO candles, NO demo data
            bar = "!" * 78
            print(f"\n{bar}\n  XAU SIGNAL NOT STARTED: no live XAUUSD feed configured.\n  {err.split('. ')[0]}.\n\n"
                  "  Put these lines in backend/.env, then run ./start.sh again:\n" +
                  "".join(f"      {x}\n" for x in LIVE_ENV_LINES) + f"{bar}\n", file=sys.stderr, flush=True)
            log.error("live feed not configured: %s", err.split(". ")[0])
            await app.state.store.set_json(K_FEED, {
                "status": "NOT_CONFIGURED", "source": None, "last_tick_ts": None, "age_s": None, "is_mock": False,
                "reconnects": 0, "rejected_ticks": 0, "message": err, "signals_blocked": err})
        elif s.role in ("all", "worker"):
            app.state.runner = EngineRunner(s, app.state.store)
            app.state.runner_task = asyncio.create_task(app.state.runner.start())
        if s.role in ("all", "api"):
            app.state.hub.start()
        log.info("started role=%s store=%s feeds=%s", s.role, app.state.store.backend, s.feeds)
        yield
        await app.state.hub.stop()
        if app.state.runner:
            await app.state.runner.stop()

    app = FastAPI(title="XAUUSD Signal Terminal API", version="1.0.0", lifespan=lifespan,
                  docs_url="/docs" if s.environment != "production" else None, redoc_url=None,
                  openapi_url="/openapi.json" if s.environment != "production" else None)
    install_error_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=2048)
    app.add_middleware(RateLimitMiddleware, bucket=TokenBucket(s.rate_limit_per_min), ip_header=s.client_ip_header)
    app.add_middleware(RequestContextMiddleware, hsts=s.environment == "production")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins,
                       allow_methods=["GET", "POST"] if s.environment == "development" else ["GET"],
                       allow_headers=["*"], max_age=600)
    app.include_router(health)
    app.include_router(router)
    app.include_router(ws_router)
    from app.api.perf import dev_router as perf_dev, router as perf_router
    app.include_router(perf_router)
    if s.environment == "development":      # running a backtest from the UI: local development only
        app.include_router(perf_dev)
    if s.dev_tools and s.environment == "development":
        from app.api.dev import router as dev_router
        app.include_router(dev_router)
        log.warning("DEV_TOOLS enabled: /api/v1/dev/* is mounted (development only)")
    # One-command local run: serve the built dashboard (frontend/dist) from this same server on "/".
    # API/WS routes above take precedence; nothing is mounted if the dashboard was never built.
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if s.environment == "development" and (dist / "index.html").exists():   # production: frontend on its CDN
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
    return app


app = create_app()
