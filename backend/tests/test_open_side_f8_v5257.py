"""v5.25.7 REVIEW F8 (approved): the level engine's OPEN-SIDE rule, band zones only. A BUY at a support band must open at/above the band top,
a SELL at a resistance band at/below the band bottom (inclusive at the edge, like F6). A wrong-side open (opened under the support and rallied
through it) is a break, not a bounce: no signal even when the close is outside the band. Marked levels (zero-width, also the channel trendline
zones) are untouched. The mode engine keeps its own from_right_side rule (tests/test_review_fixes.py).
MOMENTUM EXCEPTION (approved after F8): a true momentum candle (FULL_CANDLE, body >= 70%) is exempt from the open-side check and confirms on the
close-outside rule alone (F6 inclusive). Only pins and plain closes are held to the open side."""
from __future__ import annotations

import inspect

import pytest

from app.engine import sweep_signals
from app.engine.entities import Candle, Side, TF
from app.engine.level_signals import candle_direction, live_signals, scan_level_signals
from tests.test_close_outside_v523 import ATR, H, T0, band, bars

TOP, BOT = 3540.0, 3530.0                       # support band
RTOP, RBOT = 3682.0, 3672.0                     # resistance band


def buy(open_: float, close: float = 3541.5) -> Candle:        # lower wick to 3528, tiny body when opened near the close: a buying pin
    return Candle(0, open_, max(open_, close) + 0.5, 3528.0, close)


def sell(open_: float, close: float = 3670.5) -> Candle:
    return Candle(0, open_, max(open_, close) + 20.0, min(open_, close) - 0.5, close)     # long upper wick: a selling pin whenever the body is small


# ---- PINS: held to the open side ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("open_, ok", [(3545.0, True), (3541.0, True), (TOP, True),            # at / above the top: right side (inclusive)
                                        (TOP - 0.01, False), (3535.0, False)])                  # inside the band: wrong side
def test_buy_pin_must_open_at_or_above_the_support_band_top(open_, ok):
    z = band(TF.H1, TOP, BOT)
    c = buy(open_)
    assert (candle_direction(c, z) == (Side.BUY, "REJECTION_CLOSE")) is ok
    if not ok:
        assert candle_direction(c, z) is None                      # not even a plain close: the whole candle is refused


@pytest.mark.parametrize("open_, ok", [(3660.0, True), (3671.0, True), (RBOT, True), (RBOT + 0.01, False), (3677.0, False), (RTOP, False), (3690.0, False)])
def test_sell_pin_must_open_at_or_below_the_resistance_band_bottom(open_, ok):
    z = band(TF.H1, RTOP, RBOT)
    c = sell(open_)
    assert (candle_direction(c, z) == (Side.SELL, "REJECTION_CLOSE")) is ok
    if not ok:
        assert candle_direction(c, z) is None


def test_close_side_and_open_side_are_independent_gates():
    z = band(TF.H1, TOP, BOT)
    assert candle_direction(buy(3545.0, close=3539.9), z) is None          # right open, close still inside the band: F6 / v5.23 rule
    assert candle_direction(buy(3535.0, close=3541.5), z) is None          # close outside, open inside: F8


# ---- PLAIN CLOSES: held to the open side ---------------------------------------------------------------------------------------------
def test_plain_closes_are_held_to_the_open_side():
    z, zr = band(TF.H1, TOP, BOT), band(TF.H1, RTOP, RBOT)
    assert candle_direction(Candle(0, 3535.0, 3544.0, 3532.0, 3542.0), z) is None                          # plain ~58% body, opened inside the band, closed above it
    assert candle_direction(Candle(0, 3541.0, 3546.0, 3539.0, 3545.0), z) == (Side.BUY, "FULL_CANDLE")      # same shape, opened at/above the top
    assert candle_direction(Candle(0, 3677.0, 3680.0, 3667.0, 3669.0), zr) is None                        # plain SELL opened inside the band
    assert candle_direction(Candle(0, 3671.0, 3673.0, 3666.0, 3668.0), zr) == (Side.SELL, "FULL_CANDLE")


# ---- MOMENTUM: exempt (confirms on the close-outside rule alone) -------------------------------------------------------------------------
@pytest.mark.parametrize("o, h, l, c", [(3531.0, 3550.5, 3530.5, 3550.0),      # opened INSIDE the band, closed above it
                                         (3520.0, 3541.0, 3519.5, 3540.5),      # opened far BELOW the band, closed above its top
                                         (3531.0, 3540.5, 3530.5, 3540.0)])     # close exactly AT the band top (F6 inclusive)
def test_momentum_exemption_a_wrong_side_open_still_confirms_a_buy_on_the_close_alone(o, h, l, c):
    assert abs(c - o) / (h - l) >= 0.70 and o < TOP                           # a true momentum candle that opens on the wrong side
    assert candle_direction(Candle(0, o, h, l, c), band(TF.H1, TOP, BOT)) == (Side.BUY, "FULL_CANDLE")


@pytest.mark.parametrize("o, h, l, c", [(3680.0, 3680.5, 3659.5, 3660.0), (3690.0, 3690.5, 3671.5, 3672.0), (3681.0, 3681.5, 3672.0, 3672.0)])
def test_momentum_exemption_mirror_for_a_sell(o, h, l, c):
    assert abs(c - o) / (h - l) >= 0.70 and o > RBOT
    assert candle_direction(Candle(0, o, h, l, c), band(TF.H1, RTOP, RBOT)) == (Side.SELL, "FULL_CANDLE")


def test_momentum_exemption_still_needs_the_close_outside_the_band():
    assert candle_direction(Candle(0, 3531.0, 3540.0, 3530.5, 3539.9), band(TF.H1, TOP, BOT)) is None       # momentum, close a cent inside: F6 rule, no signal
    assert candle_direction(Candle(0, 3681.0, 3681.5, 3672.0, 3672.1), band(TF.H1, RTOP, RBOT)) is None


# ---- marked levels and channel line zones: untouched ------------------------------------------------------------------------------
def test_zero_width_marked_levels_keep_pin_first_whatever_the_open():
    line = band(TF.H1, 3650.0, 3650.0)
    assert candle_direction(Candle(0, 3649.0, 3652.0, 3640.0, 3650.5), line) == (Side.BUY, "REJECTION_CLOSE")    # opened BELOW the line: still a signal
    assert candle_direction(Candle(0, 3651.0, 3660.0, 3648.5, 3649.5), line) == (Side.SELL, "REJECTION_CLOSE")  # opened ABOVE the line: still a signal
    assert candle_direction(Candle(0, 3640.0, 3652.0, 3639.0, 3651.5), line) == (Side.BUY, "FULL_CANDLE")        # momentum at a line: as before


# ---- scan and live ladder ---------------------------------------------------------------------------------------------------------------
def _scan(z, row):
    cs = bars([row])
    return scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [z], [], cs[-1].ts + 2 * H)


def test_scan_drops_a_wrong_side_pin_and_keeps_a_right_side_one():
    z = band(TF.H1, TOP, BOT)
    assert _scan(z, (3535.0, 3542.0, 3515.0, 3541.5)) == []                                  # PIN opened inside the band: no signal
    right = _scan(z, (3541.0, 3542.0, 3528.0, 3541.5))
    assert [s["side"] for s in right] == ["BUY"] and right[0]["kind"] == "REJECTION_CLOSE" and 10.0 <= right[0]["entry"] - right[0]["sl"] <= 17.0
    zr = band(TF.H1, RTOP, RBOT)
    assert _scan(zr, (3677.0, 3697.0, 3670.0, 3670.5)) == []                                 # SELL pin opened inside the band
    assert [s["side"] for s in _scan(zr, (3671.0, 3683.0, 3670.0, 3670.5))] == ["SELL"]


def test_live_ladder_waits_on_a_wrong_side_pin_and_confirms_on_a_right_side_one():
    z = band(TF.M30, TOP, BOT)
    touch = T0 + 10 * H
    lead = [Candle(touch - (40 - i) * 300, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(40)]
    [w] = live_signals({TF.M5: lead + [Candle(touch, 3535.0, 3542.0, 3515.0, 3541.5)]}, ATR, [z], [], 3541.5, touch + 320)
    assert w["state"] == "WAITING" and w["side"] is None
    [s] = live_signals({TF.M5: lead + [Candle(touch, 3541.0, 3542.0, 3528.0, 3541.5)]}, ATR, [z], [], 3541.5, touch + 320)
    assert s["state"] == "CONFIRMED" and s["side"] == "BUY" and 10.0 <= s["entry"] - s["sl"] <= 17.0 and s["rr1"] >= 2.0


def test_scan_and_live_ladder_keep_a_momentum_candle_that_opens_on_the_wrong_side():
    z = band(TF.H1, TOP, BOT)
    got = _scan(z, (3531.0, 3551.0, 3530.5, 3550.0))                       # 97% green body, opened inside the band, closed above it
    assert [s["side"] for s in got] == ["BUY"] and got[0]["kind"] == "FULL_CANDLE"
    zl = band(TF.M30, TOP, BOT)
    touch = T0 + 10 * H
    lead = [Candle(touch - (40 - i) * 300, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(40)]
    [s] = live_signals({TF.M5: lead + [Candle(touch, 3531.0, 3551.0, 3530.5, 3550.0)]}, ATR, [zl], [], 3550.0, touch + 320)
    assert s["state"] == "CONFIRMED" and s["side"] == "BUY" and s["kind"] == "FULL_CANDLE"


def test_the_f7_terminal_row_is_unchanged():
    from tests.test_terminal_rows_v5257 import SL_BAR, _one
    assert _one([SL_BAR], 3680.0)["state"] == "SL_HIT"


# ---- scope: M1 sweep signals do not use candle_direction; the mode engine keeps its own rule -----------------------------------------
def test_m1_sweep_signals_do_not_go_through_candle_direction():
    assert "candle_direction" not in inspect.getsource(sweep_signals)


def test_the_mode_engine_rule_is_a_separate_unchanged_one():
    from app.engine.confirmation import rejection_wick
    from app.engine.entities import Zone, ZoneState
    z = Zone("z", TF.M30, 4005.0, 4000.0, ZoneState.VALID, [], 0, 0, 0, 0)
    assert rejection_wick(Candle(0, 4002.0, 4005.0, 3992.0, 4004.0), z, Side.BUY, 0.6) is not None   # opens inside the band (>= bottom): the mode engine still allows it
    assert candle_direction(Candle(0, 4002.0, 4005.0, 3992.0, 4006.0), z) is None                    # the level engine still refuses an inside-open pin
