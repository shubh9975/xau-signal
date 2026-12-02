"""v5.23.2 regressions (user-approved 2026-11-21):
(a) $5 absolute swing floor in the zigzag: $2 chop in compressed ATR forms no swing/zone,
    a genuine $12-15 swing still does.
(b) Touch gap reduced 3 -> 1: rapid retests 1-2 bars apart join one cluster and reach 3 touches.
(c) Pin-first on marked levels restored (see also the restored v5.19 tests).
(d) Pin closing inside a BAND still gives no signal (see test_close_outside_v523.py, kept green).
(e) 1h 20:00 momentum candle (O 3672.5 H 3673 L 3658 C 3659.27, below 3,672.568) signals SELL in
    BOTH the scan/history path and the live ladder, with SL $10-17 and RR 2.0.
"""
from app.engine.entities import Candle, TF
from app.engine.level_signals import live_signals, scan_level_signals
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.structure import atr_series, zigzag
from app.engine.zones import cluster

H = 3600
T0 = 1_795_000_000 // H * H


def test_swing_floor_blocks_small_chop_in_compressed_atr():
    # $2 oscillation, $1 bars: ATR ~$1, so old thr (k*ATR ~ $1) made swings; new thr = max(1, 5) = $5: none.
    cs = [Candle(T0 + i * H, 3600.0 + (2.0 if i % 2 else 0.0), 3602.5 if i % 2 else 3600.5,
                  3599.5 if i % 2 else 3599.5, 3600.0 + (2.0 if i % 2 else 0.0)) for i in range(30)]
    assert zigzag(cs, atr_series(cs), 1.0) == []


def test_swing_floor_keeps_genuine_12_to_15_dollar_swings():
    # Rise 3600 -> 3615 then fall back, $3 steps: ATR ~$3, thr = max(3, 5) = $5, reversal $15 >> $5.
    pts = [3600 + 3 * i for i in range(6)] + [3615 - 3 * i for i in range(1, 6)]
    cs = [Candle(T0 + i * H, p, p + 1.0, p - 1.0, p) for i, p in enumerate(pts)]
    pivs = zigzag(cs, atr_series(cs), 1.0)
    assert any(pv.kind == "H" and abs(pv.price - 3615.0) < 1.5 for pv in pivs)


def test_touch_gap_is_1_and_rapid_retests_join_one_cluster():
    from app.engine.entities import Pivot
    assert P.min_bars_between_touches == 1
    # Three swing lows 2 bars apart at the same level: gap 3 would split them into 3 clusters of 1.
    pivs = [Pivot(i * 2, T0 + i * 2 * H, "L", 3600.0, 3602.0) for i in range(3)]
    cls = cluster(pivs, tol=8.0, max_width=75.0, min_gap=P.min_bars_between_touches)
    assert len(cls) == 1 and len(cls[0]) == 3


def _momentum_bars():
    lead = [Candle(T0 + i * H, 3600.0, 3603.0, 3597.0, 3600.0) for i in range(40)]
    mom = Candle(T0 + 40 * H, 3672.5, 3673.0, 3658.0, 3659.27)   # 1h 20:00, full red, 88% body
    return lead + [mom], mom


def test_momentum_20h_candle_signals_sell_in_scan():
    cs, mom = _momentum_bars()
    sigs = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": 3672.568}],
                              mom.ts + 2 * H)
    assert [s["side"] for s in sigs] == ["SELL"] and sigs[0]["kind"] == "FULL_CANDLE"
    assert sigs[0]["entry"] == 3659.27
    assert 10.0 <= sigs[0]["sl"] - sigs[0]["entry"] <= 17.0 and sigs[0]["rr1"] >= 2.0
    assert sigs[0]["counts"] is True and sigs[0]["tradeable"] is True


def test_momentum_20h_candle_confirms_sell_in_live_ladder():
    cs, mom = _momentum_bars()
    # 5m bars through the momentum hour, the last ones touching the marked level but with no
    # direction of their own (close exactly on the line), so the 1h momentum candle is the trigger.
    m5 = [Candle(mom.ts - (40 - i) * 300, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(40)]
    m5 += [Candle(mom.ts + k * 300, 3672.568, 3673.5, 3671.5, 3672.568) for k in range(12)]
    atr = {TF.H1: 25.0, TF.M5: 4.0, TF.M15: 6.0, TF.M30: 8.0}
    [s] = live_signals({TF.H1: cs, TF.M5: m5}, atr, [], [{"tf": "H1", "price": 3672.568}],
                       3659.27, mom.ts + H + 60)
    assert s["state"] == "CONFIRMED" and s["side"] == "SELL" and s["tf"] == "H1"
    assert s["entry"] == 3659.27
    assert 10.0 <= s["sl"] - s["entry"] <= 17.0 and s["rr1"] >= 2.0 and s["counts"] is True
