"""v5.25.8: per-timeframe surfacing (display / payload only). Which timeframes the engine evaluates is unchanged and is
reported in snapshot.tf_coverage from the engine's own constants."""
from app.engine import strategy_engine as SE
from app.engine.channels import CHANNEL_TFS
from app.engine.entities import TF
from app.engine.level_signals import LADDER_TFS, SCAN_TFS
from app.engine.pattern_view import PATTERN_TFS, build_patterns_by_tf
from app.engine.params import DEFAULT_PARAMS as P
from app.models.schemas import SignalSnapshot
from tests.test_patterns_by_tf_v5256 import NOW, ZONES, pat

UP = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"]


def test_coverage_is_taken_from_the_engine_constants():
    assert SE.TF_COVERAGE["signals"] == ["M5", "M15", "M30", "H1"]
    assert set(SE.TF_COVERAGE["signals"]) == {t.value for t in SCAN_TFS} == {t.value for t in LADDER_TFS}
    assert SE.TF_COVERAGE["channels"] == UP == [t.value for t in CHANNEL_TFS]
    assert SE.TF_COVERAGE["patterns"] == ["M5", "M15", "M30", "H1", "H4", "D1"]     # no W1 pattern detection
    assert "tf_coverage" in SignalSnapshot.model_fields


def test_pattern_detection_runs_on_exactly_the_reported_timeframes_in_the_same_order(monkeypatch):
    seen = []
    monkeypatch.setattr(SE, "detect_patterns", lambda candles, tf, *a, **k: seen.append(tf) or [])
    a = type("A", (), {"candles": [], "structure": type("S", (), {"pivots": []})(), "atr": 1.0})()
    SE.StrategyEngine(P)._tf_patterns({tf: a for tf in TF}, {})
    assert seen == [TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1]                      # unchanged from before v5.25.8
    assert [t.value for t in reversed(PATTERN_TFS)] == SE.TF_COVERAGE["patterns"]


def test_every_detected_timeframe_reaches_the_payload_with_its_origin_timeframe():
    pats = [pat("DOUBLE_TOP", tf, 3600.0 + i) for i, tf in enumerate(PATTERN_TFS)]
    out = build_patterns_by_tf(pats, 3622.0, ZONES, [], [], NOW)
    for tf in SE.TF_COVERAGE["patterns"]:
        assert [r["tf"] for r in out[tf]] == [tf]
    assert "W1" not in out and "M1" not in out
