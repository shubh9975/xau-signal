"""E13 neckline pullback entry (D3 §10 + 19 Nov rules).

After a double top / bottom or (inverse) head & shoulders breaks its neckline, the entry is NOT the break.
Price must pull back to the broken neckline, then a CLOSED candle on BOTH 5m and 15m must close beyond it:
  SELL: close strictly below the neckline AND below the 3-touch zone it sits in (minus the pip buffer), with one of
        the two trigger shapes: 70/30 seller wick (any colour) or a full bearish momentum candle (closes near its low).
  BUY : mirror.
The stop/target rules are the normal R1–R6 ones ($10 floor, $15–17 warning, $17 cap, R:R >= 2).
"""
from __future__ import annotations

from .entities import Candle, Side
from .confirmation import trigger_shape
from .params import DEFAULT_PARAMS, EngineParams


def neck_candle(c: Candle, level: float, side: Side, p: EngineParams = DEFAULT_PARAMS) -> tuple[str, float] | None:
    """('WICK_70_30' | 'MOMENTUM', wick%) if `c` CLOSES strictly beyond `level` (+ pip buffer) with one of the two
    valid trigger shapes (confirmation.trigger_shape), else None."""
    if side is Side.SELL and c.c > level - p.clean_close_buffer_usd:
        return None
    if side is Side.BUY and c.c < level + p.clean_close_buffer_usd:
        return None
    return trigger_shape(c, side, p)


def breakout_index(candles: list[Candle], level: float, side: Side, after_ts: int,
                   p: EngineParams = DEFAULT_PARAMS) -> int | None:
    """First candle after the pattern's last pivot that CLOSED through the neckline (the breakout candle)."""
    for i, c in enumerate(candles):
        if c.ts <= after_ts:
            continue
        if (side is Side.SELL and c.c < level - p.clean_close_buffer_usd) or \
                (side is Side.BUY and c.c > level + p.clean_close_buffer_usd):
            return i
    return None


def find_neck_confirmation(candles: list[Candle], level: float, pad: float, side: Side,
                           p: EngineParams = DEFAULT_PARAMS, after_idx: int = -1,
                           close_level: float | None = None) -> tuple[int, str, float] | None:
    """Newest closed candle (within neck_confirm_bars) that confirms, AND price pulled back to the neckline
    on it or within rejection_max_gap bars before it. Candles up to `after_idx` (the breakout candle and
    everything before it) are never part of the pullback or the confirmation. `close_level` (the 3-touch zone's far
    edge) is the level the confirming candle must close strictly beyond. Returns (idx, shape, wick%)."""
    n = len(candles)
    for i in range(n - 1, max(after_idx, n - 1 - p.neck_confirm_bars), -1):
        got = neck_candle(candles[i], level if close_level is None else close_level, side, p)
        if got is None:
            continue
        lo = max(after_idx + 1, i - p.rejection_max_gap)
        # the pullback must come BEFORE the confirming candle: candle i can never be both
        back = any((c.h >= level - pad) if side is Side.SELL else (c.l <= level + pad) for c in candles[lo:i])
        if back:
            return i, got[0], got[1]
    return None
