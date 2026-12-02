"""Runtime configuration from environment variables (or a local .env file)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---- app -------------------------------------------------------------
    environment: Literal["development", "production"] = "development"
    role: Literal["all", "api", "worker"] = "all"   # all = one process; api/worker = scaled split
    log_level: str = "INFO"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    symbol: str = "XAU/USD"

    # ---- market data -----------------------------------------------------
    # Ordered by priority. Primary: twelvedata_poll (Grow) or twelvedata_ws → twelvedata_poll (Pro); mock is dev only
    feeds: list[Literal["oanda_stream", "twelvedata_ws", "twelvedata_bars", "twelvedata_poll", "mock"]] = Field(
        default_factory=lambda: ["twelvedata_bars"])   # live by default; mock only with ALLOW_MOCK_FALLBACK=true
    # history follows the order of FEEDS (Twelve Data first when it is listed first)
    oanda_api_token: str = ""
    oanda_account_id: str = ""
    oanda_env: Literal["practice", "live"] = "practice"
    oanda_instrument: str = "XAU_USD"
    twelvedata_api_key: str = ""
    twelvedata_ws_url: str = "wss://ws.twelvedata.com/v1/quotes/price"
    twelvedata_rest_url: str = "https://api.twelvedata.com"
    # Plan sets the REST budget: basic = 8 credits/min + 800/day (dev only, non-display licence),
    # grow = 55/min, pro = 610+/min + real WebSocket. POLL_INTERVAL_S unset → chosen from the plan.
    twelvedata_plan: Literal["basic", "grow", "pro"] = "grow"
    poll_interval_s: float | None = Field(None, ge=1.0)
    close_reconcile: bool | None = None             # fetch true OHLC when a bar closes (unset → on unless basic)
    allow_mock_fallback: bool = False               # True ONLY for an explicit demo run (make demo) or the tests
    mock_ignore_market_hours: bool = True           # lets the mock run on weekends in dev
    history_bars: int = Field(500, ge=100, le=5000)
    zone_history_deep: bool = True                  # Twelve Data: load the SAME bar depth make zone-truth validates on (1 credit each)
    reconcile_every_s: float = 3600.0               # re-sync closed bars with provider truth

    @property
    def td_credits_per_min(self) -> int:
        return {"basic": 8, "grow": 55, "pro": 610}[self.twelvedata_plan]

    td_daily_credit_budget: int | None = None        # None = plan default (basic 750 of the 800/day cap; others off)

    @property
    def td_reconcile_s(self) -> float:
        """Full resync cadence: every 4 h on the free plan (7 credits each), else reconcile_every_s."""
        return max(self.reconcile_every_s, 14400.0) if self.twelvedata_plan == "basic" else self.reconcile_every_s

    @property
    def td_daily_budget(self) -> int:
        if self.td_daily_credit_budget is not None:
            return self.td_daily_credit_budget
        return 750 if self.twelvedata_plan == "basic" else 0

    @property
    def td_poll_s(self) -> float:
        return self.poll_interval_s or {"basic": 180.0, "grow": 6.0, "pro": 3.0}[self.twelvedata_plan]

    @property
    def td_close_reconcile(self) -> bool:
        return self.close_reconcile if self.close_reconcile is not None else self.twelvedata_plan != "basic"

    # ---- reliability -----------------------------------------------------
    stall_reconnect_s: float = 20.0                 # no tick for this long (market open) → reconnect
    degraded_after_s: float = 10.0
    stale_after_s: float = 30.0
    backoff_base_s: float = 0.5
    backoff_max_s: float = 30.0
    circuit_failures: int = 3
    circuit_cooldown_s: float = 30.0
    restore_primary_after_s: float = 120.0          # on a fallback, retry the primary this often
    engine_refresh_s: float = 5.0                   # rerun mode logic for live-price-dependent fields

    # ---- strategy toggles ---------------------------------------------------
    invalidate_on_close_inside: bool = False        # early exit on a close back inside the zone (default off)
    account_equity_usd: float = 0.0                 # > 0 shows a position size (oz) on each signal
    risk_pct: float = 1.0                           # % of equity risked per trade
    max_spread_usd: float = 0.50                    # suppress new entries above this live spread (0 = off)
    marked_levels_path: str = "marked_levels.json"   # YOUR hand-marked levels (drawn, never auto-changed)
    paper_log_path: str = "data/paper_trades.csv"   # resolved-trade journal for forward testing ("" = off)
    paper_level_log_path: str = "data/paper_level_trades.csv"    # closed COUNTS + shadow level/pin trades ("" = off)
    paper_level_state_path: str = "data/paper_level_active.json"  # active level/pin paper trades (survive restarts)
    mode_state_path: str = "data/mode_state.json"   # mode-engine trade book: keeps the daily cap across restarts ("" = off)
    max_trades_per_day: int = 0                     # COUNTS trades per UTC day. 0 = no cap (default since v5.25.9, user decision); N>0 + DAILY_CAP_MODE=override restores a cap.
    daily_cap_mode: str = "override"                # override (default) = honour MAX_TRADES_PER_DAY (0 = no cap); strict = always 1/day
    level_rr_gate: str = "warn"                     # warn: sub-2:1 signals shown as `extra` + RR badge; strict: hidden
    level_sl_over_cap: str = "clamp"                # clamp: stop over $17 set to $17 (metadata kept); skip: no trade
    max_signal_tick_age_s: float = 30.0             # block NEW entries if the last price tick is older (0 = off)
    max_trigger_delay_s: float = 120.0              # block NEW entries whose trigger candle closed longer ago
    live_forming_candles: bool = True               # basic plan: poll the FORMING 5m bar too (1 credit/poll, still REST)
    # v5.25.4 M1 sweep signals: M1 bars are fetched ON DEMAND (1 credit) only while price is at a zone, never polled.
    m1_backfill: bool = True
    m1_backfill_bars: int = Field(120, ge=30, le=500)
    m1_backfill_stale_s: float = Field(300.0, ge=60.0)
    m1_backfill_reserve: int = Field(20, ge=0)               # credits that must remain beyond the day's M5 closes
    live_mid_polls: int = Field(1, ge=0, le=1)      # extra polls inside each 5m bar: 1 → every 150 s = 552 credits/day (cap 800)
    max_forming_age_s: float = 330.0                # block NEW entries if the last live poll is older than this
    max_bar_delay_s: float = 60.0                   # closed-bar mode: the newest official 5m bar may arrive this late

    # ---- dev tools (refused in production) --------------------------------
    dev_tools: bool = False                         # enables POST /api/v1/dev/test-signal
    mock_fail_every_s: float = 0.0                  # >0: mock feed drops every N s (reconnect/failover drill)

    # ---- news ------------------------------------------------------------
    news_provider: Literal["fmp", "tradingeconomics", "none"] = "none"
    fmp_api_key: str = ""
    tradingeconomics_api_key: str = ""
    news_refresh_s: float = 900.0
    news_warn_before_min: int = 60
    news_block_window_min: int = 30                  # no new entries 30 min before → 30 min after HIGH-impact USD news

    # ---- auth & subscriptions (see app/core/auth.py) ----------------------
    auth_mode: Literal["none", "jwt"] = "none"
    jwt_jwks_url: str = ""
    jwt_hs_secret: str = ""
    jwt_issuer: str = ""
    jwt_audience: str = ""
    jwt_authorized_parties: list[str] = Field(default_factory=list)
    plan_claim: str = ""                            # e.g. "app_metadata.plan"
    required_plans: list[str] = Field(default_factory=list)

    # ---- WebSocket protection -------------------------------------------
    ws_allowed_origins: list[str] = Field(default_factory=list)   # empty = same as CORS_ORIGINS
    ws_max_total: int = Field(5000, gt=0)           # per API instance
    ws_msg_burst: int = 20                          # client→server messages per window
    ws_msg_window_s: float = 10.0
    ws_auth_timeout_s: float = 5.0
    ws_token_grace_s: float = 60.0                  # time allowed past `exp` to send a fresh token

    # ---- infra -----------------------------------------------------------
    redis_url: str = ""                             # empty → in-memory cache + bus
    rate_limit_per_min: int = Field(120, gt=0)      # per client IP, per API instance
    ws_max_per_ip: int = Field(5, gt=0)
    ws_max_per_loopback: int = Field(50, gt=0)      # DEVELOPMENT only: every local tab / window is 127.0.0.1, so 5 is far too low
    # Header holding the real client IP, set (and overwritten) by the platform edge. Render sits behind
    # Cloudflare → "true-client-ip". Empty = socket peer via uvicorn FORWARDED_ALLOW_IPS (default 127.0.0.1).
    client_ip_header: str = ""
    calibration_path: str = ""          # "" = bundled app/calibration/calibration.json if present; "off" = disabled


@lru_cache
def get_settings() -> Settings:
    return Settings()


LIVE_ENV_LINES = ('FEEDS=["twelvedata_bars"]', "TWELVEDATA_API_KEY=<your key>", "TWELVEDATA_PLAN=basic",
                  "ALLOW_MOCK_FALLBACK=false")


def live_config_error(s: "Settings") -> str | None:
    """Why the app must NOT start (live-only mode), or None. With ALLOW_MOCK_FALLBACK=false the app never
    draws demo candles: no live feed configured → refuse to start, and say exactly what to put in .env.
    The key itself is never printed."""
    if s.allow_mock_fallback:
        return None                                  # an explicit demo run (make demo) or the test suite
    problems = []
    live = [f for f in s.feeds if f != "mock"]
    if "mock" in s.feeds:
        problems.append('FEEDS contains "mock" (demo data)')
    if not live:
        problems.append("no live feed is listed in FEEDS")
    if any(f.startswith("twelvedata") for f in live) and not s.twelvedata_api_key.strip():
        problems.append("TWELVEDATA_API_KEY is empty")
    if "oanda_stream" in live and not s.oanda_api_token:
        problems.append("OANDA_API_TOKEN is empty")
    if not problems:
        return None
    return ("NOT STARTED: no live XAUUSD feed (" + "; ".join(problems) + "). This app never shows demo data "
            "with ALLOW_MOCK_FALLBACK=false. Put these lines in backend/.env and restart: " + "  ".join(LIVE_ENV_LINES))
