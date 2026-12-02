"""v5.25.7 REVIEW F4 (approved): ONE canonical pin-bar definition for the level engine (level_signals.candle_direction) and the mode engine
(confirmation.trigger_shape / rejection_wick, which the 5m/15m confirmation, the HTF-pin boost and the E13 neckline entry all use).

  buying pin  = lower wick >= 50% of the range, >= 2 x the upper wick, body <= 35% of the range
  selling pin = upper wick >= 50% of the range, >= 2 x the lower wick, body <= 35% of the range

The momentum candle (body >= 70% of the range) is a separate rule and is NOT changed here. The mode engine used to ask for a 70% wick
only; every 70% wick also satisfies the 2x and 35% conditions, so the old mode pin was a strict subset of this definition."""
from __future__ import annotations

from .entities import Candle, Side

PIN_WICK, PIN_WICK_X, PIN_BODY = 0.50, 2.0, 0.35


def pin_wick_pct(c: Candle, side: Side, min_wick: float = PIN_WICK) -> float | None:
    """The defending wick as a % of the candle's range when `c` is a pin for `side` (BUY = lower wick, SELL = upper wick), else None.
    `min_wick` is the 50% wick fraction (a caller may pass the engine parameter; the 2x and 35% conditions are fixed)."""
    rng = c.h - c.l
    if rng <= 0:
        return None
    body = abs(c.c - c.o) / rng
    lo, up = (c.body_bottom - c.l) / rng, (c.h - c.body_top) / rng
    mine, other = (lo, up) if side is Side.BUY else (up, lo)
    if mine >= min_wick and mine >= PIN_WICK_X * other and body <= PIN_BODY:
        return round(mine * 100.0, 1)
    return None
