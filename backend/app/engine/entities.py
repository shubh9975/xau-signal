"""Plain, slot-based data types used inside the engine.

The engine deliberately avoids Pydantic internally: these dataclasses are ~10x
cheaper to construct, which keeps a full multi-timeframe run well under 50 ms.
Pydantic models live at the API boundary (app/models/schemas.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TF(str, Enum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"
    W1 = "W1"

    @property
    def seconds(self) -> int:
        return TF_SECONDS[self]


TF_SECONDS: dict[TF, int] = {
    TF.M1: 60, TF.M5: 300, TF.M15: 900, TF.M30: 1800,
    TF.H1: 3600, TF.H4: 14400, TF.D1: 86400, TF.W1: 604800,
}
# Highest → lowest. Used for multi-timeframe "shell" nesting (rule Z6).
SHELL_ORDER: list[TF] = [TF.W1, TF.D1, TF.H4, TF.H1, TF.M30, TF.M15, TF.M5]


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class Control(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    NEUTRAL = "NEUTRAL"


class Trend(str, Enum):
    UP = "UP"
    DOWN = "DOWN"
    RANGE = "RANGE"


class ZoneState(str, Enum):
    FORMING = "FORMING"            # 2 touches: shown dashed, not tradable alone (Z14)
    VALID = "VALID"                # >= 3 touches (Z1)
    BROKEN = "BROKEN"              # broken with conviction, awaiting retest (Z9/Z10)
    RETESTED = "RETESTED"          # broken then retested from the new side (Z10)
    RETIRED = "RETIRED"


class ZoneRole(str, Enum):
    SUPPORT = "SUPPORT"
    RESISTANCE = "RESISTANCE"
    IN_ZONE = "IN_ZONE"


class SetupState(str, Enum):
    NO_SETUP = "NO_SETUP"
    APPROACHING_ZONE = "APPROACHING_ZONE"
    AT_ZONE_AWAITING_CONFIRMATION = "AT_ZONE_AWAITING_CONFIRMATION"
    REJECTION_SEEN = "REJECTION_SEEN"      # E2': rejection printed, waiting for the clean close
    ACTIVE = "ACTIVE"
    TP1_HIT = "TP1_HIT"
    TP2_HIT = "TP2_HIT"
    STOPPED = "STOPPED"
    INVALIDATED = "INVALIDATED"            # a later candle closed back inside the zone before TP1


@dataclass(slots=True)
class Candle:
    ts: int          # bar open time, unix seconds UTC
    o: float
    h: float
    l: float
    c: float

    @property
    def is_green(self) -> bool:
        return self.c > self.o

    @property
    def is_red(self) -> bool:
        return self.c < self.o

    @property
    def body_top(self) -> float:
        return self.o if self.o > self.c else self.c

    @property
    def body_bottom(self) -> float:
        return self.o if self.o < self.c else self.c

    @property
    def body(self) -> float:
        return abs(self.c - self.o)


@dataclass(slots=True)
class CandleRead:
    buy_pct: float
    sell_pct: float
    upper_pct: float
    body_pct: float
    lower_pct: float
    control: Control
    full_control: bool  # C5: ~100% one side


@dataclass(slots=True)
class Pivot:
    idx: int
    ts: int
    kind: str        # "H" or "L"
    price: float     # wick extreme
    body_edge: float  # body edge facing the level (body_top for H, body_bottom for L)


@dataclass(slots=True)
class Touch:
    idx: int
    ts: int
    from_side: str   # "above" (tested as support) or "below" (tested as resistance)
    price: float = 0.0   # deepest wick of the visit
    poke: bool = False   # wick went beyond the far edge but closed back (Z8)


@dataclass(slots=True)
class Zone:
    id: str
    tf: TF
    top: float
    bottom: float
    state: ZoneState
    touches: list[Touch]
    pokes: int
    breaks: int
    first_touch_ts: int
    last_touch_idx: int
    flipped: bool = False
    live_touch: Touch | None = None      # price is testing the zone right now (not yet counted)
    strength: float = 0.0
    base_strength: float = 0.0
    nest_depth: int = 1
    parent_id: str | None = None
    role: ZoneRole = ZoneRole.IN_ZONE

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2.0

    @property
    def width(self) -> float:
        return self.top - self.bottom

    @property
    def tradable(self) -> bool:
        return self.state in (ZoneState.VALID, ZoneState.RETESTED)

    def contains(self, price: float, pad: float = 0.0) -> bool:
        return self.bottom - pad <= price <= self.top + pad


@dataclass(slots=True)
class Pattern:
    type: str            # DOUBLE_TOP | DOUBLE_BOTTOM | HEAD_SHOULDERS | INV_HEAD_SHOULDERS
    tf: TF
    direction: Side      # trade direction implied
    status: str          # FORMING | CONFIRMED | FALSE | POTENTIAL (POTENTIAL = forming, last leg in progress)
    key_prices: dict[str, float]
    pivot_ts: list[int]
    neckline: float
    at_zone: str | None = None
    # neckline-pullback entry (E13): FORMING | WAIT_PULLBACK | AT_NECKLINE | ENTRY_CONFIRMED
    entry_state: str = "FORMING"
    m5_ok: bool = False                  # closed 5m candle confirmed beyond the neckline after the pullback
    m15_ok: bool = False                 # closed 15m candle confirmed beyond the neckline after the pullback
    note: str = ""
    break_ts: int | None = None          # open time of the candle that CLOSED beyond the neckline (None = forming)
    at_neckline: bool = False            # CONFIRMED and price is back at the neckline (old RETEST)
    needs_close: str = ""                # FORMING/POTENTIAL only: exact closed-candle close still needed to confirm


@dataclass(slots=True)
class Trigger:
    kind: str            # REJECTION_CLOSE (E7) | ENGULFING (E1, clean close only)
    tf: TF
    side: Side
    candle: Candle       # the execution / confirming candle (closed cleanly beyond the zone)
    idx: int
    read: CandleRead
    quality: float       # 0..1
    rejection: Candle | None = None      # the candle whose wick rejected the zone (SL anchor)
    rejection_idx: int = -1
    wick_pct: float = 0.0                # rejecting wick as % of that candle's range
    strong_wick: bool = False            # >= 70%
    cross_tf: list[dict] = field(default_factory=list)   # E8 lenient checks
    touch_n: int = 0                     # which touch of the zone this reaction is
    engulf_top: float | None = None      # ENGULFING: body of the engulfing candle …
    engulf_bottom: float | None = None

    @property
    def engulf_mid(self) -> float | None:
        """50% of the engulfing body: pullback/limit entry level and reaction reference."""
        if self.engulf_top is None or self.engulf_bottom is None:
            return None
        return round((self.engulf_top + self.engulf_bottom) / 2, 2)


@dataclass(slots=True)
class SDBase:
    """Rally-Base-Rally (demand, BUY) or Drop-Base-Drop (supply, SELL): the base candles' bodies."""
    kind: str            # RBR | DBD
    side: Side
    top: float
    bottom: float
    start_ts: int
    leg_out_ts: int


@dataclass(slots=True)
class TradePlan:
    side: Side
    entry: float
    limit_alt: float
    sl: float
    tp1: float
    tp2: float
    rr_tp1: float
    rr_tp2: float
    tp_projected: bool
    sl_note: str
    size_oz: float | None = None         # position size for the configured equity / risk %
    rr_warning: str | None = None        # e.g. "RR 1.2:1 (<2:1 target)" when TP1 is under the min R:R (warn gate)
    sl_structural_usd: float | None = None   # $ the wick-based stop WOULD need (before floor / cap)
    sl_clamped: bool = False             # True when the stop was moved to the $10 floor or the $17 cap
    rr_structural: float | None = None   # TP1 distance / STRUCTURAL stop (== rr_tp1 unless the stop was clamped to the cap)


@dataclass(slots=True)
class StructureRead:
    trend: Trend
    pivots: list[Pivot]
    last_high: Pivot | None
    last_low: Pivot | None
    atr: float


@dataclass(slots=True)
class ModeResult:
    mode: str
    generated_at: int
    price: float
    bias_direction: str
    bias_confidence: int
    structure: StructureRead
    zones: list[Zone]
    refined_zone: Zone | None
    patterns: list[Pattern]
    trigger: Trigger | None
    plan: TradePlan | None
    state: SetupState
    confidence_raw: float
    confidence: int
    rules_fired: list[str]
    why: str
    candle_read: CandleRead | None
    reject_reason: str | None = None
    timings_ms: dict[str, float] = field(default_factory=dict)
