"""v5.25.7 REVIEW F6 (approved): a close EXACTLY at the zone band edge counts as at / beyond the edge.
BUY (support band): close >= band top.  SELL (resistance band): close <= band bottom.  Strictly inside the band is still no signal.
Marked levels (zero-width) keep their strict comparison; REJECTION_ONLY (pin, or momentum body >= 70%) is untouched.
v5.25.7 F8 UPDATE: the pin and plain-close helper candles below OPEN on the right side of the band (BUY: open >= band top, SELL: open <= band bottom), because F8 makes a
wrong-side open no signal for them. Momentum candles are exempt from F8 (approved exception), so their rows are back and keep their original opening prices."""
from __future__ import annotations

import pytest

from app.engine.entities import Candle, Side, TF
from app.engine.level_signals import candle_direction, live_signals, scan_level_signals
from tests.test_close_outside_v523 import ATR, H, T0, band, bars

SUP_TOP, SUP_BOT = 3540.0, 3530.0            # support band: BUY needs a close at / above 3540
RES_TOP, RES_BOT = 3682.0, 3672.0            # resistance band: SELL needs a close at / below 3672


def buy_pin(close: float) -> Candle:          # lower wick ~92%, body 4%: a buying pin closing at `close`, opening just ABOVE it (F8: right side)
    return Candle(0, close + 0.5, close + 1.0, close - 11.0, close)


def sell_pin(close: float) -> Candle:         # upper wick ~92%, body 4%: a selling pin closing at `close`, opening just BELOW it (F8: right side)
    return Candle(0, close - 0.5, close + 11.0, close - 1.0, close)


def buy_momentum(close: float) -> Candle:     # body 90% of range, green
    return Candle(0, close - 9.0, close + 0.5, close - 9.5, close)


def sell_momentum(close: float) -> Candle:    # body 90% of range, red
    return Candle(0, close + 9.0, close + 9.5, close - 0.5, close)


def plain_up(close: float) -> Candle:         # body 50%, no pin: a plain close (red candle that opened above the band: F8 right side)
    return Candle(0, close + 2.0, close + 3.0, close - 1.0, close)


def plain_down(close: float) -> Candle:
    return Candle(0, close - 2.0, close + 1.0, close - 3.0, close)


# ---- support band, BUY ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("make, kind", [(buy_pin, "REJECTION_CLOSE"), (buy_momentum, "FULL_CANDLE"), (plain_up, "FULL_CANDLE")])
def test_buy_close_exactly_at_the_support_band_top_counts_as_at_or_above(make, kind):
    z = band(TF.H1, SUP_TOP, SUP_BOT)
    assert candle_direction(make(SUP_TOP), z) == (Side.BUY, kind)             # exactly at the top: now a BUY (was no signal)
    assert candle_direction(make(SUP_TOP + 0.01), z) == (Side.BUY, kind)      # beyond the edge: unchanged
    assert candle_direction(make(SUP_TOP - 0.01), z) is None                  # a cent inside the band: still no signal
    assert candle_direction(make(SUP_TOP - 5.0), z) is None                   # deep inside: still no signal


# ---- resistance band, SELL -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("make, kind", [(sell_pin, "REJECTION_CLOSE"), (sell_momentum, "FULL_CANDLE"), (plain_down, "FULL_CANDLE")])
def test_sell_close_exactly_at_the_resistance_band_bottom_counts_as_at_or_below(make, kind):
    z = band(TF.H1, RES_TOP, RES_BOT)
    assert candle_direction(make(RES_BOT), z) == (Side.SELL, kind)
    assert candle_direction(make(RES_BOT - 0.01), z) == (Side.SELL, kind)
    assert candle_direction(make(RES_BOT + 0.01), z) is None
    assert candle_direction(make(RES_BOT + 5.0), z) is None


def test_the_far_edge_is_not_the_edge_a_buy_closing_at_the_bottom_or_a_sell_at_the_top_is_still_inside():
    sup, res = band(TF.H1, SUP_TOP, SUP_BOT), band(TF.H1, RES_TOP, RES_BOT)
    assert candle_direction(buy_pin(SUP_BOT), sup) is None
    assert candle_direction(sell_pin(RES_TOP), res) is None


def test_marked_levels_zero_width_keep_their_strict_comparison_and_pin_first():
    line = band(TF.H1, 3650.0, 3650.0)
    assert candle_direction(plain_up(3650.0), line) is None                   # a plain close exactly ON a line is neither above nor below
    assert candle_direction(plain_down(3650.0), line) is None
    assert candle_direction(plain_up(3650.01), line) == (Side.BUY, "FULL_CANDLE")
    assert candle_direction(buy_pin(3649.0), line) == (Side.BUY, "REJECTION_CLOSE")     # pin-first on a marked line: unchanged
    assert candle_direction(sell_pin(3651.0), line) == (Side.SELL, "REJECTION_CLOSE")


# ---- the same edge through the scan and the live ladder ------------------------------------------------------------------------------
def _scan(z, row):
    cs = bars([row])
    return scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [z], [], cs[-1].ts + 2 * H)


def test_scan_gives_a_signal_for_a_pin_closing_exactly_at_the_band_edge_and_none_just_inside():
    z_sup = band(TF.H1, SUP_TOP, SUP_BOT)
    exact = _scan(z_sup, (3540.5, 3541.0, 3529.0, SUP_TOP))                   # buying pin, close == band top
    assert [s["side"] for s in exact] == ["BUY"] and exact[0]["kind"] == "REJECTION_CLOSE"
    assert 10.0 <= exact[0]["entry"] - exact[0]["sl"] <= 17.0 and exact[0]["rr1"] >= 2.0     # the locked risk rules still apply
    assert _scan(z_sup, (3540.5, 3541.0, 3529.0, SUP_TOP - 0.01)) == []
    z_res = band(TF.H1, RES_TOP, RES_BOT)
    exact = _scan(z_res, (3671.5, 3683.0, 3671.0, RES_BOT))                   # selling pin, close == band bottom
    assert [s["side"] for s in exact] == ["SELL"] and exact[0]["kind"] == "REJECTION_CLOSE"
    assert _scan(z_res, (3671.5, 3683.0, 3671.0, RES_BOT + 0.01)) == []


def test_a_plain_close_at_the_edge_is_still_blocked_by_rejection_only():
    assert _scan(band(TF.H1, SUP_TOP, SUP_BOT), (SUP_TOP + 2.0, SUP_TOP + 3.0, SUP_TOP - 1.0, SUP_TOP)) == []     # 50% body, not a pin / momentum


def test_live_ladder_confirms_a_pin_closing_exactly_at_the_band_top_and_waits_just_inside():
    z = band(TF.M30, SUP_TOP, SUP_BOT)
    touch = T0 + 10 * H
    lead = [Candle(touch - (40 - i) * 300, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(40)]
    exact = Candle(touch, 3540.5, 3541.0, 3529.0, SUP_TOP)
    [s] = live_signals({TF.M5: lead + [exact]}, ATR, [z], [], SUP_TOP, touch + 320)
    assert s["state"] == "CONFIRMED" and s["side"] == "BUY" and s["tf"] == "M5"
    assert 10.0 <= s["entry"] - s["sl"] <= 17.0 and s["rr1"] >= 2.0
    inside = Candle(touch, 3540.5, 3541.0, 3529.0, SUP_TOP - 0.01)
    [w] = live_signals({TF.M5: lead + [inside]}, ATR, [z], [], SUP_TOP - 0.01, touch + 320)
    assert w["state"] == "WAITING" and w["side"] is None
