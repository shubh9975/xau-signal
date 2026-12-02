"""Rules E1–E6: entry triggers at the refined zone, on CLOSED trigger-TF candles only (C8).

NOTE (v5.25.7 review): no production code imports this module any more — the live paths use
level_signals.candle_direction (pin-first) and confirmation.find_confirmations (canonical 50% pin + momentum).
It is kept ONLY because backend/tests/test_candle_score.py exercises engulfing() / rejection() as
reference shapes, and because its 60%/30% pin numbers differ from the canonical 50%/2x/35% pin (engine/pin.py, decided in v5.25.7 F4): do NOT
re-wire a signal path to it without reconciling it with that definition.
"""
from __future__ import annotations

from .candle_score import score
from .params import DEFAULT_PARAMS, EngineParams
from .entities import Candle, Side

EPS = 1e-9


def engulfing(prev: Candle, cur: Candle, p: EngineParams = DEFAULT_PARAMS) -> Side | None:
    """E1: opposite-colour prior candle, current body covers the
    prior body, and the current candle's own side scores > 50% (C6)."""
    rd = score(cur, p)
    if prev.is_red and cur.is_green and cur.o <= prev.c + EPS and cur.c >= prev.o - EPS \
            and (cur.c - cur.o) > (prev.o - prev.c) * 0.999 and rd.buy_pct > p.control_threshold:
        return Side.BUY
    if prev.is_green and cur.is_red and cur.o >= prev.c - EPS and cur.c <= prev.o + EPS \
            and (cur.o - cur.c) > (prev.c - prev.o) * 0.999 and rd.sell_pct > p.control_threshold:
        return Side.SELL
    return None


def rejection(cur: Candle, side: Side, p: EngineParams = DEFAULT_PARAMS) -> bool:
    """E2 / C6: long wick on the defending side and a score that clears the threshold."""
    rd = score(cur, p)
    if side is Side.BUY:
        return rd.buy_pct >= p.rejection_min_score and rd.lower_pct >= p.rejection_min_wick
    return rd.sell_pct >= p.rejection_min_score and rd.upper_pct >= p.rejection_min_wick


