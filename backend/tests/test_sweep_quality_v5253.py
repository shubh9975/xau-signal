"""v5.25.3 sweep DETECTION quality (context only): a clearly defined prior swing + a real rejection close.
All thresholds are XAUUSD ATR multiples; nothing here is calibrated from BTC or any other instrument."""
from __future__ import annotations

import pytest

from app.engine.entities import Candle, TF
from app.engine.sweeps import SweepParams, detect_sweeps, scan_sweeps
from tests.test_sweeps_v525 import ATR, bars, bearish_rows, flip, now_after

D = SweepParams()


def run(rows, p=D, atr=ATR):
    cs = bars(TF.H1, rows)
    return detect_sweeps(cs, TF.H1, atr, now_after(TF.H1, cs), p)


def test_defaults_are_xau_atr_multiples():
    assert (D.min_swing_atr, D.min_reject_atr, D.sweep_tol_atr) == (0.5, 0.1, 0.9)    # v5.25.7 #11 UPDATED: sweep_tol_atr was 0.5


def test_baseline_clear_swing_with_real_rejection_is_still_detected_both_ways():
    assert [s["type"] for s in run(bearish_rows())] == ["bearish"]
    assert [s["type"] for s in run(flip(bearish_rows()))] == ["bullish"]


def test_a_ripple_in_a_flat_range_is_not_a_swing_to_sweep():
    rows = [(3600, 3602, 3598, 3601)] * 30
    rows.append((3601, 3603, 3599, 3602))                 # 30: a $1 ripple "pivot" 3603 (swing height 5 = 1 ATR here ...)
    rows += [(3601, 3602, 3599, 3601)] * 7
    rows.append((3601, 3604, 3600, 3602))                 # 38: pokes 3603 by $1 and closes back
    # the same shape on a high-ATR timeframe is a ripple: swing height (5) < 0.5 x ATR(40)
    assert run(rows, atr=40.0) == []


def test_swing_height_gate_is_configurable():
    rows = bearish_rows()
    assert run(rows, atr=ATR)                              # swing 3633 vs low 3605 = 28 >= 2.5
    assert run(rows, SweepParams(min_swing_atr=10.0)) == []   # demand a 10 ATR swing: this one is not clear enough
    assert run(rows, SweepParams(min_swing_atr=0.0))


def test_close_back_by_a_hair_is_not_a_rejection_but_a_real_close_back_is():
    hair = bearish_rows(sweep_close=3632.9)                # closes 0.1 under 3633: < 0.1 x ATR(5) = 0.5
    assert run(hair) == []
    assert run(hair, SweepParams(min_reject_atr=0.0))      # gate off -> the old behaviour
    assert run(bearish_rows(sweep_close=3629.0))           # 4.0 back: a real rejection


def test_a_hair_close_followed_by_a_real_rejection_next_bar_still_confirms():
    rows = bearish_rows(sweep_close=3633.2, next_close=3629.0)    # sweep bar closes just above, next closes well back
    (s,) = run(rows)
    assert s["bars_to_confirm"] == 2


def test_wick_must_be_pushed_past_the_prior_extreme_by_the_floor():
    # a poke smaller than max($0.50, 0.1 x ATR) is a tick, not a wick past the level
    assert run(bearish_rows(sweep_high=3633.3)) == []


def test_unfinished_candle_is_never_used():
    cs = bars(TF.H1, bearish_rows())
    assert detect_sweeps(cs, TF.H1, ATR, cs[-1].ts + 10, D) == []     # the sweep bar is still forming


def test_bullish_mirror_obeys_the_same_gates():
    assert run(flip(bearish_rows(sweep_close=3632.9))) == []
    assert run(flip(bearish_rows()), SweepParams(min_swing_atr=10.0)) == []


def test_sweeps_stay_context_only_after_tightening():
    (s,) = run(bearish_rows())
    assert (s["counts"], s["creates_trade"], s["role"]) == (False, False, "context")


@pytest.mark.parametrize("tf", [TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1])
def test_the_quality_gates_apply_on_every_timeframe(tf):
    cs = bars(tf, bearish_rows())
    now = now_after(tf, cs)
    assert [s["type"] for s in detect_sweeps(cs, tf, ATR, now, D)] == ["bearish"]
    assert detect_sweeps(bars(tf, bearish_rows(sweep_close=3632.9)), tf, ATR, now, D) == []
    out = scan_sweeps({tf: cs}, {tf: ATR}, [], [], now, D)
    assert all(s["counts"] is False and s["creates_trade"] is False for s in out)
