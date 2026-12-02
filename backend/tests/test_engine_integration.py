"""Engine end-to-end: performance budget, trade-plan invariants, no look-ahead, stop rules."""
import asyncio
import time

import pytest

from app.data.adapters.mock import MockHistory, MockMarket
from app.engine.candle_score import score
from app.engine.confluence import Calibrator
from app.engine.entities import Candle, Side, TF, Trigger, Zone, ZoneRole, ZoneState
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.params import ENGINE_TFS
from app.engine.risk import build_plan
from app.engine.strategy_engine import StrategyEngine
from backtest.calibrate import pav
from backtest.runner import run


@pytest.fixture(scope="module")
def m5():
    return asyncio.run(MockHistory(MockMarket(seed=7), days=45, end_ts=1_795_000_000).fetch(TF.M5, 10**7))


def test_full_run_under_50ms_all_seeds():
    for seed in (1, 2, 3):
        h = MockHistory(MockMarket(seed=seed), days=60, weekly_years=10)
        c = {tf: asyncio.run(h.fetch(tf, 500)) for tf in ENGINE_TFS}
        assert len(c[TF.W1]) >= 300                       # weekly shell present
        e = StrategyEngine()
        t = time.perf_counter()
        res = e.run_all(c, c[TF.M5][-1].c)
        assert (time.perf_counter() - t) * 1000 < 50, "cold run over budget"
        assert set(res) == {"scalp", "intraday", "swing"}
        for r in res.values():
            assert 0 <= r.bias_confidence <= 100
            assert r.why


def test_walk_forward_invariants(m5):
    rep = run(m5, warmup_days=35)
    assert rep["engine_ms_p99"] < 50
    assert rep["trades"], "no signal fired in 10 days of closed bars"
    per_day: dict[int, int] = {}
    for t in rep["trades"]:
        per_day[t["trigger_ts"] // 86400] = per_day.get(t["trigger_ts"] // 86400, 0) + 1
    assert max(per_day.values()) <= P.max_trades_per_day == 1                # 1 trade per UTC day, all modes
    for t in rep["trades"]:
        risk = abs(t["entry"] - t["sl"])
        assert P.sl_min_usd - 1e-6 <= risk <= P.sl_max_usd + 1e-6        # R5 / R1'
        assert t["rr_tp1"] >= P.min_rr_tp1 - 1e-9                          # R4
        if t["side"] == "BUY":
            assert t["sl"] < t["entry"] < t["tp1"] <= t["tp2"]
        else:
            assert t["sl"] > t["entry"] > t["tp1"] >= t["tp2"]
        if t["trigger_kind"] == "NECKLINE_RETEST":                          # E13: pattern neckline, no zone
            assert t["pattern"] in ("DOUBLE_TOP", "DOUBLE_BOTTOM", "HEAD_SHOULDERS", "INV_HEAD_SHOULDERS")
        else:
            assert t["zone_touches"] >= 3                                   # 3-touch zones only
            assert t["trigger_kind"] in ("REJECTION_CLOSE", "ENGULFING", "FULL_CANDLE")   # E7 / E1' / full


def test_no_lookahead_engine_is_deterministic(m5):
    """Same closed candles in → same answer out (C8; no hidden state, no future data)."""
    from app.data.candle_builder import resample
    past = m5[: len(m5) - 300]
    t_now = past[-1].ts + 300
    a = {tf: [c for c in (past if tf is TF.M5 else resample(past, tf))[-500:] if c.ts + tf.seconds <= t_now]
         for tf in ENGINE_TFS}
    r1 = StrategyEngine().run_all(a, past[-1].c, t_now)
    r2 = StrategyEngine().run_all({tf: list(cs) for tf, cs in a.items()}, past[-1].c, t_now)
    for m in r1:
        assert r1[m].state == r2[m].state and r1[m].why == r2[m].why


def test_stop_just_beyond_rejection_wick_and_limits():
    """R1': SL just beyond the rejection candle's wick; $10 floor; $15–17 flagged; > $17 skipped."""
    zone = Zone("z", TF.M30, top=4005.0, bottom=3985.0, state=ZoneState.VALID, touches=[], pokes=0,
                breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)   # a wide $20 zone
    tgt = Zone("t", TF.H4, top=4070.0, bottom=4065.0, state=ZoneState.VALID, touches=[], pokes=0,
               breaks=0, first_touch_ts=0, last_touch_idx=0)

    def plan_for(rej_low, conf_close):
        rej = Candle(0, rej_low + 9, rej_low + 10, rej_low, rej_low + 9.5)
        conf = Candle(900, rej_low + 9.5, conf_close + 0.5, rej_low + 9, conf_close)
        trig = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, conf, 10, score(conf), 0.9, rejection=rej)
        return build_plan(Side.BUY, trig, zone, [tgt], atr_trigger=3.0, spread=0.3)

    plan, why = plan_for(3995.0, 4008.0)                       # wick stop 3994.2 → risk $13.80
    assert plan is not None, why
    assert plan.sl == pytest.approx(3995.0 - 0.3 - 0.5)       # just beyond the wick, NOT below the zone
    assert plan.sl > zone.bottom
    # TP1 = the next opposing zone's near edge − spread (no R cap)
    assert plan.tp1 == pytest.approx(4064.7) and "TP1 capped" not in plan.sl_note
    from dataclasses import replace as _r
    from app.engine.params import DEFAULT_PARAMS as _P
    rej = Candle(0, 4004.0, 4005.0, 3995.0, 4004.5)
    conf = Candle(900, 4004.5, 4008.5, 4004.0, 4008.0)
    raw, _ = build_plan(Side.BUY, Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, conf, 10, score(conf), 0.9,
                                          rejection=rej), zone, [tgt], 3.0, 0.3, _r(_P, tp1_max_rr=4))
    assert raw.tp1 == pytest.approx(4008.0 + 4 * 13.8)         # optional cap still works when set

    wide, _ = plan_for(3992.0, 4008.0)                         # risk $16.80 → allowed, flagged
    assert wide is not None and "wide stop" in wide.sl_note
    over, why = plan_for(3991.0, 4008.0)                       # risk $17.80 → above the $17 cap → skipped
    assert over is None and "$17" in why

    tight, _ = plan_for(4001.0, 4008.0)                        # risk $7.80 → widened to the $10 floor
    assert tight is not None and tight.entry - tight.sl == pytest.approx(10.0)

    skip, why = plan_for(3986.0, 4008.0)                       # risk $22.80 → skipped
    assert skip is None and "$17" in why


def test_calibration_is_monotone():
    pts = pav([10, 20, 30, 40, 50, 60], [0, 100, 0, 100, 100, 100])
    ys = [y for _, y in pts]
    assert ys == sorted(ys)
    cal = Calibrator([(40, 30.0), (80, 70.0)])
    assert cal(60) == pytest.approx(50.0)
    assert cal(10) == 30.0 and cal(99) == 70.0
    assert not Calibrator().active
