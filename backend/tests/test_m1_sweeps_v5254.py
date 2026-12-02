"""v5.25.4 M1 liquidity-sweep signals: SHADOW ONLY. (a) detection with the M1-only $0.25 floor on realistic M1 bars, (b) the on-demand
backfill trigger / cache refresh / credit guard, (c) a confirmed M1 sweep at a zone -> zone-anchored shadow signal, (d) Option A,
(e) the 12-minute staleness gate, (f) M5+ sweeps unchanged and context only."""
from __future__ import annotations

import asyncio
import logging
import random
from types import SimpleNamespace

import pytest

from app.data.m1_backfill import M1Backfill
from app.engine.entities import Candle, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import STALE_AFTER_S, gate_for_ingest, marked_zone
from app.engine.paper_tracker import PaperTracker
from app.engine.structure import atr_series, reference_atr
from app.engine.sweep_signals import build_sweep_signals
from app.engine.sweeps import SweepParams, detect_sweeps, scan_sweeps
from tests.test_pin_paper_v524 import sig as ledger_sig

M1 = 60
T0 = 1_800_000_000 // 3600 * 3600          # a UTC hour boundary
D = SweepParams()


def m1(i: int, o, h, l, c) -> Candle:
    return Candle(T0 + i * M1, float(o), float(h), float(l), float(c))


def sweep_rows(poke: float = 0.35, close: float = 3602.6) -> list[Candle]:
    """Quiet M1 base around 3600 (range ~$1.4), a $4 swing high at 3604.0, lower highs, then the sweep bar: pokes `poke` above 3604.0
    and closes back below it on the same bar."""
    rows = [m1(i, 3600.0, 3600.8, 3599.4, 3600.2) for i in range(40)]
    rows.append(m1(40, 3601.0, 3604.0, 3600.5, 3601.5))                      # 40: swing high 3604.0
    rows += [m1(41 + i, 3601.0, 3602.0, 3600.2, 3601.2) for i in range(7)]   # 41-47: lower highs
    rows.append(m1(48, 3602.5, 3604.0 + poke, 3602.0, close))                # 48: the sweep + confirm bar
    return rows


NOW = T0 + 49 * M1 + 5                                                       # 5 s after the sweep bar closed


def atr_of(rows: list[Candle]) -> float:
    return reference_atr(atr_series(rows))


def zone(top, bottom, role=ZoneRole.RESISTANCE, tf=TF.H1, touches=3) -> Zone:
    return Zone(id=f"z-{tf.value}-{bottom}", tf=tf, top=top, bottom=bottom, state=ZoneState.VALID, touches=list(range(touches)),
                pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0, role=role)


SUPPORT_FAR = zone(3540.0, 3536.0, ZoneRole.SUPPORT)          # TP: the next opposing zone below


def m1_sweeps(rows=None, now=NOW, atr=None):
    rows = rows or sweep_rows()
    return rows, detect_sweeps(rows, TF.M1, atr or atr_of(rows), now, D)


def build(rows, sweeps, zones, marked=(), now=NOW, atr=None):
    return build_sweep_signals(sweeps, rows, list(zones), list(marked), atr or atr_of(rows), now)


# ---- (a) detection with the M1-only floor -----------------------------------------------------------------------------------
def test_m1_atr_floor_and_tolerance_window_are_sane_on_realistic_bars():
    rng, px, rows = random.Random(11), 3600.0, []
    for i in range(120):                                       # a ~$0.5 per-minute Gaussian walk with wicks: gold-like M1 noise
        o = px
        px = o + rng.gauss(0, 0.5)
        rows.append(m1(i, o, max(o, px) + abs(rng.gauss(0, 0.35)), min(o, px) - abs(rng.gauss(0, 0.35)), px))
    atr = atr_of(rows)
    floor, tol = D.floor(atr, TF.M1), D.sweep_tol_atr * atr
    assert 0.5 < atr < 3.0                                      # measured M1 ATR is a dollar or two, not a cent and not $10
    assert floor == max(0.25, 0.1 * atr) == 0.25               # at this ATR the $0.25 minimum is the binding floor
    assert tol > floor and tol - floor >= 0.2                  # the accept window [floor, 0.5 ATR] is not empty or razor thin
    assert D.floor(atr, TF.M5) == max(0.5, 0.1 * atr)          # every other timeframe keeps $0.50


def test_floor_is_m1_only_and_atr_scaled():
    assert D.floor(2.0, TF.M1) == 0.25 and D.floor(2.0, TF.M5) == 0.5 and D.floor(2.0) == 0.5
    assert D.floor(8.0, TF.M1) == 0.8 and D.floor(8.0, TF.H1) == 0.8                 # 0.1 x ATR once ATR is large
    assert SweepParams.from_env().min_pen_usd_m1 == 0.25 and SweepParams.from_env().min_pen_usd == 0.5


def test_a_35_cent_poke_is_an_m1_sweep_but_not_an_m5_sweep():
    rows = sweep_rows(poke=0.35)
    atr = atr_of(rows)
    (sw,) = detect_sweeps(rows, TF.M1, atr, NOW, D)
    assert sw["type"] == "bearish" and sw["tf"] == "M1" and sw["level"] == 3604.0 and sw["penetration"] == 0.35
    assert sw["counts"] is False and sw["creates_trade"] is False and sw["role"] == "context"
    m5 = [Candle(T0 + i * 300, c.o, c.h, c.l, c.c) for i, c in enumerate(rows)]
    assert detect_sweeps(m5, TF.M5, atr, T0 + 49 * 300 + 5, D) == []                  # same shape, $0.50 floor: not a sweep


def test_a_20_cent_poke_is_below_even_the_m1_floor_and_a_deep_one_is_above_the_tolerance():
    assert detect_sweeps(sweep_rows(poke=0.20), TF.M1, atr_of(sweep_rows(0.20)), NOW, D) == []
    deep = sweep_rows(poke=2.5)
    assert detect_sweeps(deep, TF.M1, atr_of(deep), NOW, D) == []                      # > 0.5 ATR: a failed breakout, not a sweep


def test_m1_expiry_is_60_bars_one_hour():
    assert D.expiry(TF.M1) == 60 and D.expiry(TF.M5) == 36
    rows, (sw,) = m1_sweeps()
    assert sw["valid_until_ts"] == sw["confirm_ts"] + 60 * 60 and sw["expires_in_bars"] == 60


# ---- (b) on-demand backfill -------------------------------------------------------------------------------------------------
class Provider:
    def __init__(self, now: float, n: int = 120):
        self.calls, self.now, self.n = [], now, n

    async def fetch(self, tf, bars):
        self.calls.append((tf, bars))
        end = int(self.now // 60) * 60
        rows = [m1((end - T0) // 60 - k, 3600, 3601, 3599, 3600) for k in range(self.n, -1, -1)]   # includes a FORMING last bar
        return rows


def run(coro):
    return asyncio.run(coro)


def backfill(now, credits=lambda: None, **kw):
    prov = Provider(now)
    return prov, M1Backfill(prov.fetch, credits, **kw)


def test_backfill_does_not_fire_away_from_a_zone():
    prov, b = backfill(NOW)
    assert run(b.refresh(False, NOW)) == "not_at_zone" and prov.calls == [] and b.bars == []
    assert b.stats["skipped_not_at_zone"] == 1 and b.stats["calls"] == 0


def test_backfill_fires_at_a_zone_once_and_keeps_only_closed_real_bars():
    prov, b = backfill(NOW, bars=120)
    assert run(b.refresh(True, NOW)) == "fetched"
    assert prov.calls == [(TF.M1, 120)] and len(b.bars) == 120                      # ONE call, ~120 bars
    assert all(c.ts + 60 <= NOW for c in b.bars)                                     # the forming bar was dropped
    assert b.candles(NOW) == b.bars
    assert b.stats["calls"] == 1 and b.stats["bars_fetched"] == 120 and b.stats["newest_age_s"] is not None


def test_cache_refreshes_only_while_at_a_zone_and_the_newest_bar_is_older_than_5_minutes():
    prov, b = backfill(NOW)
    run(b.refresh(True, NOW))
    assert run(b.refresh(True, NOW + 120)) == "fresh" and len(prov.calls) == 1        # newest bar < 5 min old: no new call
    later = NOW + 600
    prov.now = later
    assert run(b.refresh(False, later)) == "not_at_zone" and len(prov.calls) == 1     # stale but price left the zone: no call
    assert run(b.refresh(True, later)) == "fetched" and len(prov.calls) == 2          # at a zone AND stale: refresh
    assert b.bars[-1].ts + 60 <= later


def test_credit_guard_skips_when_credits_do_not_cover_the_days_m5_closes(caplog):
    now = T0 + 3600 * 2                                                               # 2 h into the UTC day: ~264 M5 closes left
    bars_left = (86400 - now % 86400) / 300
    prov, b = backfill(now, credits=lambda: int(bars_left + 20) - 1, reserve=20)
    with caplog.at_level(logging.WARNING, logger="m1backfill"):
        assert run(b.refresh(True, now)) == "low_credits"
    assert prov.calls == [] and b.stats["skipped_low_credits"] == 1
    assert any("SKIPPED" in r.message and "never starves M5" in r.message for r in caplog.records)
    prov2, ok = backfill(now, credits=lambda: int(bars_left + 20) + 5, reserve=20)    # just enough headroom: allowed
    assert run(ok.refresh(True, now)) == "fetched" and len(prov2.calls) == 1
    prov3, nolimit = backfill(now, credits=lambda: None)                              # a plan with no daily budget
    assert run(nolimit.refresh(True, now)) == "fetched"


def test_backfill_respects_market_hours_in_flight_and_backs_off_after_an_error():
    prov, closed = backfill(NOW, market_open=lambda ts: False)
    assert run(closed.refresh(True, NOW)) == "market_closed" and prov.calls == []
    prov, busy = backfill(NOW)
    busy.in_flight = True
    assert run(busy.refresh(True, NOW)) == "in_flight" and prov.calls == []

    async def boom(tf, bars):
        raise RuntimeError("429")
    bad = M1Backfill(boom, lambda: None, retry_s=60)
    assert run(bad.refresh(True, NOW)) == "error" and bad.stats["errors"] == 1
    assert run(bad.refresh(True, NOW + 10)) == "backoff" and run(bad.refresh(True, NOW + 70)) == "error"


def test_an_old_cache_is_not_served_so_a_sweep_cannot_outlive_its_hour_on_a_stale_series():
    prov, b = backfill(NOW)
    run(b.refresh(True, NOW))
    assert b.candles(NOW + 3000) and b.candles(NOW + 3700) == []


def test_every_backfill_is_logged_with_bars_credits_age_and_the_first_one_with_the_m1_atr(caplog):
    prov, b = backfill(NOW, credits=lambda: 500)
    with caplog.at_level(logging.INFO, logger="m1backfill"):
        run(b.refresh(True, NOW))
    (rec,) = [r for r in caplog.records if "m1 backfill:" in r.message]
    assert "bars=120" in rec.message and "newest_bar_age_s=" in rec.message and "atr_m1=" in rec.message and "FIRST" in rec.message
    assert b.stats["atr"] is not None and b.atr == pytest.approx(b.stats["atr"], abs=1e-3)


def test_runner_hooks_at_zone_uses_the_ladder_and_m1_is_off_without_twelve_data():
    from app.config import Settings
    from app.workers.engine_runner import EngineRunner
    on = SimpleNamespace(engine=SimpleNamespace(live_signals=[{"at_zone_now": True}]))
    assert EngineRunner._at_zone(on) is True
    assert EngineRunner._at_zone(SimpleNamespace(engine=SimpleNamespace(live_signals=[{"at_zone_now": False}]))) is False
    assert EngineRunner._at_zone(SimpleNamespace(engine=SimpleNamespace(live_signals=[]))) is False
    mock = SimpleNamespace(history=object(), s=Settings(feeds=["mock"]))
    assert EngineRunner._build_m1(mock) is None                                       # mock / no REST history: no M1 backfill
    s = Settings()
    assert s.live_mid_polls == 1 and s.m1_backfill_bars == 120 and s.m1_backfill_stale_s == 300 and s.m1_backfill_reserve == 20


# ---- (c) the signal ---------------------------------------------------------------------------------------------------------
def test_confirmed_m1_sweep_at_a_1h_zone_builds_a_zone_anchored_shadow_signal():
    rows, sw = m1_sweeps()
    z = zone(3606.0, 3602.0)
    (s,) = build(rows, sw, [z, SUPPORT_FAR])
    assert (s["side"], s["tf"], s["trigger_type"], s["kind"]) == ("SELL", "M1", "sweep", "SWEEP")
    assert s["entry"] == 3602.6 == rows[-1].c                                          # the confirm-bar CLOSE
    assert s["sl"] != round(3604.35 + 0.8, 2)                                          # NOT the sweep's own extreme
    assert s["sl"] - s["entry"] == 10.0 and s["sl_clamped"] is True                    # zone far edge is $4.2 away -> the $10 floor
    assert 10.0 <= s["risk_usd"] <= 17.0 and s["rr1"] >= 2.0 and s["tp1"] < s["entry"]
    assert s["tp1"] == pytest.approx(SUPPORT_FAR.top + 0.3, abs=0.01)                  # TP = the next opposing zone
    assert (s["counts"], s["creates_trade"] if "creates_trade" in s else False, s["shadow_only"]) == (False, False, True)
    assert s["tradeable"] is True and s["class"] == "shadow" and s["zone_tf"] == "H1"
    assert s["sweep_context"]["id"] == sw[0]["id"] and s["id"] == f"SELL-M1-{rows[-1].ts}"


def test_the_zone_anchored_stop_follows_the_zone_far_edge_when_it_is_inside_the_band():
    rows, sw = m1_sweeps()
    z = zone(3614.0, 3602.0)                                                           # far edge 3614 + 0.8 buffer = $12.2 stop
    (s,) = build(rows, sw, [z, SUPPORT_FAR])
    assert s["sl"] == round(3614.0 + 0.8, 2) and s["risk_usd"] == 12.2 and s["sl_clamped"] is False


def test_it_lands_in_the_shadow_book_never_counts_and_never_consumes_the_daily_cap(tmp_path):
    rows, sw = m1_sweeps()
    (s,) = build(rows, sw, [zone(3606.0, 3602.0), SUPPORT_FAR])
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    day_ts = s["close_ts"]
    assert t.ingest(gate_for_ingest([s], day_ts + 30)) == 1
    assert {v["id"]: v["book"] for v in t.views()} == {s["id"]: "shadow"}
    assert t._counts_on_day(day_ts // 86400) == 0
    assert t.views()[0]["trigger_type"] == "sweep"
    t.ingest(gate_for_ingest([ledger_sig("PIN", day_ts + 60, tradeable=True)], day_ts + 90))   # the day's one COUNTS slot is still free
    assert {v["id"]: v["book"] for v in t.views()}["PIN"] == "counts"


def test_the_gate_never_offers_counts_to_a_shadow_only_signal_even_when_it_is_fresh():
    rows, sw = m1_sweeps()
    (s,) = build(rows, sw, [zone(3606.0, 3602.0), SUPPORT_FAR])
    (g,) = gate_for_ingest([{**s, "counts": True}], s["close_ts"] + 30)               # even if something set counts, it is cleared
    assert g["counts"] is False and "gate" not in g


@pytest.mark.parametrize("why,zones,marked", [
    ("support zone for a bearish sweep", [zone(3606.0, 3602.0, ZoneRole.SUPPORT), SUPPORT_FAR], []),
    ("a forming 2-touch zone", [zone(3606.0, 3602.0, touches=2), SUPPORT_FAR], []),
    ("a 30m zone, not a 1h zone", [zone(3606.0, 3602.0, tf=TF.M30), SUPPORT_FAR], []),
    ("level outside the band", [zone(3620.0, 3612.0), SUPPORT_FAR], []),
    ("RR below 2 (next opposing zone too close)", [zone(3606.0, 3602.0), zone(3590.0, 3586.0, ZoneRole.SUPPORT)], []),
])
def test_no_signal_unless_zone_role_band_touches_and_structural_rr_all_agree(why, zones, marked):
    rows, sw = m1_sweeps()
    assert sw and build(rows, sw, zones, marked) == [], why


def test_a_marked_level_works_and_a_forming_confirm_candle_never_does():
    rows, sw = m1_sweeps()
    (s,) = build(rows, sw, [SUPPORT_FAR], marked=[{"tf": "H1", "price": 3604.2}])
    assert s["source"] == "MARKED" and s["sl"] - s["entry"] == 10.0 and s["counts"] is False
    assert build(rows, sw, [zone(3606.0, 3602.0), SUPPORT_FAR], now=rows[-1].ts + 30) == []        # confirm bar not closed yet


def test_one_signal_per_level_side_and_utc_hour_the_earliest_close_wins():
    rows, (sw,) = m1_sweeps()
    later = {**sw, "id": "sweep-bearish-M1-later", "confirm_ts": rows[-2].ts, "sweep_ts": rows[-2].ts}
    out = build(rows, [sw, later], [zone(3606.0, 3602.0), SUPPORT_FAR])
    assert len(out) == 1 and out[0]["ts"] == rows[-2].ts                              # the earlier confirm bar


def test_only_m1_sweeps_ever_become_signals():
    rows, sw = m1_sweeps()
    as_m5 = [{**s, "tf": "M5"} for s in sw]
    assert build(rows, as_m5, [zone(3606.0, 3602.0), SUPPORT_FAR]) == []
    assert build(rows, [{**s, "status": "expired"} for s in sw], [zone(3606.0, 3602.0), SUPPORT_FAR]) == []


# ---- (d) Option A -----------------------------------------------------------------------------------------------------------
def test_a_clamped_m1_sweep_signal_goes_to_shadow_with_the_option_a_badge(tmp_path):
    rows, sw = m1_sweeps()
    tall = zone(3625.0, 3602.0)                                                        # far edge needs $23.2 > $17: clamped over the cap
    (s,) = build(rows, sw, [tall, SUPPORT_FAR])
    assert s["sl_clamped"] and s["sl_structural_usd"] > 17 and s["risk_usd"] == 17.0
    assert s["tradeable"] is False and s["extra"] is True and s["class"] == "extra" and s["counts"] is False
    assert s["rr_warning"] == s["blocked"] and "shadow only, never COUNTS" in s["rr_warning"]
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    assert t.ingest(gate_for_ingest([s], s["close_ts"] + 30)) == 1
    assert [v["book"] for v in t.views()] == ["shadow"] and t._counts_on_day(s["close_ts"] // 86400) == 0


# ---- (e) staleness gate -----------------------------------------------------------------------------------------------------
def test_m1_staleness_limit_is_12_closed_bars():
    assert STALE_AFTER_S["M1"] == 720 == 12 * 60


def test_an_old_m1_sweep_signal_is_gated_to_shadow_and_never_dropped(tmp_path):
    rows, sw = m1_sweeps()
    (s,) = build(rows, sw, [zone(3606.0, 3602.0), SUPPORT_FAR])
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    fresh = gate_for_ingest([s], s["close_ts"] + 720)[0]                               # exactly 12 min: still fresh
    stale = gate_for_ingest([s], s["close_ts"] + 721)[0]
    assert "gate" not in fresh and "stale" in stale["gate"] and "limit 0.2 h for M1" in stale["gate"]
    assert stale["counts"] is False and stale["tradeable"] is True and "stale" in stale["rr_warning"]
    assert t.ingest([stale]) == 1 and [v["book"] for v in t.views()] == ["shadow"]      # tracked, not dropped
    assert "stale" in t.views()[0]["rr_warning"]


def test_a_news_embargo_also_gates_an_m1_sweep_signal_to_shadow():
    rows, sw = m1_sweeps()
    (s,) = build(rows, sw, [zone(3606.0, 3602.0), SUPPORT_FAR])
    (g,) = gate_for_ingest([s], s["close_ts"] + 20, [(s["close_ts"] + 600, "HIGH")])
    assert "news embargo" in g["gate"] and g["counts"] is False


# ---- (f) M5+ sweeps unchanged / engine wiring -------------------------------------------------------------------------------
def test_m5_and_higher_sweeps_stay_context_only_and_carry_no_signal_fields():
    from tests.test_sweeps_v525 import ALL_TFS, ATR, bars, bearish_rows, now_after
    data = {tf: bars(tf, bearish_rows()) for tf in ALL_TFS}
    now = max(now_after(tf, cs) for tf, cs in data.items())
    out = scan_sweeps(data, {tf: ATR for tf in ALL_TFS}, [], [], now)
    assert len(out) == 7 and {s["tf"] for s in out} == {t.value for t in ALL_TFS}
    for s in out:
        assert (s["counts"], s["creates_trade"], s["role"]) == (False, False, "context")
        assert "shadow_only" not in s and "trigger_type" not in s and "entry" not in s and "sl" not in s
    assert build_sweep_signals(out, data[TF.M5], [zone(3640.0, 3631.0), SUPPORT_FAR], [], ATR, now) == []   # none of them is M1
    assert D.floor(ATR, TF.M5) == 0.5 and D.expiry(TF.M5) == 36                        # unchanged tables


def test_engine_builds_m1_sweeps_and_shadow_signals_without_touching_pin_signals_or_counts(monkeypatch):
    from app.engine import strategy_engine as se
    from app.engine.params import ENGINE_TFS
    from tests.test_sweeps_v525 import bars, bearish_rows, now_after
    rows = sweep_rows()
    eng = se.StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    now = max(NOW, max(now_after(tf, cs) for tf, cs in data.items()))
    base = se.StrategyEngine()
    base.run_all(dict(data), 3629.0, now)                                              # no M1 at all
    assert base.sweep_signals == [] and not any(w["tf"] == "M1" for w in base.sweeps)
    with_m1 = {**data, TF.M1: [c for c in rows]}
    eng.run_all(with_m1, 3602.6, now)
    assert [w["tf"] for w in eng.sweeps if w["tf"] != "M1"] == [w["tf"] for w in base.sweeps]    # M5+ sweeps unchanged
    assert [s["id"] for s in eng.level_signals] == [s["id"] for s in base.level_signals]          # pin signals unchanged
    assert not any(s.get("counts") and s.get("trigger_type") == "sweep" for s in eng.level_signals + eng.sweep_signals)
    assert all(s["counts"] is False and s["shadow_only"] for s in eng.sweep_signals)


def test_a_failing_m1_signal_build_is_logged_and_changes_nothing_else(monkeypatch, caplog):
    from app.engine import strategy_engine as se
    from app.engine.params import ENGINE_TFS
    from tests.test_sweeps_v525 import bars, bearish_rows, now_after
    monkeypatch.setattr(se, "build_sweep_signals", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    eng = se.StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    data[TF.M1] = sweep_rows()
    with caplog.at_level(logging.ERROR, logger="engine"):
        eng.run_all(data, 3629.0, max(NOW, max(now_after(tf, cs) for tf, cs in data.items() if tf is not TF.M1)))
    assert eng.sweep_signals == [] and eng.sweeps
    assert any("M1 sweep signal build failed" in r.message for r in caplog.records)
