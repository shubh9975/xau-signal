"""v5.20: every confirmed candle is shown (no-trade ones flagged with the reason), the window is today + yesterday
(UTC), and the 1-trade/day `counts` flag is decided over the whole UTC day. The arrow candle check runs on the real
OANDA/Twelve Data H1 bars saved in zone_truth_bars/ (Nov 19 2026, the SELL at the marked 3,672.568)."""
import csv
import datetime as dt
from pathlib import Path

import pytest

from app.engine.entities import Candle, TF
from app.engine.level_signals import load_marked, scan_level_signals, window_start
from app.engine.strategy_engine import StrategyEngine

BARS = Path(__file__).resolve().parents[1] / "zone_truth_bars"
H = 3600
# the saved bars are downloaded market data: git-ignored, so a fresh clone (CI) does not have them
needs_bars = pytest.mark.skipif(not all((BARS / f"{t}.csv").is_file() for t in ("H1", "H4", "D1", "W1")),
                                reason="zone_truth_bars/ not present (git-ignored market data: make zone-truth)")


def utc(s: str) -> int:
    return int(dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc).timestamp())


def engine_signals(now: int) -> list[dict]:
    cbt = {}
    for t in ("H1", "H4", "D1", "W1"):
        rows = csv.DictReader(open(BARS / f"{t}.csv"))
        cs = [Candle(int(r["ts"]), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rows]
        cbt[TF(t)] = [c for c in cs if c.ts + TF(t).seconds <= now]
    eng = StrategyEngine()
    eng.marked = load_marked("marked_levels.json")
    eng.run_all(cbt, cbt[TF.H1][-1].c, now=now)
    return eng.level_signals


@needs_bars
def test_v5232_momentum_allowed_on_real_1h_bars():
    # v5.23.2: momentum (body >= 70%) now signals in scan as well as live; plain closes stay blocked.
    sigs = engine_signals(utc("2026-11-20T18:13"))
    assert sigs and all(s["kind"] in ("REJECTION_CLOSE", "FULL_CANDLE") for s in sigs)
    for s in sigs:                                                       # every FULL_CANDLE here is true momentum
        assert s["kind"] == "REJECTION_CLOSE" or abs(s["c"] - s["o"]) / (s["h"] - s["l"]) >= 0.70
    by = {(s["ts"], s["side"]): s for s in sigs if s["tf"] == "H1"}
    # arrow 3: Nov 20 03:00 UTC buying pin (81% lower wick, 6% body) at the marked 3,514.796 -> BUY
    a3 = by[(utc("2026-11-20T03:00"), "BUY")]
    assert a3["zone_top"] == 3514.796 and a3["sl_clamped"] and a3["risk_usd"] == 17.0 and a3["sl_structural_usd"] > 17
    # arrow candle 19:00 (84% body) is momentum -> SELL, shown but NOT tradeable (RR 0.58 to the next zone)
    a19 = by[(utc("2026-11-19T19:00"), "SELL")]
    assert a19["kind"] == "FULL_CANDLE" and a19["entry"] == 3666.87 and a19["sl"] == 3682.28
    assert a19["tradeable"] is False and a19["counts"] is False
    assert a19["extra"] is True and a19["rr_warning"].startswith("RR 0.") and a19["tp1"] and a19["tp2"]   # shown, not blocked
    # real 20:00 bar (body 54.7%: neither pin nor momentum) is still no scan signal — plain close stays blocked
    assert not any(s["ts"] == utc("2026-11-19T20:00") and s["tf"] == "H1" for s in sigs)


def test_v521_lower_tf_selling_pin_at_3672_is_a_sell_and_hour_groups_to_one():
    t0 = utc("2026-11-19T17:00")
    lead = [Candle(t0 + i * 300, 3666.0, 3667.0, 3665.0, 3666.0) for i in range(40)]
    pin1 = Candle(t0 + 40 * 300, 3665.5, 3672.9, 3665.0, 3666.0)            # 5m selling pin tagging 3,672.568
    pin2 = Candle(t0 + 41 * 300, 3665.8, 3672.7, 3665.2, 3665.9)            # another one in the same hour
    sigs = scan_level_signals({TF.M5: lead + [pin1, pin2]}, {TF.M5: 4.0}, [], [{"tf": "H1", "price": 3672.568}],
                              pin2.ts + 600)
    assert [(s["side"], s["tf"], s["ts"]) for s in sigs] == [("SELL", "M5", pin1.ts)]   # one per level/side/hour


@needs_bars
def test_window_is_today_plus_yesterday_utc():
    now = utc("2026-11-20T23:30")
    assert window_start(now) == utc("2026-11-19T00:00")
    assert any(s["ts"] == utc("2026-11-19T17:00") for s in engine_signals(now))           # yesterday's pin still on screen
    assert all(s["close_ts"] >= utc("2026-11-20T00:00") for s in engine_signals(utc("2026-11-21T00:30")))


@needs_bars
def test_counts_is_one_tradeable_signal_per_whole_utc_day_and_stays_put():
    a, b = engine_signals(utc("2026-11-20T12:30")), engine_signals(utc("2026-11-20T18:13"))
    for sigs in (a, b):
        for day in {s["close_ts"] // 86400 for s in sigs}:
            counting = [s for s in sigs if s["close_ts"] // 86400 == day and s["counts"]]
            assert len(counting) <= 1 and all(s["tradeable"] for s in counting)
    ids = lambda sigs: {s["id"] for s in sigs if s["counts"]}
    assert ids(a) == ids(b)                                                    # the counting trade does not move


def test_clamped_signal_with_structural_rr_under_2_does_not_take_the_counts_slot():
    t0 = utc("2026-11-18T00:00")
    lead = [Candle(t0 + i * H, 3600.0, 3603.0, 3597.0, 3600.0) for i in range(40)]
    big = Candle(t0 + 40 * H, 3551.36, 3556.36, 3515.78, 3548.78)               # stop clamped to $17, RR below 2
    ok = Candle(t0 + 41 * H, 3538.0, 3540.0, 3530.0, 3539.0)                    # clean buy, stop within $17
    sigs = scan_level_signals({TF.H1: lead + [big, ok]}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": 3532.107}],
                              ok.ts + 2 * H)
    by = {s["ts"]: s for s in sigs}
    assert by[big.ts]["sl_clamped"] and by[big.ts]["risk_usd"] == 17.0      # clamped to $17
    # v5.24.1: eligibility uses the STRUCTURAL RR (wick needs ~$34, projected TP1 is 2R of the clamped $17 = ~1R of that),
    # so the clamp cannot inflate RR into the day's COUNTS slot: shown as `extra`, the clean buy takes the slot.
    assert by[big.ts]["tradeable"] is False and by[big.ts]["counts"] is False and by[big.ts]["class"] == "extra"
    assert by[big.ts]["rr_structural"] < 2 <= by[big.ts]["rr1"] and "Structural RR" in by[big.ts]["rr_warning"]
    assert by[ok.ts]["tradeable"] is True and by[ok.ts]["counts"] is True
