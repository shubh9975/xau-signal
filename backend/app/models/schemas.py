"""API boundary models (Pydantic v2). These generate the OpenAPI schema and,
from it, the frontend TypeScript types in Phase 3."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DataStatus = Literal["STARTING", "LIVE", "DEGRADED", "STALE", "MARKET_CLOSED", "NOT_CONFIGURED"]
ModeName = Literal["scalp", "intraday", "swing"]
TFName = Literal["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Price(_M):
    mid: float
    bid: float | None = None
    ask: float | None = None
    ts: float | None = None
    source: str | None = None


class Bias(_M):
    direction: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    confidence: int = Field(ge=0, le=100)
    calibrated: bool
    structure: Literal["UP", "DOWN", "RANGE"]
    structure_tf: TFName


class Entry(_M):
    type: Literal["TRIGGER_CLOSE"]
    price: float
    limit_alt: float = Field(description="Pending/limit level: engulfing-body 50% for engulfing entries (E1), "
                                         "else the zone 50% midpoint (Z13)")


class CrossTFCheck(_M):
    tf: TFName
    ok: bool
    checked: bool = Field(description="false = higher-TF candle still forming (lenient rule passes)")
    note: str


class Confirmation(_M):
    """E7 two-candle confirmation (or E1' engulfing with a clean close, or E13 neckline pullback)."""
    kind: Literal["REJECTION_CLOSE", "ENGULFING", "NECKLINE_RETEST", "FULL_CANDLE"]
    rejection_ts: int | None
    rejection_wick_pct: float = Field(description="rejecting wick as % of that candle's range")
    strong_wick: bool = Field(description=">= 70% wick")
    confirm_ts: int
    confirm_close: float
    confirm_tf: TFName
    cross_tf: list[CrossTFCheck]
    engulf_top: float | None = Field(None, description="ENGULFING: engulfing candle body top")
    engulf_bottom: float | None = Field(None, description="ENGULFING: engulfing candle body bottom")
    engulf_mid: float | None = Field(None, description="ENGULFING: 50% of the engulfing body")


class Setup(_M):
    state: Literal["NO_SETUP", "APPROACHING_ZONE", "AT_ZONE_AWAITING_CONFIRMATION", "REJECTION_SEEN",
                   "ACTIVE", "TP1_HIT", "TP2_HIT", "STOPPED", "INVALIDATED"]
    side: Literal["BUY", "SELL"] | None = None
    entry: Entry | None = None
    sl: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    rr_tp1: float | None = None
    rr_tp2: float | None = None
    tp_projected: bool = False
    sl_note: str | None = None
    size_oz: float | None = None          # position size for ACCOUNT_EQUITY_USD × RISK_PCT (None = off)
    trigger_tf: TFName
    trigger_kind: Literal["REJECTION_CLOSE", "ENGULFING", "NECKLINE_RETEST", "FULL_CANDLE"] | None = None
    trigger_ts: int | None = None
    confirmation: Confirmation | None = None
    zone_id: str | None = None
    rules_fired: list[str]
    why: str
    reject_reason: str | None = None


class TouchOut(_M):
    n: int = Field(description="1 = 1st touch, 2 = 2nd ... (chart labels)")
    ts: int
    price: float = Field(description="deepest wick of the visit")
    from_side: Literal["above", "below"]
    poke: bool = Field(description="wick went beyond the far edge but closed back (Z8)")


class ZoneOut(_M):
    id: str
    tf: TFName
    role: Literal["SUPPORT", "RESISTANCE", "IN_ZONE"]
    state: Literal["FORMING", "VALID", "BROKEN", "RETESTED", "RETIRED"]
    top: float
    bottom: float
    mid: float
    touches: int
    touch_ts: list[int]
    touch_list: list[TouchOut]
    live_touch: TouchOut | None = Field(None, description="price is testing the zone now; n = the touch it will become")
    pokes: int
    breaks: int
    flipped: bool
    born: Literal["SUPPORT", "RESISTANCE"] = "SUPPORT"   # built from swing lows / highs; flipped = now the opposite
    nest_depth: int
    parent_id: str | None
    strength: float
    first_touch_ts: int
    style: Literal["solid", "dashed"] = Field(description="dashed = FORMING (2 touches, Z14)")


class PatternOut(_M):
    type: Literal["DOUBLE_TOP", "DOUBLE_BOTTOM", "HEAD_SHOULDERS", "INV_HEAD_SHOULDERS"]
    tf: TFName
    direction: Literal["BUY", "SELL"]
    status: Literal["POTENTIAL", "FORMING", "CONFIRMED", "FALSE"]   # POTENTIAL/FORMING = display only, never alerts
    neckline: float
    key_prices: dict[str, float]
    pivot_ts: list[int]
    at_zone: str | None
    entry_state: Literal["FORMING", "WAIT_PULLBACK", "AT_NECKLINE", "ENTRY_CONFIRMED"] = "FORMING"
    m5_ok: bool = False
    m15_ok: bool = False
    note: str = ""
    break_ts: int | None = None
    needs_close: str = ""       # FORMING/POTENTIAL only: exact closed-candle close still needed to confirm


class CandleRead(_M):
    tf: TFName
    ts: int
    buy_pct: float
    sell_pct: float
    upper_pct: float
    body_pct: float
    lower_pct: float
    control: Literal["BUY", "SELL", "NEUTRAL"]


class NewsEvent(_M):
    ts: int
    title: str
    impact: Literal["HIGH", "MEDIUM", "LOW"]
    currency: str
    estimate: str | None = None
    previous: str | None = None
    actual: str | None = None


class NewsRisk(_M):
    level: Literal["HIGH", "MEDIUM", "NONE"]
    event: str | None = None
    event_ts: int | None = None
    in_minutes: int | None = None
    entries_blocked: bool = False


class Context(_M):
    sessions: list[Literal["ASIAN", "LONDON", "NEW_YORK"]]
    market_open: bool
    news_risk: NewsRisk
    upcoming: list[NewsEvent]
    news_source: str | None


APP_VERSION = "5.25.9"


class FeedStatusOut(_M):
    status: DataStatus
    source: str | None
    last_tick_ts: float | None
    age_s: float | None
    is_mock: bool
    reconnects: int
    rejected_ticks: int
    message: str
    streaming: bool = False
    signals_blocked: str | None = None     # why NEW entries are blocked right now (stale / delayed feed)
    bar_mode: bool = False                 # free plan: signals run on the provider's official closed 5m bars
    demo_reason: str | None = None         # why this is NOT the real market (missing key, FEEDS=mock, provider down)
    app_version: str = APP_VERSION
    credits: dict | None = None            # Twelve Data calls used today (UTC) vs the daily budget
    poll: dict | None = None               # basic plan: live-candle polling (cadence, last poll duration/kind)
    m1_backfill: dict | None = None        # v5.25.4: on-demand M1 backfill stats (calls, bars, credits, newest-bar age, ATR)


class SignalSnapshot(_M):
    v: Literal[1] = 1
    seq: int
    mode: ModeName
    generated_at: float
    price: Price
    data_status: DataStatus
    is_mock: bool
    bias: Bias
    setup: Setup
    zones: list[ZoneOut]
    tf_zones: list[ZoneOut] = Field(default_factory=list,
                                    description="v5.18 ladder: per timeframe (5m..W) nearest zone above/below/inside; display only")
    level_signals: list[dict] = Field(default_factory=list,
                                      description="v5.19 zone/marked-level + closed-candle confirmations (paper, confirmed only)")
    live_signals: list[dict] = Field(default_factory=list,
                                     description="v5.22 LIVE ladder reads (5m->15m->30m->1h) at the area price is visiting")
    fvgs: list[dict] = Field(default_factory=list, description="v5.25.8 fair value gaps M5..W1 (open / filled); context only, never a trade")
    bos: list[dict] = Field(default_factory=list, description="v5.25.8 breaks of structure M5..W1; context only, never a trade")
    liquidity_pools: list[dict] = Field(default_factory=list,
                                        description="v5.25.7 resting (un-swept) liquidity pools M5..W1: RESTING / SWEPT; context only, never a trade")
    sweeps: list[dict] = Field(default_factory=list,
                               description="v5.25 liquidity sweeps on EVERY timeframe (M5..W1); context only, never a trade")
    channels: list[dict] = Field(default_factory=list,
                                 description="channels (parallel trendlines) on M5/M15/M30/H1/H4/D1/W1: lines, touches, width, breakout status")
    channel_signals: list[dict] = Field(default_factory=list,
                                        description="channel breakout-pullback signals: SHADOW ONLY, never COUNTS, never the 1/day slot")
    patterns_by_tf: dict[str, list[dict]] = Field(
        default_factory=dict, description="v5.25.6 every FORMING / CONFIRMED chart pattern on M5..D1 (display only)")
    potential_patterns: dict[str, list[dict]] = Field(
        default_factory=dict, description="early radar: chart patterns whose last leg is still forming, M5..D1 (display only)")
    radar_patterns: dict[str, list[dict]] = Field(
        default_factory=dict, description="early radar: every forming / potential / testing chart pattern M5..W1 (display only, never gates)")
    tf_radar: dict = Field(default_factory=dict, description="v5.25.8 display only: per-timeframe structure, early-watch moves and signal / block reasons")
    tf_coverage: dict[str, list[str]] = Field(
        default_factory=dict, description="v5.25.8 display only: timeframes each of signals / channels / patterns is evaluated on")
    tf_sr: list[dict] = Field(default_factory=list,
                              description="display-only swing SR fallback per timeframe; never a zone, never traded")
    pending_levels: list[dict] = Field(default_factory=list,
                                       description="2-touch levels waiting for their 3rd touch (not zones, never traded)")
    refined_zone_id: str | None
    patterns: list[PatternOut]
    candle_read: CandleRead | None
    context: Context
    engine_ms: dict[str, float]
    disclaimer: str = ("Algorithmic market analysis for educational purposes only. "
                       "Not financial advice. Trading gold carries a high risk of loss.")


class CandleOut(_M):
    t: int
    o: float
    h: float
    l: float
    c: float
    closed: bool


class CandlesResponse(_M):
    tf: TFName
    candles: list[CandleOut]


class SignalAlert(_M):
    """Broadcast to every client the moment a setup goes ACTIVE (event=NEW) and when it resolves."""
    id: str
    event: Literal["NEW", "UPDATE"]
    status: Literal["ACTIVE", "TP1_HIT", "TP2_HIT", "STOPPED", "INVALIDATED"]
    mode: ModeName
    side: Literal["BUY", "SELL"]
    kind: Literal["REJECTION_CLOSE", "ENGULFING", "NECKLINE_RETEST", "FULL_CANDLE"]
    tf: TFName
    entry: float
    sl: float
    tp1: float
    tp2: float
    rr_tp1: float
    confidence: int
    zone_tf: TFName
    zone_bottom: float
    zone_top: float
    zone_touch_n: int = Field(description="which touch of the zone this reaction is (0 = not a zone entry)")
    label: str = Field("", description="what triggered it, for notifications: 'Neckline pullback retest' or "
                                       "'3rd touch of H1 zone' (never a touch number for a neckline entry)")
    rejection_ts: int | None
    rejection_wick_pct: float
    confirm_ts: int
    why: str
    created_at: float
    latency_ms: float = Field(description="execution-candle close → broadcast")
    test: bool = Field(False, description="true only for dev test alerts (/api/v1/dev/test-signal)")


class Snapshots(_M):
    snapshots: dict[str, SignalSnapshot]
    feed: FeedStatusOut


class ErrorBody(_M):
    code: str
    message: str
    request_id: str | None = None


class ErrorResponse(_M):
    error: ErrorBody
