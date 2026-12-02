"""Rules C1–C8: wick/body percentage scoring.

C3: the body counts for the side of its colour.
    buy%  = lower wick% + (body% if green)
    sell% = upper wick% + (body% if red)
This reproduces every worked example in the PDF (see tests/test_candle_score.py).
"""
from __future__ import annotations

from .params import DEFAULT_PARAMS, EngineParams
from .entities import Candle, CandleRead, Control


def score(c: Candle, p: EngineParams = DEFAULT_PARAMS) -> CandleRead:
    rng = c.h - c.l
    if rng <= 0:
        return CandleRead(50.0, 50.0, 0.0, 0.0, 0.0, Control.NEUTRAL, False)

    upper = (c.h - c.body_top) / rng * 100.0
    lower = (c.body_bottom - c.l) / rng * 100.0
    body = abs(c.c - c.o) / rng * 100.0

    buy = lower + (body if c.is_green else 0.0)
    sell = upper + (body if c.is_red else 0.0)
    if not c.is_green and not c.is_red:      # doji: body is 0, split is wick-only
        buy, sell = lower, upper
    total = buy + sell
    if total > 0:                            # normalise float drift to exactly 100
        buy, sell = buy * 100.0 / total, sell * 100.0 / total

    if buy > p.control_threshold:
        ctrl = Control.BUY
    elif sell > p.control_threshold:
        ctrl = Control.SELL
    else:
        ctrl = Control.NEUTRAL
    full = max(buy, sell) >= p.full_control_pct
    return CandleRead(round(buy, 2), round(sell, 2), round(upper, 2),
                      round(body, 2), round(lower, 2), ctrl, full)


