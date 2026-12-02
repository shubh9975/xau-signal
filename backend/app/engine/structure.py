"""Rules S1–S5: swing pivots and market structure (HH/HL vs LH/LL)."""
from __future__ import annotations

from .params import DEFAULT_PARAMS, EngineParams
from .entities import Candle, Pivot, StructureRead, Trend


def atr_series(candles: list[Candle], period: int = 14) -> list[float]:
    """Wilder ATR. Returns one value per candle (early values use a running mean)."""
    n = len(candles)
    out = [0.0] * n
    if n == 0:
        return out
    prev_close = candles[0].c
    acc = 0.0
    atr = 0.0
    for i, c in enumerate(candles):
        tr = max(c.h - c.l, abs(c.h - prev_close), abs(c.l - prev_close)) if i else c.h - c.l
        if i < period:
            acc += tr
            atr = acc / (i + 1)
        else:
            atr = (atr * (period - 1) + tr) / period
        out[i] = atr
        prev_close = c.c
    return out


def reference_atr(atrs: list[float], window: int = 100) -> float:
    """Stable ATR for zone geometry: median of the recent window (resists spikes)."""
    tail = [a for a in atrs[-window:] if a > 0]
    if not tail:
        return 0.0
    tail.sort()
    return tail[len(tail) // 2]


def zigzag(candles: list[Candle], atrs: list[float], k: float) -> list[Pivot]:
    """ATR zigzag on wicks. A swing is confirmed once price reverses >= k*ATR from it.

    v5.23.2: absolute $5 swing floor — thr = max(k*ATR, $5.0). In quiet chop a compressed ATR
    made $5 wiggles into swings (invented zones); the floor keeps those out. In volatile
    periods ATR is far above $5, so genuine $10-15 touches are unaffected.
    The final, still-running extreme is NOT returned (C8: never act on what is unfinished).
    """
    n = len(candles)
    if n < 3:
        return []
    pivots: list[Pivot] = []
    direction = 0          # 0 = undecided, +1 = seeking a swing high, -1 = seeking a swing low
    hi_i = lo_i = 0
    hi, lo = candles[0].h, candles[0].l

    def push_high() -> None:
        ch = candles[hi_i]
        pivots.append(Pivot(hi_i, ch.ts, "H", ch.h, ch.body_top))

    def push_low() -> None:
        cl = candles[lo_i]
        pivots.append(Pivot(lo_i, cl.ts, "L", cl.l, cl.body_bottom))

    for i in range(1, n):
        c = candles[i]
        thr = max(k * (atrs[i] or atrs[-1] or (c.h - c.l) or 1e-9), 5.0)   # v5.23.2: $5 absolute floor
        if direction == 0:
            if c.h >= hi:
                hi, hi_i = c.h, i
            if c.l <= lo:
                lo, lo_i = c.l, i
            if hi_i < i and hi - c.l >= thr:
                push_high()
                direction, lo, lo_i = -1, c.l, i
            elif lo_i < i and c.h - lo >= thr:
                push_low()
                direction, hi, hi_i = 1, c.h, i
        elif direction == 1:
            if c.h >= hi:
                hi, hi_i = c.h, i
            elif hi - c.l >= thr:
                push_high()
                direction, lo, lo_i = -1, c.l, i
        else:
            if c.l <= lo:
                lo, lo_i = c.l, i
            elif c.h - lo >= thr:
                push_low()
                direction, hi, hi_i = 1, c.h, i
    return pivots


def classify_trend(pivots: list[Pivot]) -> Trend:
    """S1/S2/S3: compare the last two swing highs and the last two swing lows."""
    highs = [p for p in pivots if p.kind == "H"][-2:]
    lows = [p for p in pivots if p.kind == "L"][-2:]
    if len(highs) < 2 or len(lows) < 2:
        return Trend.RANGE
    hh = highs[1].price > highs[0].price
    hl = lows[1].price > lows[0].price
    lh = highs[1].price < highs[0].price
    ll = lows[1].price < lows[0].price
    if hh and hl:
        return Trend.UP
    if lh and ll:
        return Trend.DOWN
    return Trend.RANGE


def read_structure(candles: list[Candle], p: EngineParams = DEFAULT_PARAMS,
                   atrs: list[float] | None = None) -> StructureRead:
    atrs = atrs if atrs is not None else atr_series(candles, p.atr_period)
    pivots = zigzag(candles, atrs, p.swing_k_atr)
    highs = [x for x in pivots if x.kind == "H"]
    lows = [x for x in pivots if x.kind == "L"]
    return StructureRead(
        trend=classify_trend(pivots),
        pivots=pivots,
        last_high=highs[-1] if highs else None,
        last_low=lows[-1] if lows else None,
        atr=reference_atr(atrs),
    )
