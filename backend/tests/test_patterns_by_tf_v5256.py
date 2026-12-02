"""v5.25.6 `patterns_by_tf`: every FORMING / CONFIRMED pattern per timeframe (M15..D1) for the UI, display only. `gating_active` is true only for a
CONFIRMED pattern that is currently the reason an opposing setup was demoted. The existing conflict gate behaves as before."""
from __future__ import annotations

import inspect

from app.engine.entities import Candle, Pattern, Side, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import CONFIRMED_HOLD_S, live_signals, scan_level_signals
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.pattern_view import PATTERN_TFS, build_patterns_by_tf
from app.engine.patterns import detect
from app.engine.strategy_engine import StrategyEngine
from tests.test_pattern_conflict_v5256 import (BUY_PIN, DT_CONFIRMED, H, H1_ATR, SUPPORT, T0, USER_DT, PA, PB, PC, C, h1_scan, live_ladder, pat)

NOW = 1_795_000_000
ZONES = [SUPPORT]


def zone3(top, bottom, tf=TF.H1, role=ZoneRole.SUPPORT, touches=3, state=ZoneState.VALID):
    return Zone(id=f"z-{tf.value}-{bottom}", tf=tf, top=top, bottom=bottom, state=state, touches=list(range(touches)), pokes=0,
                breaks=0, first_touch_ts=0, last_touch_idx=0, role=role)


def test_all_five_timeframes_are_always_present_even_when_empty():
    out = build_patterns_by_tf([], 3622.0, ZONES, [], [], NOW)
    assert list(out) == ["D1", "H4", "H1", "M30", "M15", "M5"] and all(v == [] for v in out.values())
    assert [t.value for t in PATTERN_TFS] == list(out)


def test_row_fields_for_forming_and_confirmed_and_only_those_two_statuses_are_shown():
    forming = pat("DOUBLE_TOP", TF.H1, 3620.565, "FORMING")
    forming.key_prices, forming.needs_close = {"top1": 3689.08, "top2": 3681.20}, "1h close below 3,620.06"
    confirmed = pat("HEAD_SHOULDERS", TF.M30, 3625.824)
    confirmed.key_prices = {"left": 3643.41, "head": 3681.2, "right": 3640.33}
    junk = [pat("DOUBLE_TOP", TF.H1, 3600.0, "FALSE"), pat("DOUBLE_TOP", TF.H1, 3601.0, "POTENTIAL"), pat("DOUBLE_TOP", TF.M5, 3602.0)]
    out = build_patterns_by_tf([forming, confirmed, *junk], 3622.26, ZONES, [], [], NOW)
    [f] = out["H1"]
    assert (f["tf"], f["name"], f["bias"], f["status"], f["neckline"]) == ("H1", "Double Top", "BEARISH", "FORMING", 3620.57)
    assert f["extremes"] == {"top1": 3689.08, "top2": 3681.2} and f["needs_close"] == "1h close below 3,620.06"
    assert f["distance_to_neckline"] == 1.7                                    # signed: price 3622.26 is $1.70 ABOVE the neckline
    assert f["gating_active"] is False and f["gating_signals"] == 0
    [c] = out["M30"]
    assert (c["name"], c["bias"], c["status"]) == ("Head & Shoulders", "BEARISH", "CONFIRMED") and c["distance_to_neckline"] == -3.56
    assert out["M15"] == [] and out["H4"] == [] and out["D1"] == []             # FALSE / POTENTIAL are not shown
    assert [r["neckline"] for r in out["M5"]] == [3602.0]                        # v5.25.8: M5 is listed too (it already gated)
    assert len([r for rows in out.values() for r in rows]) == 3


def test_bullish_bias_and_ordering_confirmed_first_then_nearest_to_price():
    rows = build_patterns_by_tf([pat("DOUBLE_BOTTOM", TF.H1, 3500.0, "FORMING"), pat("INV_HEAD_SHOULDERS", TF.H1, 3400.0),
                                 pat("DOUBLE_TOP", TF.H1, 3615.0, "FORMING")], 3622.0, ZONES, [], [], NOW)["H1"]
    assert [(r["status"], r["bias"], r["neckline"]) for r in rows] == [("CONFIRMED", "BULLISH", 3400.0), ("FORMING", "BEARISH", 3615.0),
                                                                        ("FORMING", "BULLISH", 3500.0)]


def test_near_zone_uses_the_gates_30_dollar_band_and_ignores_forming_or_retired_zones():
    near = build_patterns_by_tf([pat("DOUBLE_TOP", TF.H1, 3640.0)], 3622.0, ZONES, [], [], NOW)["H1"][0]["near_zone"]
    assert near["id"] == SUPPORT.id and near["tf"] == "H1" and near["bottom"] == 3601.008 and near["top"] == 3618.409 and near["distance"] == 21.59
    far = build_patterns_by_tf([pat("DOUBLE_TOP", TF.H1, 3660.0)], 3622.0, ZONES, [], [], NOW)["H1"][0]
    assert far["near_zone"] is None                                              # 41.59 away
    skip = [zone3(3618.409, 3601.008, touches=2), zone3(3618.409, 3601.008, state=ZoneState.RETIRED)]
    assert build_patterns_by_tf([pat("DOUBLE_TOP", TF.H1, 3640.0)], 3622.0, skip, [], [], NOW)["H1"][0]["near_zone"] is None


def test_gating_active_follows_the_live_card_and_recent_scan_signals_only():
    dt = pat("DOUBLE_TOP", TF.H1, 3640.0)
    [live] = live_ladder([dt])
    assert live["pattern_ref"] == {"type": "DOUBLE_TOP", "tf": "H1", "neckline": 3640.0}
    on = build_patterns_by_tf([dt], 3620.0, ZONES, [], [live], NOW)["H1"][0]
    assert on["status"] == "CONFIRMED" and on["gating_active"] is True and on["gating_signals"] == 1
    [free] = live_ladder(None)
    assert "pattern_ref" not in free
    assert build_patterns_by_tf([dt], 3620.0, ZONES, [], [free], NOW)["H1"][0]["gating_active"] is False   # nothing is gated
    [scan] = h1_scan([dt])
    assert scan["pattern_ref"] == {"type": "DOUBLE_TOP", "tf": "H1", "neckline": 3640.0}
    fresh = build_patterns_by_tf([dt], 3620.0, ZONES, [scan], [], scan["close_ts"] + 60)["H1"][0]
    assert fresh["gating_active"] is True
    old = build_patterns_by_tf([dt], 3620.0, ZONES, [scan], [], scan["close_ts"] + CONFIRMED_HOLD_S + 1)["H1"][0]
    assert old["gating_active"] is False                                          # the demoted setup is long gone
    other = build_patterns_by_tf([pat("DOUBLE_TOP", TF.H1, 3650.0)], 3620.0, ZONES, [scan], [live], NOW)["H1"][0]
    assert other["gating_active"] is False                                        # a different pattern is not the one that gated


def test_a_forming_pattern_never_gates_and_never_carries_gating_active():
    forming = pat("DOUBLE_TOP", TF.H1, 3640.0, "FORMING")
    [live] = live_ladder([forming])                                              # the gate takes CONFIRMED only
    assert live["tradeable"] is True and "pattern_ref" not in live
    [scan] = h1_scan([forming])
    assert scan["counts"] is True and "pattern_ref" not in scan
    assert build_patterns_by_tf([forming], 3620.0, ZONES, [scan], [live], NOW)["H1"][0]["gating_active"] is False


def test_the_users_h1_double_top_on_the_app_data_is_forming_not_gating():
    """The 24 Nov case: peaks 3,689.08 / 3,681.20; since v5.25.7 (M1) the neckline is the BODY bottom of the trough candle (wick low 3,620.56,
    open 3,640, close 3,630 -> 3,630.0), so a last H1 close of 3,631 is still above 3,629.50 = FORMING (the real app close of 3,622.26 would CONFIRM)."""
    cs = [C(0, 3600, 3640, 3598, 3630), C(1, 3630, 3689.08, 3625, 3680), C(2, 3680, 3685, 3650, 3655), C(3, 3655, 3660, 3635, 3640),
          C(4, 3640, 3645, 3620.56, 3630), C(5, 3630, 3650, 3624, 3645), C(6, 3645, 3670, 3640, 3668), C(7, 3668, 3681.2, 3660, 3670),
          C(8, 3670, 3672, 3640, 3645), C(9, 3645, 3648, 3622, 3633), C(10, 3633, 3636, 3621, 3631)]
    from app.engine.entities import Pivot
    a, b, c = Pivot(1, 1 * H, "H", 3689.08, 3680), Pivot(4, 4 * H, "L", 3620.56, 3630), Pivot(7, 7 * H, "H", 3681.2, 3670)
    [pt] = [x for x in detect(cs, TF.H1, [a, b, c], H1_ATR, [], P) if x.type == "DOUBLE_TOP"]
    assert pt.status == "FORMING" and pt.neckline == 3630.0 and pt.needs_close == "1h close below 3,629.50"
    row = build_patterns_by_tf([pt], 3631.0, ZONES, [], [], NOW)["H1"][0]
    assert (row["status"], row["bias"], row["neckline"], row["gating_active"], row["distance_to_neckline"]) == ("FORMING", "BEARISH", 3630.0, False, 1.0)
    confirmed = [x for x in detect(cs[:10] + [C(10, 3623, 3630, 3621, 3622.26)], TF.H1, [a, b, c], H1_ATR, [], P) if x.type == "DOUBLE_TOP"][0]
    assert confirmed.status == "CONFIRMED" and confirmed.neckline == 3630.0      # the real app close 3,622.26 is below 3,629.50
    assert row["extremes"] == {"top1": 3689.08, "top2": 3681.2}


def test_engine_run_populates_patterns_by_tf_with_all_timeframes_and_gate_patterns_are_its_confirmed_subset():
    from app.engine.params import ENGINE_TFS
    from tests.test_sweeps_v525 import bars, bearish_rows, now_after
    eng = StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    eng.run_all(data, 3629.0, max(now_after(tf, cs) for tf, cs in data.items()))
    assert list(eng.patterns_by_tf) == ["D1", "H4", "H1", "M30", "M15", "M5"]
    shown = [r for rows in eng.patterns_by_tf.values() for r in rows]
    assert all(r["status"] in ("FORMING", "CONFIRMED") and r["bias"] in ("BEARISH", "BULLISH") for r in shown)
    assert {(p.type, p.tf.value) for p in eng.gate_patterns} == {(r["type"], r["tf"]) for r in shown if r["status"] == "CONFIRMED"}
    assert all(p.status == "CONFIRMED" for p in eng.gate_patterns) and all(p.status in ("FORMING", "CONFIRMED") for p in eng.tf_patterns)


def test_a_failing_view_build_is_logged_and_does_not_break_the_pass(monkeypatch, caplog):
    import logging
    from app.engine import strategy_engine as se
    from app.engine.params import ENGINE_TFS
    from tests.test_sweeps_v525 import bars, bearish_rows, now_after
    monkeypatch.setattr(se, "build_patterns_by_tf", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    eng = se.StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    with caplog.at_level(logging.ERROR, logger="engine"):
        eng.run_all(data, 3629.0, max(now_after(tf, cs) for tf, cs in data.items()))
    assert eng.patterns_by_tf == {} and eng.sweeps
    assert any("patterns_by_tf build failed" in r.message and r.exc_info for r in caplog.records)


def test_the_snapshot_schema_and_the_runner_carry_patterns_by_tf():
    from app.models import schemas as S
    from app.workers import engine_runner
    assert "patterns_by_tf" in S.SignalSnapshot.model_fields
    assert S.SignalSnapshot.model_fields["patterns_by_tf"].default_factory is dict
    assert "snap.patterns_by_tf = dict(self.engine.patterns_by_tf)" in inspect.getsource(engine_runner.EngineRunner)


def test_the_existing_conflict_gate_is_unchanged_by_the_view():
    [s] = h1_scan([DT_CONFIRMED])
    assert s["counts"] is False and s["class"] == "extra" and s["shadow_only"] is True
    assert s["pattern_conflict"] == "pattern conflict: Double Top H1 confirmed, neckline 3,640.00"
