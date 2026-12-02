"""E10 hack candle: big impulse + small follow-through within the window; boost only."""
from dataclasses import replace

import pytest

from app.engine import confluence
from app.engine.entities import Candle, Side, TF
from app.engine.hack import find_hacks, recent_hack
from app.engine.params import DEFAULT_PARAMS as P

ATR = 5.0
H = 3600


def c(i, o, cl, wick=0.5):
    return Candle(i * H, o, max(o, cl) + wick, min(o, cl) - wick, cl)


# 19 Nov screenshot shapes: 1h big green impulse ~4030→4048, then small greens; mirror for the red drop
BULL = [c(0, 4030, 4031), c(1, 4031, 4048), c(2, 4048, 4051), c(3, 4051, 4052)]
BEAR = [c(0, 4120, 4119), c(1, 4119, 4100), c(2, 4100, 4098), c(3, 4098, 4097)]


@pytest.mark.parametrize("tf", [TF.H1, TF.H4, TF.D1, TF.W1])
def test_bullish_and_bearish_hack_on_every_htf(tf):
    b = find_hacks(BULL, tf, ATR, Side.BUY)
    assert [(h.impulse_ts, h.follow_ts, h.tf) for h in b] == [(H, 2 * H, tf)]
    assert b[0].impulse_mid == 4039.5
    s = find_hacks(BEAR, tf, ATR, Side.SELL)
    assert [(h.impulse_ts, h.follow_ts) for h in s] == [(H, 2 * H)]
    assert find_hacks(BULL, tf, ATR, Side.SELL) == [] and find_hacks(BEAR, tf, ATR, Side.BUY) == []


def test_impulse_thresholds():
    weak = [c(0, 4030, 4033), c(1, 4033, 4034)]                     # body 3 < 1.0 × ATR
    assert find_hacks(weak, TF.H1, ATR, Side.BUY) == []
    wicky = [Candle(0, 4030, 4060, 4000, 4037), c(1, 4037, 4038)]   # body 7 but only 12% of range
    assert find_hacks(wicky, TF.H1, ATR, Side.BUY) == []


def test_follow_through_size_doji_and_window():
    big_follow = [c(0, 4031, 4048), c(1, 4048, 4056)]               # 8 > 40% of 17
    assert find_hacks(big_follow, TF.H1, ATR, Side.BUY) == []
    doji = [c(0, 4031, 4048), Candle(H, 4048, 4050, 4046, 4047.9)]  # red doji still counts
    assert len(find_hacks(doji, TF.H1, ATR, Side.BUY)) == 1
    # bars 1–2: too big to be follow-through, too wicky (body < 60% of range) to be a new impulse
    late = [c(0, 4031, 4048), c(1, 4048, 4055.5, wick=3), c(2, 4055.5, 4063, wick=3), c(3, 4063, 4064)]
    assert find_hacks(late, TF.H1, ATR, Side.BUY) == []                       # 3rd bar: outside window 2
    assert len(find_hacks(late, TF.H1, ATR, Side.BUY, p=replace(P, hack_window=3))) == 1


def test_structure_must_hold_impulse_midpoint():
    broken = [c(0, 4031, 4048), c(1, 4048, 4038), c(2, 4038, 4039)]    # closes below 50% (4039.5) first
    assert find_hacks(broken, TF.H1, ATR, Side.BUY) == []


def test_no_look_ahead_and_recency():
    assert find_hacks(BULL, TF.H1, ATR, Side.BUY, upto=1) == []         # follow-through not closed yet
    assert recent_hack(BULL, TF.H1, ATR, Side.BUY, at_ts=3 * H) is not None
    assert recent_hack(BULL, TF.H1, ATR, Side.BUY, at_ts=1 * H) is None
    stale = BULL + [c(i, 4052, 4052.5) for i in range(4, 10)]
    assert recent_hack(stale, TF.H1, ATR, Side.BUY, at_ts=9 * H) is None      # > hack_recent_bars ago
    failed = BULL + [c(4, 4052, 4035)]                                         # later close below impulse 50%
    assert recent_hack(failed, TF.H1, ATR, Side.BUY, at_ts=4 * H) is None


def test_boost_only_and_toggle_off():
    base = {"structure": 1, "zone": 0.6, "trigger": 0.8, "pattern": 0, "rr": 0.5}
    assert confluence.raw_score({**base, "hack": 1}, None) == confluence.raw_score(base, None) + P.w_hack
    assert P.hack_enabled and set(P.hack_tfs) == {"H4", "D1"}


def test_engine_toggle_changes_score_not_trades():
    import asyncio
    from app.data.adapters.mock import MockHistory, MockMarket
    from backtest.runner import MOCK_END_TS, run
    m5 = asyncio.run(MockHistory(MockMarket(seed=7), days=45, end_ts=MOCK_END_TS).fetch(TF.M5, 10**7))
    on = run(m5, warmup_days=35, modes=("intraday",), params=P)
    off = run(m5, warmup_days=35, modes=("intraday",), params=replace(P, hack_enabled=False))
    key = lambda r: [(t["trigger_ts"], t["outcome"]) for t in r["trades"]]
    assert key(on) == key(off)                                         # never creates or removes a trade
    assert sum(t["raw_score"] for t in on["trades"]) >= sum(t["raw_score"] for t in off["trades"])
