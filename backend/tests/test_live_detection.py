"""Live detection: zones update candle by candle, the touch in progress, the 3rd-touch rule, alerts."""
import asyncio
import json
import time

import pytest

from app.config import Settings
from app.core.cache import Store
from app.engine.entities import (Candle, CandleRead, Control, ModeResult, SetupState, Side, StructureRead,
                                 TF, Touch, TradePlan, Trend, Trigger, Zone, ZoneRole, ZoneState)
from app.engine.strategy_engine import touch_number
from app.engine.structure import atr_series, read_structure
from app.engine.zones import mark_zones
from app.workers.engine_runner import CHANNEL, K_SIGNALS, EngineRunner
from tests.fixtures import path_candles, reference_chart_candles


def zones(cs, tf=TF.H4):
    st = read_structure(cs)
    return mark_zones(cs, tf, atr_series(cs), st.pivots)


def test_zone_appears_only_at_the_third_touch():
    """Replaying closed candles one by one: no zone with 1–2 touches; it appears VALID with 3 touches."""
    cs = path_candles([4060, 4000, 4050, 4001, 4055, 4000, 4060, 4040], 8)
    seen = []
    for n in range(30, len(cs) + 1):
        z = [z for z in zones(cs[:n]) if z.bottom - 3 <= 4000 <= z.top + 3]
        seen.append((len(z[0].touches), z[0].state.value) if z else (0, None))
    assert {s for _, s in seen} <= {None, "VALID"}                 # never a 2-touch "forming" zone
    assert seen[-1] == (3, "VALID") and seen[0] == (0, None)


def test_touch_in_progress_is_exposed_live():
    """With 3 touches marked, price sitting in the zone is reported as a live touch."""
    cs = path_candles([4060, 4000, 4050, 4001, 4055, 4000, 4060, 4000.5], 8)    # ends AT the zone
    z = [z for z in zones(cs) if z.bottom - 3 <= 4000 <= z.top + 3][0]
    assert len(z.touches) == 3 and z.state is ZoneState.VALID
    assert z.live_touch is not None and z.live_touch.from_side == "above"


def test_reference_chart_live_touch_keeps_latest_three():
    """Cut the reference chart while price sits on its last resistance touch: the zone already exists
    (3 earlier touches) and the touch in progress is reported live; the zone never lists more than 3."""
    full = reference_chart_candles(seed=1)
    res = [z for z in zones(full, TF.H1) if z.top > 4140][0]
    last = res.touches[-1].idx
    z = [z for z in zones(full[: last + 1], TF.H1) if z.top > 4130]
    assert z and len(z[0].touches) == 3 and z[0].live_touch is not None


def test_third_touch_rule_across_timeframes():
    h4 = Zone("z", TF.H4, 4005, 4000, ZoneState.FORMING,
              [Touch(0, 0, "above"), Touch(10, 14400 * 10, "above")], 0, 0, 0, 10)
    t2_close = 14400 * 10 + 14400
    assert touch_number(h4, t2_close - 900) == 2      # a 15m reaction INSIDE the 2nd touch's 4H bar
    assert touch_number(h4, t2_close) == 3            # a reaction after the 2nd touch closed = 3rd touch


# ---------------------------------------------------------------- alert broadcast
def _result(state: SetupState, ts: int) -> ModeResult:
    z = Zone("H1-x", TF.H1, 4005.0, 4000.0, ZoneState.VALID,
             [Touch(0, 0, "above"), Touch(5, 1, "above"), Touch(9, 2, "above")], 0, 0, 0, 9,
             role=ZoneRole.SUPPORT)
    rej = Candle(ts - 900, 4003, 4004, 4000.2, 4003.8)
    conf = Candle(ts, 4004, 4012, 4003.9, 4011)
    rd = CandleRead(90, 10, 5, 80, 15, Control.BUY, False)
    trig = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, conf, 99, rd, 0.9, rejection=rej, rejection_idx=98,
                   wick_pct=80.0, strong_wick=True, cross_tf=[{"tf": "M30", "ok": True, "checked": False, "note": "pending"}],
                   touch_n=4)
    plan = TradePlan(Side.BUY, 4011.0, 4002.5, 3999.2, 4040.0, 4050.0, 2.5, 3.3, False, "just beyond the rejection wick")
    st = StructureRead(Trend.UP, [], None, None, 5.0)
    return ModeResult("intraday", int(time.time()), 4011.0, "BULLISH", 70, st, [z], z, [], trig, plan, state,
                      70.0, 70, ["E7"], "test setup", rd)


async def test_alert_broadcast_new_then_update_without_duplicates(monkeypatch):
    s = Settings(feeds=["mock"], history_bars=120)
    store = Store("")
    runner = EngineRunner(s, store)
    runner.ready = True
    from app.engine.entities import TF as _TF
    runner.candles.seed(_TF.M5, [Candle(1_795_000_000 - 300 * i, 4000, 4001, 3999, 4000.5) for i in range(40, 0, -1)])
    ts = int(time.time()) - 900
    current = {"state": SetupState.ACTIVE}
    monkeypatch.setattr(runner.engine, "run_all", lambda *a, **k: {"intraday": _result(current["state"], ts)})

    got: list[dict] = []
    async def listen():
        async for raw in store.subscribe(CHANNEL):
            m = json.loads(raw)
            if m["type"] == "signal":
                got.append(m["data"])
    task = asyncio.create_task(listen())
    await asyncio.sleep(0)

    await runner.run_engine()
    await runner.run_engine()                                   # same setup again: must NOT re-alert
    current["state"] = SetupState.TP1_HIT
    await runner.run_engine()
    await asyncio.sleep(0.05)
    task.cancel()

    assert [(a["event"], a["status"]) for a in got] == [("NEW", "ACTIVE"), ("UPDATE", "TP1_HIT")]
    a = got[0]
    assert a["side"] == "BUY" and a["entry"] == 4011.0 and a["zone_touch_n"] == 4 and a["latency_ms"] >= 0
    recent = await store.get_json(K_SIGNALS)
    assert recent[0]["status"] == "TP1_HIT" and len(recent) == 1  # stored for reconnecting clients


def test_hub_sends_alerts_to_every_mode_but_snapshots_only_to_their_mode():
    from app.api.ws import Client, Hub

    class FakeWS:
        async def close(self, code=1000):
            pass

    hub = Hub(Store(""), max_per_ip=5)
    scalp, swing = Client(FakeWS(), "scalp"), Client(FakeWS(), "swing")
    hub.clients |= {scalp, swing}
    hub._dispatch(json.dumps({"type": "signal", "seq": 1, "ts": 0, "data": {"mode": "intraday"}}, separators=(",", ":")))
    hub._dispatch(json.dumps({"type": "snapshot", "seq": 2, "ts": 0, "data": {"mode": "swing"}}, separators=(",", ":")))
    assert scalp.q.qsize() == 1 and swing.q.qsize() == 2


def test_display_zones_never_duplicates_the_setup_zone():
    from app.engine.params import MODES
    from app.engine.strategy_engine import StrategyEngine
    z = Zone("H4-1", TF.H4, 4005.0, 4000.0, ZoneState.VALID, [], 0, 0, 0, 0)
    out = StrategyEngine()._display_zones(MODES["intraday"], {TF.H4: [z]}, 4010.0, 5.0, (z, z))
    assert [x.id for x in out] == ["H4-1"]
