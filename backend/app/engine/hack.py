"""E10 "Hack" candle (dev notes + 19 Nov screenshot): a big impulse candle followed within 1–2 bars by a
small follow-through candle (same colour, or a doji). Bullish = continuation up, bearish = mirror.

Boost / annotation only: it never creates or confirms an entry on its own (E7 stays the entry rule).
All thresholds live in EngineParams (hack_*) so they can be tuned and backtested per timeframe.
"""
from __future__ import annotations

from dataclasses import dataclass

from .entities import Candle, Side, TF
from .params import DEFAULT_PARAMS, EngineParams


@dataclass(slots=True, frozen=True)
class Hack:
    side: Side
    tf: TF
    impulse_ts: int
    follow_ts: int
    follow_idx: int
    impulse_top: float       # impulse body
    impulse_bottom: float

    @property
    def impulse_mid(self) -> float:
        return round((self.impulse_top + self.impulse_bottom) / 2, 2)


def _is_impulse(c: Candle, side: Side, atr: float, p: EngineParams) -> bool:
    rng = c.h - c.l
    if rng <= 0 or (not c.is_green if side is Side.BUY else not c.is_red):
        return False
    return c.body >= p.hack_impulse_atr * atr and c.body / rng >= p.hack_impulse_body_frac


def _is_follow(c: Candle, imp: Candle, side: Side, p: EngineParams) -> bool:
    rng = c.h - c.l
    doji = rng > 0 and c.body / rng <= p.hack_doji_body_frac or c.body == 0
    same = c.is_green if side is Side.BUY else c.is_red
    return (same or doji) and c.body <= p.hack_follow_max_frac * imp.body


def _holds(c: Candle, mid: float, side: Side) -> bool:
    """Structure intact: nothing after the impulse closes back through its 50% body."""
    return c.c >= mid if side is Side.BUY else c.c <= mid


def find_hacks(candles: list[Candle], tf: TF, atr: float, side: Side, upto: int | None = None,
               p: EngineParams = DEFAULT_PARAMS) -> list[Hack]:
    """All hacks whose follow-through candle closed by index `upto` (no look-ahead), oldest first."""
    if atr <= 0 or not candles:
        return []
    end = len(candles) - 1 if upto is None else min(upto, len(candles) - 1)
    out: list[Hack] = []
    for i in range(end):
        imp = candles[i]
        if not _is_impulse(imp, side, atr, p):
            continue
        mid = (imp.body_top + imp.body_bottom) / 2
        for j in range(i + 1, min(i + p.hack_window, end) + 1):
            c = candles[j]
            if not _holds(c, mid, side):
                break
            if _is_follow(c, imp, side, p):
                out.append(Hack(side, tf, imp.ts, c.ts, j, imp.body_top, imp.body_bottom))
                break
    return out


def recent_hack(candles: list[Candle], tf: TF, atr: float, side: Side, at_ts: int,
                p: EngineParams = DEFAULT_PARAMS) -> Hack | None:
    """Newest hack on `tf` that completed at or before `at_ts`, within `hack_recent_bars` bars of it,
    and whose impulse midpoint still holds up to `at_ts`."""
    upto = max((i for i, c in enumerate(candles) if c.ts <= at_ts), default=-1)
    if upto < 0:
        return None
    lo = max(0, upto - p.hack_recent_bars - p.hack_window - 1)
    for h in reversed(find_hacks(candles[lo:upto + 1], tf, atr, side, None, p)):
        if upto - (lo + h.follow_idx) > p.hack_recent_bars:
            break
        if all(_holds(c, h.impulse_mid, side) for c in candles[lo + h.follow_idx:upto + 1]):
            return h
    return None
