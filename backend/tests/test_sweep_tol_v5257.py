"""v5.25.7 #11 (approved): the sweep tolerance is 0.9 x ATR (was 0.5). ATR stays the engine's reference_atr (median); the minimum-poke floor
SweepParams.floor (max($0.50 or M1 $0.25, 0.1 x ATR)) is unchanged. A sweep is still context only: it never creates a trade or a COUNTS slot."""
from __future__ import annotations

import pytest

from app.engine.entities import TF
from app.engine.sweeps import SweepParams, detect_sweeps
from tests.test_sweeps_v525 import ATR, bars, bearish_rows, flip, now_after

LEVEL = 3633.0                                            # the swing high in bearish_rows (ATR = 5.0 -> 0.5x = $2.50, 0.9x = $4.50)
OLD = SweepParams(sweep_tol_atr=0.5)


def run(poke: float, p: SweepParams = SweepParams(), rows=bearish_rows):
    cs = bars(TF.M15, rows(sweep_high=LEVEL + poke))
    return detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs), p)


def test_defaults_tolerance_is_0_9_floor_unchanged():
    p = SweepParams()
    assert p.sweep_tol_atr == 0.9
    assert (p.min_pen_usd, p.min_pen_atr, p.min_pen_usd_m1) == (0.50, 0.1, 0.25)
    assert p.floor(2.0) == 0.5 and p.floor(20.0) == 2.0 and p.floor(2.0, TF.M1) == 0.25 and p.floor(8.0, TF.M1) == 0.8


@pytest.mark.parametrize("poke", [2.6, 3.011, 3.5, 4.4, 4.49])                 # between 0.5 x ATR ($2.50) and 0.9 x ATR ($4.50)
def test_a_poke_between_half_and_0_9_atr_now_qualifies_but_did_not_at_0_5(poke):
    assert len(run(poke)) == 1
    assert run(poke, OLD) == []


@pytest.mark.parametrize("poke", [4.6, 5.0, 6.0, 9.0])                         # deeper than 0.9 x ATR: still a failed breakout, not a sweep
def test_a_poke_deeper_than_0_9_atr_still_does_not_qualify(poke):
    assert run(poke) == []
    assert len(run(poke, SweepParams(sweep_tol_atr=2.0))) == 1                  # it is only the tolerance that excludes it


@pytest.mark.parametrize("poke", [0.1, 0.3, 0.49])                             # under the floor max($0.50, 0.1 x ATR) = $0.50
def test_the_minimum_poke_floor_still_applies(poke):
    assert run(poke) == []
    assert len(run(0.6)) == 1                                                   # just above the floor still qualifies


def test_pokes_that_qualified_at_0_5_are_unchanged():
    for poke in (0.6, 1.0, 2.0, 2.5):
        assert len(run(poke)) == len(run(poke, OLD)) == 1


def test_bullish_mirror_uses_the_same_tolerance():
    cs = bars(TF.M15, flip(bearish_rows(sweep_high=LEVEL + 3.5)))
    assert len(detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs))) == 1
    assert detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs), OLD) == []


def test_the_reported_tolerance_follows_and_the_sweep_stays_context_only():
    (sw,) = run(3.5)
    assert sw["tolerance"] == round(0.9 * ATR, 3) == 4.5
    assert sw["counts"] is False and sw["creates_trade"] is False and sw["role"] == "context"


def test_known_m5_case_atr_arithmetic():
    # the 2026-11-24 06:25 M5 sweep: level 3619.647, poke 3.011, the engine's reference ATR there ~ 5.49 (0.5x = 2.74 refused it, 0.9x = 4.94 accepts it)
    atr, poke = 5.488, 3.011
    assert poke > 0.5 * atr and poke <= 0.9 * atr and poke >= SweepParams().floor(atr, TF.M5)
    cs = bars(TF.M5, bearish_rows(sweep_high=LEVEL + poke))
    assert len(detect_sweeps(cs, TF.M5, atr, now_after(TF.M5, cs))) == 1
    assert detect_sweeps(cs, TF.M5, atr, now_after(TF.M5, cs), OLD) == []
