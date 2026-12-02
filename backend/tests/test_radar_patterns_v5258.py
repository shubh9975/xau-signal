"""v5.25.8 early radar upgrade (display only): every qualifying forming pattern per timeframe, the "testing peak 2 / bottom 2" watch, and W1.
`patterns.detect` / `potential` and `_potential_by_tf` are unchanged; the gate and every signal are untouched."""
from types import SimpleNamespace

import pytest

from app.engine import radar_patterns as RP
from app.engine import strategy_engine as SE
from app.engine.entities import Candle, Pivot, TF
from app.engine.params import DEFAULT_PARAMS as P, ENGINE_TFS
from app.engine.pattern_view import PATTERN_TFS
from app.engine.patterns import candidates, potential
from app.models import schemas as S
from tests.speed_data import END, server_depth

ALL = ["W1", "D1", "H4", "H1", "M30", "M15", "M5"]
T0 = 1_790_000_000 // 604800 * 604800


def path(tf, points, step=4.0, wick=0.5):
    """Closed bars walking straight from one waypoint to the next."""
    out, px = [], points[0]
    for target in points[1:]:
        n = max(1, round(abs(target - px) / step))
        d = (target - px) / n
        for _ in range(n):
            o, px = px, px + d
            out.append(Candle(T0 + len(out) * tf.seconds, o, max(o, px) + wick, min(o, px) - wick, px))
    return out


def analysed(tf, points, **kw):
    a = SE.StrategyEngine().analyze_tf(tf, path(tf, points, **kw))
    return a.candles, a.structure.pivots, a.atr


def rows_for(tf, points, price=None, **kw):
    cs, piv, atr = analysed(tf, points, **kw)
    return RP.timeframe_rows(cs, tf, piv, atr, cs[-1].c if price is None else price, P), atr


def kinds(rows):
    return sorted((r["name"], r["stage"]) for r in rows)


# one peak at 3650, a 30 $ pullback, and price climbing back towards it
BASE = [3600, 3560, 3600, 3575, 3650, 3620]
TESTING_TOP = BASE + [3649]
TESTING_BOTTOM = [7200 - x for x in TESTING_TOP]


# ------------------------------------------------------------------ 1. every qualifying forming pattern is listed
def _case_15m():
    """The shape reported on real 15m bars (27 Nov 10:45 UTC): a forming double bottom, a potential head & shoulders AND a potential double
    top at once. Swings: L 3639, H 3665, L 3654, H 3679.6, L 3668.8, H 3684.9 (head), L 3668.9, then back up to 3680."""
    way = [3660, 3639.2, 3665.0, 3654.2, 3679.6, 3668.8, 3684.9, 3668.9, 3680.1]
    cs, marks = [], []
    px = way[0]
    for target in way[1:]:
        d = (target - px) / 4
        for _ in range(4):
            o, px = px, px + d
            cs.append(Candle(T0 + len(cs) * 900, o, max(o, px), min(o, px), px))
        marks.append((len(cs) - 1, target))
    piv = []
    for k, (i, price) in enumerate(marks[:-1]):
        c = cs[i]
        piv.append(Pivot(i, c.ts, "L" if k % 2 == 0 else "H", price, c.body_bottom if k % 2 == 0 else c.body_top))
    return cs, piv, 7.9


def test_the_double_top_hidden_behind_head_and_shoulders_is_now_listed():
    cs, piv, atr = _case_15m()
    assert [p.type for p in potential(cs, TF.M15, piv, atr, [], P)] == ["HEAD_SHOULDERS"]          # detector unchanged: it stops here
    got = kinds(RP.timeframe_rows(cs, TF.M15, piv, atr, 3660.0, P))
    assert ("Double Top", "POTENTIAL") in got and ("Head & Shoulders", "POTENTIAL") in got and ("Double Bottom", "FORMING") in got
    old = SE.StrategyEngine(P)._potential_by_tf({TF.M15: SimpleNamespace(candles=cs, atr=atr, structure=SimpleNamespace(pivots=piv))}, {})
    assert [r["type"] for r in old["M15"]] == ["HEAD_SHOULDERS"]                                    # the old view did hide it


def _invariant(cs, tf, piv, atr, price):
    rows = RP.timeframe_rows(cs, tf, piv, atr, price, P)
    listed = {(r["type"], tuple(r["swing_ts"])) for r in rows}
    replaced = {(r["type"], r["swing_ts"][0]) for r in rows if r["stage"] == "TESTING"}
    want = [pt for _, _, pt, _ in candidates(cs, tf, piv, atr, P) if pt is not None and pt.status == "FORMING"]
    for pv in (piv, piv[-2:]):
        want += potential(cs, tf, pv, atr, [], P)
    for pt in want:
        key = (pt.type, tuple(pt.pivot_ts))
        assert key in listed or (pt.status == "POTENTIAL" and (pt.type, pt.pivot_ts[0]) in replaced), (tf, key, pt.status)
    assert len(listed) == len(rows)                                                                 # never the same swings twice
    return len(want)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_nothing_that_qualifies_is_ever_missing_walking_through_history(seed):
    data, seen = server_depth(seed), 0
    for tf in (TF.M5, TF.M15, TF.H4, TF.W1):
        full = data[tf][-500:]
        for n in range(len(full) - 120, len(full) + 1, 3):
            a = SE.StrategyEngine().analyze_tf(tf, full[:n])
            seen += _invariant(a.candles, tf, a.structure.pivots, a.atr, a.candles[-1].c)
    assert seen > 20


# ------------------------------------------------------------------ 2. testing peak 2 / bottom 2
@pytest.mark.parametrize("tf", [TF.H4, TF.M15, TF.M5, TF.M30, TF.H1, TF.D1, TF.W1])
def test_testing_peak_2_and_bottom_2_on_every_timeframe(tf):
    for points, name, bias, peak, keys in ((TESTING_TOP, "DOUBLE_TOP", "BEARISH", 3650.5, "top"),
                                           (TESTING_BOTTOM, "DOUBLE_BOTTOM", "BULLISH", 3549.5, "bottom")):
        rows, atr = rows_for(tf, points)
        (r,) = [r for r in rows if r["stage"] == "TESTING"]
        assert (r["type"], r["bias"], r["tf"]) == (name, bias, tf.value)
        assert r["extremes"][f"{keys}1"] == peak and abs(r["extremes"][f"{keys}2"] - peak) <= 0.5 * atr + 1
        assert r["peak_zone"] == sorted(r["extremes"].values())
        assert r["needs_close"].split()[2] == ("below" if bias == "BEARISH" else "above")
        trough = 3620 if bias == "BEARISH" else 3580
        assert abs(r["neckline"] - trough) < 5                                                      # the intervening swing, body edge
        assert [x for x in rows if x["type"] == name] == [r]                                        # replaces the potential row


def test_testing_needs_price_within_half_an_atr():
    cs, piv, atr = analysed(TF.H4, TESTING_TOP)
    peak = 3650.5
    run = lambda price: RP.testing_watch(cs, TF.H4, piv, atr, price, True, P)
    assert run(peak - 0.49 * atr) and run(peak + 0.49 * atr)
    assert run(peak - 0.51 * atr) is None and run(peak + 0.51 * atr) is None


def test_peak_2_so_far_includes_the_live_price_of_the_forming_bar():
    for points, bearish, key, live in ((TESTING_TOP, True, "top2", 3651.5), (TESTING_BOTTOM, False, "bottom2", 3548.5)):
        cs, piv, atr = analysed(TF.D1, points)
        pt = RP.testing_watch(cs, TF.D1, piv, atr, live, bearish, P)                 # price beyond every closed bar since the swing
        assert pt.key_prices[key] == live
        (row,) = [r for r in RP.timeframe_rows(cs, TF.D1, piv, atr, live, P) if r["stage"] == "TESTING"]
        assert live in row["peak_zone"] and row["invalidation"] == live


def test_testing_needs_one_atr_of_depth_between():
    cs, piv, atr = analysed(TF.H4, TESTING_TOP)
    assert RP.testing_watch(cs, TF.H4, piv, atr, 3649.0, True, P)
    shallow = P.__class__(**{**{f: getattr(P, f) for f in P.__dataclass_fields__}, "pattern_neck_depth_atr": 100.0})
    assert RP.testing_watch(cs, TF.H4, piv, atr, 3649.0, True, shallow) is None


def test_a_level_price_already_closed_through_is_not_a_retest():
    rows, atr = rows_for(TF.H4, BASE[:-1] + [3620, 3668, 3640, 3649], price=3649.0)
    assert not any(r["stage"] == "TESTING" and r["extremes"].get("top1") == 3650.5 for r in rows)


def test_the_nearest_prior_swing_high_is_used_and_only_one_per_direction():
    # two earlier highs (3650 and 3640); price between them, nearer the 3640 one
    way = [3600, 3560, 3600, 3575, 3650, 3612, 3640, 3610, 3641]
    cs, piv, atr = analysed(TF.H1, way)
    for price, want in ((3641.0, 3640.5), (3649.5, 3650.5)):
        pt = RP.testing_watch(cs, TF.H1, piv, atr, price, True, P)
        assert pt and round(pt.key_prices["top1"], 2) == want
        rows = RP.timeframe_rows(cs, TF.H1, piv, atr, price, P)
        assert sum(r["stage"] == "TESTING" and r["type"] == "DOUBLE_TOP" for r in rows) <= 1


def test_once_peak_2_is_confirmed_the_testing_entry_becomes_the_forming_double_top():
    before, _ = rows_for(TF.H4, TESTING_TOP)
    assert ("Double Top", "TESTING") in kinds(before)
    after, atr = rows_for(TF.H4, TESTING_TOP + [3632])                       # price turns away: the second high is now a confirmed swing
    tops = [r for r in after if r["type"] == "DOUBLE_TOP"]
    assert [r["stage"] for r in tops] == ["FORMING"] and sorted(tops[0]["extremes"].values()) == [3649.5, 3650.5]
    again, _ = rows_for(TF.H4, TESTING_TOP + [3632, 3648])                   # a third approach: no second entry for the same swings
    assert [r["stage"] for r in again if r["type"] == "DOUBLE_TOP" and 3650.5 in r["extremes"].values()] == ["FORMING"]


# ------------------------------------------------------------------ 3. W1, display only
def test_w1_is_listed_forming_testing_and_broken():
    assert [t.value for t in RP.RADAR_TFS] == ALL and TF.W1 not in PATTERN_TFS
    assert ("Double Top", "TESTING") in kinds(rows_for(TF.W1, TESTING_TOP)[0])
    assert ("Double Top", "FORMING") in kinds(rows_for(TF.W1, TESTING_TOP + [3632])[0])
    assert ("Double Top", "CONFIRMED") in kinds(rows_for(TF.W1, TESTING_TOP + [3605])[0])
    assert not any(r["stage"] == "CONFIRMED" for r in rows_for(TF.H4, TESTING_TOP + [3605])[0])      # M5..D1: the Patterns panel has those


def _engine_outputs(data, now, price):
    e = SE.StrategyEngine()
    res = e.run_all(data, price, now)
    for r in res.values():
        r.timings_ms = {}
    return e, repr((e.tf_patterns, e.gate_patterns, e.patterns_by_tf, e.potential_by_tf, e.level_signals, e.live_signals, e.channels,
                    e.channel_signals, e.sweep_signals, e.sweeps, e.pools, e.pending, e.tf_radar, res))


def test_the_engine_publishes_all_seven_timeframes_and_nothing_else_changes(monkeypatch):
    data = server_depth(1)
    data[TF.W1] = path(TF.W1, TESTING_TOP + [3632])
    assert set(data) == set(ENGINE_TFS)
    e, with_radar = _engine_outputs(data, END + 1, data[TF.M5][-1].c)
    assert list(e.radar_patterns) == ALL and e.radar_patterns["W1"]
    assert "W1" not in e.patterns_by_tf and all(p.tf is not TF.W1 for p in (*e.tf_patterns, *e.gate_patterns))
    monkeypatch.setattr(SE, "build_radar_patterns", lambda *a, **k: {})
    off, without = _engine_outputs(data, END + 1, data[TF.M5][-1].c)
    assert off.radar_patterns == {} and without == with_radar


def test_a_failing_radar_build_is_logged_and_breaks_nothing(monkeypatch, caplog):
    import logging
    monkeypatch.setattr(SE, "build_radar_patterns", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    data = server_depth(1)
    with caplog.at_level(logging.ERROR, logger="engine"):
        e, _ = _engine_outputs(data, END + 1, data[TF.M5][-1].c)
    assert e.radar_patterns == {} and e.pending and any("early radar pattern list failed" in r.message for r in caplog.records)


def test_the_snapshot_schema_and_runner_carry_the_field():
    import inspect
    from app.workers import engine_runner
    assert S.SignalSnapshot.model_fields["radar_patterns"].default_factory is dict
    assert "snap.radar_patterns = dict(self.engine.radar_patterns)" in inspect.getsource(engine_runner.EngineRunner)
