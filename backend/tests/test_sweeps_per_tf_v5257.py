"""Liquidity sweeps per timeframe (v5.25.7): detection is independent on every timeframe, closed candles only, context only.
No detector rule changed in v5.25.7; these tests pin the behaviour the chart markers rely on.

`m5_reference_candles` is an APPROXIMATE reconstruction of docs/reference/liquidity_sweep_m5_xauusd_2026-11-24.jpeg (read off the
price axis, +/- $0.30; not provider data)."""
from __future__ import annotations

import pathlib

import pytest

from app.engine.entities import Candle, TF
from app.engine.sweeps import SWEEP_TFS, detect_sweeps, scan_sweeps
from app.engine.structure import atr_series

T0 = 1_800_000_000 // 86400 * 86400
REF = pathlib.Path(__file__).resolve().parents[2] / "docs" / "reference"
TFS = (TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1)


def bar(ts, o, h, l, c) -> Candle:
    return Candle(ts, o, h, l, c)


def sweep_series(tf: TF, level: float = 3620.0, side: str = "bull", start: int = T0) -> list[Candle]:
    """Flat, a clear swing low at `level` (bar 6), a rally and retrace, then a bar that pokes $1.2 through it and a bar that closes back."""
    s = tf.seconds
    sign = 1 if side == "bull" else -1
    mid = level + sign * 20                                   # the range sits 20 above (bull) / below (bear) the pool
    out: list[Candle] = []
    path = [mid] * 6 + [level] + [mid + sign * (k * 1.2) for k in range(1, 19)] + [mid + sign * 13 - sign * k * 2 for k in range(0, 6)]
    prev = mid
    for i, p in enumerate(path):
        if i == 6:                                            # the swing bar: its extreme IS the level
            o, c = prev, level + sign * 3
            h, l = (max(o, c) + 1, level) if side == "bull" else (level, min(o, c) - 1)
            out.append(bar(start + i * s, o, h, l, c)); prev = c
            continue
        o, c = prev, p
        out.append(bar(start + i * s, o, max(o, c) + 1, min(o, c) - 1, c)); prev = c
    n = len(out)
    pen = 1.2
    if side == "bull":
        out.append(bar(start + n * s, prev, prev + 1, level - pen, level - 0.4))                 # pokes through, closes still under
        out.append(bar(start + (n + 1) * s, level - 0.4, level + 6.5, level - 0.9, level + 5))     # closes back above
    else:
        out.append(bar(start + n * s, prev, level + pen, prev - 1, level + 0.4))
        out.append(bar(start + (n + 1) * s, level + 0.4, level + 0.9, level - 6.5, level - 5))
    return out


def now_after(cs: list[Candle], tf: TF) -> int:
    return cs[-1].ts + tf.seconds + 1


@pytest.mark.parametrize("tf", TFS)
def test_bullish_sweep_detected_on_each_timeframe_with_its_own_id(tf):
    cs = sweep_series(tf)
    r = detect_sweeps(cs, tf, 4.0, now_after(cs, tf))
    assert [x["type"] for x in r] == ["bullish"]
    s = r[0]
    assert s["tf"] == tf.value and s["id"].startswith(f"sweep-bullish-{tf.value}-") and s["bias"] == "BUY"
    assert abs(s["level"] - 3620.0) < 0.01 and abs(s["extreme"] - 3618.8) < 0.01 and s["bars_to_confirm"] == 2
    assert s["role"] == "context" and s["counts"] is False and s["creates_trade"] is False and s["status"] == "active"
    assert s["valid_until_ts"] == s["confirm_ts"] + {"M5": 36, "M15": 24, "M30": 16, "H1": 12, "H4": 8, "D1": 5}[tf.value] * tf.seconds


@pytest.mark.parametrize("tf", TFS)
def test_bearish_mirror_on_each_timeframe(tf):
    cs = sweep_series(tf, level=3700.0, side="bear")
    r = detect_sweeps(cs, tf, 4.0, now_after(cs, tf))
    assert [x["type"] for x in r] == ["bearish"] and r[0]["bias"] == "SELL" and abs(r[0]["level"] - 3700.0) < 0.01


def test_each_timeframe_is_scanned_from_its_own_candles_never_inferred_from_another():
    by_tf = {tf: sweep_series(tf) for tf in TFS}
    atr = {tf: 4.0 for tf in TFS}
    now = max(now_after(by_tf[tf], tf) for tf in TFS)
    both = scan_sweeps(by_tf, atr, [], [], now)
    assert sorted(s["tf"] for s in both) == sorted(tf.value for tf in TFS) and all(s["type"] == "bullish" for s in both)
    quiet = dict(by_tf)
    quiet[TF.M15] = [bar(c.ts, 3640, 3641, 3639, 3640) for c in by_tf[TF.M15]]          # kill the M15 sweep only
    out = scan_sweeps(quiet, atr, [], [], now)
    assert sorted(s["tf"] for s in out) == sorted(tf.value for tf in TFS if tf is not TF.M15)
    assert {s["id"] for s in out} == {s["id"] for s in both if s["tf"] != "M15"}          # every other timeframe untouched


def test_an_unfinished_candle_never_confirms_a_sweep():
    tf = TF.M5
    cs = sweep_series(tf)
    last = cs[-1]
    assert detect_sweeps(cs, tf, 4.0, last.ts + tf.seconds - 1) == []                                  # forming: the reclaim bar is not used
    assert [s["confirm_ts"] for s in detect_sweeps(cs, tf, 4.0, last.ts + tf.seconds)] == [last.ts]   # closed: confirmed


def test_acceptance_beyond_the_level_is_not_a_sweep_and_a_deep_poke_is_a_failed_breakout():
    tf = TF.H1
    cs = sweep_series(tf)
    held = cs[:-2] + [bar(cs[-2].ts, 3632, 3633, 3616, 3617), bar(cs[-1].ts, 3617, 3618, 3614, 3615)]     # closes stay below: accepted
    assert detect_sweeps(held, tf, 4.0, now_after(held, tf)) == []
    deep = cs[:-2] + [bar(cs[-2].ts, 3632, 3633, 3612, 3619.5), cs[-1]]                                    # $8 poke > 0.5 x ATR(4)
    assert detect_sweeps(deep, tf, 4.0, now_after(deep, tf)) == []


def test_m1_sweeps_exist_in_the_scan_but_are_the_lowest_timeframe():
    assert SWEEP_TFS[-1] is TF.M1 and set(TFS) <= set(SWEEP_TFS)


# ---- the user's M5 screenshot (docs/reference/...) -----------------------------------------------------------------------------------
def m5_reference_candles(closed_reclaim: bool) -> tuple[list[Candle], int]:
    """Left: lows around 3617-3622 incl. the swing low 3621.0; rally to ~3646.7; retrace; sweep wick to 3619.8; reclaim candle
    (O 3621.17 H 3624.11 L 3620.66 C 3623.15 in the screenshot header)."""
    s = 300
    closes = [3618.5, 3619.6, 3618.0, 3619.9, 3620.8, 3621.4, 3622.6, 3622.0,           # 0-7: left cluster
              3621.6, 3624.0, 3626.5, 3629.8, 3633.0, 3637.5, 3642.0, 3646.0,            # 8-15: rally (swing low 3621.0 is bar 8's wick)
              3643.0, 3639.5, 3636.0, 3632.5, 3630.0, 3628.0, 3626.4, 3625.2,            # 16-23: retrace
              3624.6, 3624.9, 3625.3, 3624.4]                                            # 24-27: back to the area
    cs: list[Candle] = []
    prev = 3618.0
    for i, c in enumerate(closes):
        cs.append(bar(T0 + i * s, prev, max(prev, c) + 1.6, min(prev, c) - 1.6, c)); prev = c
    cs[8] = bar(cs[8].ts, cs[8].o, cs[8].h, 3621.0, cs[8].c)                                # the swing low
    for i in (5, 6, 7):                                                                     # lows to its left / right stay above it
        cs[i] = bar(cs[i].ts, cs[i].o, cs[i].h, max(cs[i].l, 3622.2), cs[i].c)
    for i in (9, 10, 11):
        cs[i] = bar(cs[i].ts, cs[i].o, cs[i].h, max(cs[i].l, 3622.5), cs[i].c)
    cs[3] = bar(cs[3].ts, cs[3].o, cs[3].h, max(cs[3].l, 3621.8), cs[3].c)
    cs[4] = bar(cs[4].ts, cs[4].o, cs[4].h, max(cs[4].l, 3622.0), cs[4].c)
    n = len(cs)
    cs.append(bar(T0 + n * s, 3624.4, 3624.6, 3619.8, 3620.9))                              # the black candle: wick to 3619.8, closes just under 3621
    cs.append(bar(T0 + (n + 1) * s, 3621.17, 3624.11, 3620.66, 3623.15))                    # the circled reclaim candle
    now = T0 + (n + 2) * s if closed_reclaim else T0 + (n + 1) * s + 270                    # 04:31 left on the clock in the screenshot
    return cs, now


def test_reference_image_is_stored_in_the_project_reference_folder():
    img = REF / "liquidity_sweep_m5_xauusd_2026-11-24.jpeg"
    assert img.is_file() and img.stat().st_size > 10_000
    assert (REF / "README.md").is_file()
    assert img.read_bytes()[:3] == b"\xff\xd8\xff"                                          # a real JPEG, not a placeholder


def test_screenshot_pattern_is_a_bullish_m5_sweep_only_after_the_reclaim_candle_closes():
    cs, now_forming = m5_reference_candles(False)
    atr = atr_series(cs, 14)[-1]
    assert 2.0 < atr < 5.0                                                                    # an ordinary M5 gold range, so the ATR gates are real
    assert detect_sweeps(cs, TF.M5, atr, now_forming) == []                                   # screenshot moment: reclaim candle still forming
    cs2, now_closed = m5_reference_candles(True)
    r = detect_sweeps(cs2, TF.M5, atr_series(cs2, 14)[-1], now_closed)
    assert len(r) == 1
    s = r[0]
    assert s["type"] == "bullish" and s["tf"] == "M5" and s["bias"] == "BUY"
    assert abs(s["level"] - 3621.0) <= 1.0 and 3619.0 <= s["extreme"] <= 3620.5 and s["penetration"] < 2.0
    assert s["confirm_ts"] == cs2[-1].ts and s["bars_to_confirm"] == 2
    assert s["counts"] is False and s["creates_trade"] is False and s["role"] == "context"
