"""Regression tests for the Step 1 code-review findings (F1–F6). Each failed on the pre-review code."""
import asyncio
import time

import pytest

from app.config import Settings
from app.core.cache import Store
from app.data.adapters.base import FatalAdapterError, HistorySource
from app.engine.confirmation import find_confirmations, rejection_wick
from app.engine.entities import (Candle, CandleRead, Control, Pivot, SetupState, Side, TF, Touch, TradePlan,
                                 Trigger, Zone, ZoneRole, ZoneState)
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.params import MODES, EngineParams
from app.engine.persist import export_book, import_book
from app.engine.strategy_engine import StrategyEngine, _Candidate
from app.engine.zones import body_wick_bounds
from app.workers.engine_runner import EngineRunner

ZONE = Zone("H4-z", TF.H4, 4005.0, 4000.0, ZoneState.VALID,
            [Touch(0, 0, "above"), Touch(5, 1, "above"), Touch(9, 2, "above")], 0, 0, 0, 9, role=ZoneRole.SUPPORT)
T0 = 1_795_000_000


def _cand(entry=4011.0, sl=3999.0, tp1=4040.0, tp2=4050.0) -> _Candidate:
    conf = Candle(T0, 4004, 4012, 4003.9, entry)
    rd = CandleRead(90, 10, 5, 80, 15, Control.BUY, False)
    trig = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, conf, 0, rd, 0.9, rejection=Candle(T0 - 900, 4003, 4004, 4000.2, 4003.8))
    plan = TradePlan(Side.BUY, entry, 4002.5, sl, tp1, tp2, 2.4, 3.2, False, "just beyond the rejection wick")
    return _Candidate(Side.BUY, ZONE, ZONE, trig, plan, None, SetupState.ACTIVE, None, 0.0, {}, 70.0, ZONE)


class _TA:                                     # minimal stand-in for a TFAnalysis
    def __init__(self, candles):
        self.candles = candles


def bars(prices, start=T0 + 900, step=900, wiggle=1.0):
    return [Candle(start + i * step, p, p + wiggle, p - wiggle, p) for i, p in enumerate(prices)]


# ---------------------------------------------------------------- F1: open trades are tracked to resolution
def test_f1_trade_is_tracked_far_beyond_the_trigger_lookback():
    e, cfg = StrategyEngine(), MODES["intraday"]
    cand = _cand()
    e._book_step(cfg, cand, _TA([]), T0 + 900)                        # trade opens
    path = [4015.0] * 40 + [4030.0] * 20 + [4051.0]                   # 60 bars (15 h) later → TP2
    shown = None
    for i in range(1, len(path) + 1):
        shown = e._book_step(cfg, None, _TA(bars(path[:i])), T0 + 900 * (i + 1))
        assert shown is not None, f"trade dropped after {i} bars"     # old engine dropped it after 6 bars
    assert shown.state is SetupState.TP2_HIT
    assert e.closed_trades[-1].status is SetupState.TP2_HIT and e.closed_trades[-1].exit_price == 4050.0


def test_f1_tp1_then_stop_and_invalidation_and_no_reopen():
    e, cfg = StrategyEngine(), MODES["intraday"]
    e._book_step(cfg, _cand(), _TA([]), T0 + 900)
    st = e._book_step(cfg, None, _TA(bars([4015, 4041, 4020, 3998])), T0 + 5 * 900)   # TP1 then SL
    assert st.state is SetupState.TP1_HIT and "after TP1" in st.reject
    # resolved trade is shown for a few bars, then cleared and never re-opened from the same trigger
    later = T0 + 5 * 900 + P.resolved_hold_bars * 900
    assert e._book_step(cfg, _cand(), _TA(bars([4015, 4041, 4020, 3998])), later) is None
    assert "intraday:%d" % T0 in e.closed_ids["intraday"]

    e2 = StrategyEngine(EngineParams(invalidate_on_close_inside=True))            # toggle ON: early exit
    e2._book_step(cfg, _cand(), _TA([]), T0 + 900)
    st2 = e2._book_step(cfg, None, _TA(bars([4015, 4003])), T0 + 3 * 900)          # closes back inside the zone
    assert st2.state is SetupState.INVALIDATED

    e3 = StrategyEngine()                                                          # default OFF: stop manages it
    assert P.invalidate_on_close_inside is False
    e3._book_step(cfg, _cand(), _TA([]), T0 + 900)
    assert e3._book_step(cfg, None, _TA(bars([4015, 4003])), T0 + 3 * 900).state is SetupState.ACTIVE
    assert e3._book_step(cfg, None, _TA(bars([4015, 4003, 3998])), T0 + 4 * 900).state is SetupState.STOPPED


def test_f1_book_survives_a_restart_as_json():
    e, cfg = StrategyEngine(), MODES["intraday"]
    e._book_step(cfg, _cand(), _TA([]), T0 + 900)
    e._book_step(cfg, None, _TA(bars([4015, 4041])), T0 + 3 * 900)                 # TP1 reached
    import json
    blob = json.loads(json.dumps(export_book(e)))                                   # through JSON, like Redis
    e2 = StrategyEngine()
    assert import_book(e2, blob) == 1
    st = e2._book_step(cfg, None, _TA(bars([4015, 4041, 4051])), T0 + 4 * 900)
    assert st.state is SetupState.TP2_HIT                                           # continued where it left off
    assert import_book(StrategyEngine(), {"v": 1, "book": [{"garbage": 1}]}) == 0   # corrupt data ignored


def test_f7_expiry_after_tp1_keeps_the_win_and_is_labelled_exp_in_backtest():
    from backtest.runner import _record
    hold = int(P.trade_max_hold_hours * 3600)
    e, cfg = StrategyEngine(), MODES["intraday"]
    e._book_step(cfg, _cand(), _TA([]), T0 + 900)
    e._book_step(cfg, None, _TA(bars([4015, 4041, 4030])), T0 + 4 * 900)           # TP1, then drifts
    st = e._book_step(cfg, None, _TA(bars([4015, 4041, 4030])), T0 + 900 + hold + 1)
    assert st.state is SetupState.TP1_HIT and "TP1 kept" in st.reject              # was INVALIDATED (F7)
    assert _record(e.closed_trades[-1], 0).outcome == "TP1"

    e2 = StrategyEngine()                                                          # no TP1: plain expiry
    e2._book_step(cfg, _cand(), _TA([]), T0 + 900)
    e2._book_step(cfg, None, _TA(bars([4015, 4020])), T0 + 900 + hold + 1)
    t = e2.closed_trades[-1]
    assert t.status is SetupState.INVALIDATED and t.exit_reason == "expired"
    assert _record(t, 0).outcome == "EXP"                                          # not counted as early exit
    import json
    e3 = StrategyEngine()
    import_book(e3, json.loads(json.dumps(export_book(e2))))
    assert all(x.exit_reason == "expired" for x in e3.book.values())


# ---------------------------------------------------------------- F3: rejection must come from the right side
def test_f3_buy_rejection_must_test_the_zone_from_above():
    z = Zone("z", TF.M30, 4005.0, 4000.0, ZoneState.VALID, [], 0, 0, 0, 0)
    from_below = Candle(0, 3999.0, 4001.0, 3990.0, 4000.5)       # opened under the zone, rallied into it
    from_above = Candle(0, 4004.0, 4005.0, 4000.0, 4005.0)       # opened above, dipped in, closed green
    assert rejection_wick(from_below, z, Side.BUY, 0.6) is None
    assert rejection_wick(from_above, z, Side.BUY, 0.6) == 80.0
    sell_from_above = Candle(0, 4006.0, 4015.0, 4004.0, 4005.0)  # opened ABOVE a resistance zone
    assert rejection_wick(sell_from_above, z, Side.SELL, 0.6) is None
    # an engulfing breakout from below is not a support bounce either
    cs = [Candle(0, 3990, 3992, 3985, 3986), Candle(900, 3995.0, 3996.0, 3989.0, 3990.0),
          Candle(1800, 3989.5, 4012.0, 3989.0, 4011.0)]
    assert find_confirmations(cs, TF.M15, z, Side.BUY, 4.0) == []


# ---------------------------------------------------------------- F4: zones never mix highs and lows
def test_f4_support_bounds_from_lows_only():
    """Support uses the lows' wicks and body bottoms only (old code mixed in highs' wicks)."""
    piv = [Pivot(0, 0, "L", 4000.0, 4004.0), Pivot(10, 1, "L", 4001.0, 4003.0), Pivot(20, 2, "L", 3999.5, 4005.0)]
    top, bottom = body_wick_bounds(piv)
    assert bottom == 3999.5 and top == pytest.approx(4004.0)


# ---------------------------------------------------------------- F5: history falls back across providers
class _Dead(HistorySource):
    name = "dead_oanda"

    async def fetch(self, tf, bars):
        raise FatalAdapterError("401 token revoked")


class _Ok(HistorySource):
    name = "backup"

    async def fetch(self, tf, bars):
        return [Candle(1_700_000_000 + i * tf.seconds, 1, 2, 0.5, 1.5) for i in range(50)]


async def test_f5_bootstrap_uses_next_history_provider(monkeypatch):
    r = EngineRunner(Settings(feeds=["mock"]), Store(""))
    monkeypatch.setattr(r, "_build_histories", lambda: [_Dead(), _Ok()])
    await asyncio.wait_for(r.bootstrap(), 5)                  # old code: retried the dead provider forever
    assert r.ready and r.history.name == "backup"


# ---------------------------------------------------------------- F6: a bar closing mid-run is not deferred
async def test_f6_engine_reruns_immediately_when_a_bar_closes_mid_run(monkeypatch):
    r = EngineRunner(Settings(feeds=["mock"]), Store(""))
    r.ready = True
    runs = []

    async def slow_once():
        runs.append(time.monotonic())
        await asyncio.sleep(0.05)

    monkeypatch.setattr(r, "_run_once", slow_once)
    first = asyncio.create_task(r.run_engine())
    await asyncio.sleep(0.01)
    await r.run_engine()                                      # bar closes while the first run is busy
    await first
    assert len(runs) == 2 and runs[1] - runs[0] < 0.2         # old code: waited for the next 5 s refresh


def test_early_exit_toggle_reaches_the_live_engine_from_env():
    off = EngineRunner(Settings(feeds=["mock"]), Store(""))
    on = EngineRunner(Settings(feeds=["mock"], invalidate_on_close_inside=True), Store(""))
    assert off.engine.p.invalidate_on_close_inside is False
    assert on.engine.p.invalidate_on_close_inside is True


def test_s4_history_outage_is_visible_not_stuck_on_starting():
    class Down(HistorySource):
        name = "down"
        async def fetch(self, tf, n):
            from app.data.adapters.base import AdapterError
            raise AdapterError("network: 403")

    async def run():
        s = Settings(_env_file=None, feeds=["mock"])
        st = Store("")
        r = EngineRunner(s, st)
        r._build_histories = lambda: [Down()]
        t = asyncio.create_task(r.bootstrap())
        await asyncio.sleep(0.2)
        t.cancel()
        return await st.get_json("feed:status")

    feed = asyncio.run(run())
    assert feed["status"] == "STALE" and "cannot be reached" in feed["message"]     # v5.9 wording: says what to check
    assert "403" not in feed["message"]                         # provider error details stay in the logs
