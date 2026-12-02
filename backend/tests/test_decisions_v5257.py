"""v5.25.7 review decisions (A4-LOW-1, A4-LOW-2 implemented; A3-F3 kept strict).

#12 each channel trendline must travel >= 0.5 x ATR over the span on its OWN (not the average of the two);
#13 the two lines' touch spans must overlap by >= 3 bars (was 1);
#10 keep strict: a sweep gets no zone confluence and no M1 sweep signal from an IN_ZONE role, only RESISTANCE (bearish) / SUPPORT (bullish).
Nothing here touches COUNTS, risk numbers, REJECTION_ONLY or the 15% parallel tolerance."""
from __future__ import annotations

import pytest

from app.engine import channels
from app.engine.channels import DEFAULT_CH, ChannelParams, Line, detect_channel
from app.engine.entities import Candle, Pivot, TF, ZoneRole
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.sweeps import scan_sweeps
from tests.test_m1_sweeps_v5254 import SUPPORT_FAR, build, m1_sweeps, zone
from tests.test_sweeps_v525 import ATR, _zone, bars, bearish_rows, now_after

N, H, T0 = 40, 3600, 1_800_000_000 // 3600 * 3600
ATR_H1 = 10.0                                       # min slope = 0.5 x 10 = $5 over the span


def _candles() -> list[Candle]:
    return [Candle(T0 + i * H, 3600.0, 3601.0, 3599.0, 3600.0) for i in range(N)]    # closes sit between the lines below


def _line(kind: str, m: float, y0: float, idxs: list[int]) -> Line:
    pts = [Pivot(i, T0 + i * H, kind, y0 + m * i, y0 + m * i) for i in idxs]
    return Line(kind, m, 0, y0, pts)


def _detect(monkeypatch, upper: Line, lower: Line):
    monkeypatch.setattr(channels, "_lines", lambda pts, kind, tol, cp: [upper] if kind == "H" else [lower])
    pivots = [*upper.touches, *lower.touches]
    return detect_channel(_candles(), TF.H1, [ATR_H1] * N, pivots, ATR_H1, 1.0, P)


# ---- #12 per-line minimum slope --------------------------------------------------------------------------------------------------
def test_defaults_are_unchanged_where_not_decided():
    assert DEFAULT_CH.parallel_tol == 0.15 and DEFAULT_CH.min_slope_atr == 0.5 and DEFAULT_CH.min_touch_gap == 3
    assert DEFAULT_CH.min_overlap_bars == 3 and ChannelParams().min_touches == 3


def test_both_lines_rising_enough_is_a_channel(monkeypatch):
    u, lw = _line("H", 0.3, 3640.0, [0, 6, 12, 18, 24]), _line("L", 0.3, 3560.0, [0, 6, 12, 18, 24])   # 0.3 x 24 = $7.2 each >= $5
    assert _detect(monkeypatch, u, lw) is not None


def test_one_flat_line_fails_even_when_the_average_slope_passes(monkeypatch):
    u, lw = _line("H", 0.4, 3640.0, [0, 6, 12, 18, 24]), _line("L", 0.05, 3560.0, [0, 6, 12, 18, 24])
    assert abs((u.m + lw.m) / 2) * 24 >= DEFAULT_CH.min_slope_atr * ATR_H1          # the OLD rule (average) would have passed: $5.4 >= $5 (and drift $8.4 stays inside 15% of the width)
    assert abs(lw.m) * 24 < DEFAULT_CH.min_slope_atr * ATR_H1                      # but the lower line alone travels only $1.2
    assert _detect(monkeypatch, u, lw) is None


def test_the_other_line_flat_also_fails_and_a_falling_channel_is_judged_by_magnitude(monkeypatch):
    assert _detect(monkeypatch, _line("H", 0.05, 3640.0, [0, 6, 12, 18, 24]), _line("L", 0.4, 3560.0, [0, 6, 12, 18, 24])) is None
    dn_u, dn_l = _line("H", -0.3, 3640.0, [0, 6, 12, 18, 24]), _line("L", -0.3, 3560.0, [0, 6, 12, 18, 24])
    assert _detect(monkeypatch, dn_u, dn_l) is not None


# ---- #13 overlap >= 3 bars -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lower_first, overlap, found", [(10, 2, False), (9, 3, True), (6, 6, True), (12, 0, False)])
def test_the_lines_must_overlap_by_at_least_three_bars(monkeypatch, lower_first, overlap, found):
    u = _line("H", 0.3, 3640.0, [0, 3, 6, 12])                                      # touch span 0..12
    lw = _line("L", 0.3, 3560.0, [lower_first, lower_first + 6, lower_first + 12, lower_first + 18])
    assert min(u.last, lw.last) - max(u.first, lw.first) == overlap
    assert (_detect(monkeypatch, u, lw) is not None) is found


# ---- #10 keep strict: IN_ZONE never gives sweep confluence or an M1 sweep signal ----------------------------------------------------
def test_in_zone_role_gives_no_sweep_confluence_while_resistance_does():
    cs = bars(TF.M15, bearish_rows())
    now = now_after(TF.M15, cs)
    z = _zone(3640.0, 3631.0)
    for role in (ZoneRole.IN_ZONE, ZoneRole.SUPPORT):
        z.role = role
        sw = scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [z], [], now)[0]
        assert sw["confluence"] is False and sw["zone_id"] is None, role
    z.role = ZoneRole.RESISTANCE
    assert scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [z], [], now)[0]["confluence"] is True


def test_in_zone_role_builds_no_m1_sweep_signal_while_resistance_does():
    rows, sw = m1_sweeps()
    assert sw
    assert build(rows, sw, [zone(3606.0, 3602.0, ZoneRole.IN_ZONE), SUPPORT_FAR]) == []
    assert len(build(rows, sw, [zone(3606.0, 3602.0, ZoneRole.RESISTANCE), SUPPORT_FAR])) == 1
