"""Display fields on pattern rows for the early radar: the timeframe's ATR and the detector's own invalidation level."""
from app.engine.entities import Pattern, Side, TF
from app.engine.pattern_view import build_patterns_by_tf, invalidation_level


def PT(type_, tf, side, keys, status="FORMING"):
    return Pattern(type_, tf, side, status, keys, [1, 2], 3600.0)


def test_invalidation_is_the_outer_peak_or_the_head():
    assert invalidation_level(PT("DOUBLE_TOP", TF.H1, Side.SELL, {"top1": 3650.0, "top2": 3655.0})) == 3655.0
    assert invalidation_level(PT("DOUBLE_BOTTOM", TF.H1, Side.BUY, {"bottom1": 3550.0, "bottom2": 3545.0})) == 3545.0
    assert invalidation_level(PT("HEAD_SHOULDERS", TF.H1, Side.SELL, {"left_shoulder": 3640.0, "head": 3670.0, "right_shoulder": 3642.0})) == 3670.0
    assert invalidation_level(PT("INV_HEAD_SHOULDERS", TF.H1, Side.BUY, {"left_shoulder": 3560.0, "head": 3530.0, "right_shoulder": 3558.0})) == 3530.0


def test_every_timeframe_row_carries_its_own_atr_and_forming_rows_are_listed():
    tfs = [TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1]
    atrs = {tf.value: float(i + 1) for i, tf in enumerate(tfs)}
    out = build_patterns_by_tf([PT("DOUBLE_TOP", tf, Side.SELL, {"top1": 3650.0, "top2": 3655.0}) for tf in tfs], 3600.0, [], [], [], 0, atrs)
    for tf in tfs:
        (row,) = out[tf.value]
        assert (row["status"], row["atr"], row["invalidation"], row["gating_active"]) == ("FORMING", atrs[tf.value], 3655.0, False)


def test_without_atrs_the_row_still_builds():
    out = build_patterns_by_tf([PT("DOUBLE_TOP", TF.M5, Side.SELL, {"top1": 3650.0, "top2": 3655.0})], 3600.0, [], [], [], 0)
    assert out["M5"][0]["atr"] == 0.0
