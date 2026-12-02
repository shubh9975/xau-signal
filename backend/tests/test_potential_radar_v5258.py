"""Early radar: the detector's existing POTENTIAL stage (last leg still in progress) on M5..D1. Display only, never a gate or a signal."""
from types import SimpleNamespace

from app.engine import strategy_engine as SE
from app.engine.entities import Pattern, Side, TF
from app.engine.params import DEFAULT_PARAMS as P, ENGINE_TFS
from app.engine.pattern_view import PATTERN_TFS, build_potential_rows
from app.engine.patterns import potential
from app.models import schemas as S
from tests.test_pattern_display import ATR, O, _bars, _pv
from tests.test_sweeps_v525 import bars, bearish_rows, now_after

TFS = ["D1", "H4", "H1", "M30", "M15", "M5"]


def _analysis():
    cs = _bars([100, 110, 120, 130, 120, 110, 100, 110, 120, 128])
    piv = [_pv(3, 3 * 3600, "H", 131, 130), _pv(6, 6 * 3600, "L", 99, 100)]
    return SimpleNamespace(candles=cs, atr=ATR, structure=SimpleNamespace(pivots=piv))


def test_runs_on_m5_to_d1_never_w1_with_the_detectors_own_values():
    out = SE.StrategyEngine(P)._potential_by_tf({tf: _analysis() for tf in (*ENGINE_TFS, TF.M1)}, {})
    assert list(out) == TFS and [t.value for t in PATTERN_TFS] == TFS                 # no W1
    a = _analysis()
    for tf in PATTERN_TFS:
        (row,) = out[tf.value]
        (pt,) = potential(a.candles, tf, a.structure.pivots, ATR, [], P)
        assert (row["status"], row["name"], row["bias"], row["tf"]) == ("POTENTIAL", "Double Top", "BEARISH", tf.value)
        assert row["neckline"] == 99 + O == pt.neckline
        assert row["invalidation"] == max(pt.key_prices.values()) and row["needs_close"] == pt.needs_close and row["atr"] == ATR


def test_a_kind_already_forming_or_confirmed_on_that_timeframe_is_not_repeated():
    eng = SE.StrategyEngine(P)
    eng.tf_patterns = [Pattern("DOUBLE_TOP", TF.H1, Side.SELL, "FORMING", {"top1": 1.0, "top2": 1.0}, [1, 2], 1.0)]
    out = eng._potential_by_tf({tf: _analysis() for tf in PATTERN_TFS}, {})
    assert out["H1"] == [] and all(len(out[v]) == 1 for v in TFS if v != "H1")


def test_rows_ignore_other_statuses_and_w1():
    mk = lambda status, tf: Pattern("DOUBLE_TOP", tf, Side.SELL, status, {"top1": 3650.0, "top2": 3651.0}, [1, 2], 3600.0)
    out = build_potential_rows([mk("FORMING", TF.H1), mk("CONFIRMED", TF.H1), mk("FALSE", TF.H1), mk("POTENTIAL", TF.W1)])
    assert all(rows == [] for rows in out.values()) and "W1" not in out


def _modes(res):
    for r in res.values():
        r.timings_ms = {}                                    # wall-clock timings differ between runs
    return res


def _run(eng):
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    res = eng.run_all(data, 3629.0, max(now_after(tf, cs) for tf, cs in data.items()))
    return (eng.tf_patterns, eng.gate_patterns, eng.patterns_by_tf, eng.level_signals, eng.live_signals, eng.channel_signals,
            eng.sweep_signals, eng.tf_radar, _modes(res))


def test_the_radar_rows_change_nothing_else(monkeypatch):
    row = {"status": "POTENTIAL", "tf": "H1"}
    monkeypatch.setattr(SE.StrategyEngine, "_potential_by_tf", lambda self, *a: {})
    without = _run(SE.StrategyEngine())
    monkeypatch.setattr(SE.StrategyEngine, "_potential_by_tf", lambda self, *a: {"H1": [row]})
    eng = SE.StrategyEngine()
    assert repr(_run(eng)) == repr(without) and eng.potential_by_tf == {"H1": [row]}


def test_a_failure_is_logged_and_does_not_break_the_pass(monkeypatch, caplog):
    import logging
    monkeypatch.setattr(SE.StrategyEngine, "_potential_by_tf", lambda self, *a: (_ for _ in ()).throw(RuntimeError("boom")))
    eng = SE.StrategyEngine()
    with caplog.at_level(logging.ERROR, logger="engine"):
        _run(eng)
    assert eng.potential_by_tf == {} and eng.sweeps
    assert any("potential pattern scan failed" in r.message for r in caplog.records)


def test_the_snapshot_schema_and_runner_carry_the_field():
    import inspect
    from app.workers import engine_runner
    assert S.SignalSnapshot.model_fields["potential_patterns"].default_factory is dict
    assert "snap.potential_patterns = dict(self.engine.potential_by_tf)" in inspect.getsource(engine_runner.EngineRunner)
