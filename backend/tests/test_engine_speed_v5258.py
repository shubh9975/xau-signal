"""v5.25.8 engine speed (performance only, no rule change), on bars at the SERVER's history depth (tests/speed_data.py).

1. `detect_sweeps` skips swings too old to be active before `_one` / the equal-pivot grouping.
2. Pending levels are cached per timeframe until that timeframe's closed bars differ; the live-price filter runs every pass.
3. Wall-clock budgets so a history-scaling cost cannot come back unnoticed.

The budgets are test limits, NOT the panel's 50 ms warning line (unchanged). They sit well above what the fixed code takes and well below
what the unfixed code takes (Apple M3 Pro: new-minute 22-28 ms fixed / 266-271 ms unfixed; new M5 bar 60-75 / 310-316 ms)."""
import statistics
import time
from dataclasses import replace

import pytest

from app.engine import strategy_engine as SE
from app.engine import sweeps as SW
from app.engine.entities import Candle, TF
from app.engine.zones import ZONE_TFS, pending_levels, zone_pivots
from tests.speed_data import DEPTH, END, server_depth, walk

T0 = END + 1
ORDINARY_MS, NEW_MINUTE_MS, NEW_BAR_MS = 25.0, 100.0, 190.0
STALE_SKIP_OFF = lambda *a: False                                                       # = the behaviour before the fix


@pytest.fixture(scope="module")
def data():
    return server_depth(seed=2)


def _price(data):
    return data[TF.M5][-1].c


def _pass_ms(e, data, now, price):
    t = time.perf_counter()
    e.run_all(data, price, now)
    return (time.perf_counter() - t) * 1000


def _warm(data):
    e = SE.StrategyEngine()
    e.run_all(data, _price(data), T0)
    return e


def _ordinary(e, data, n=9):
    return statistics.median(_pass_ms(e, data, T0 + 1 + i, _price(data)) for i in range(n))


def _new_minute(e, data, n=7, start=1):
    return statistics.median(_pass_ms(e, data, T0 + 60 * (start + i), _price(data)) for i in range(n))


def _new_bar(e, data, n=7):
    less = {**data, TF.M5: data[TF.M5][:-1]}                                            # the M5 set changes on every pass
    return statistics.median(_pass_ms(e, data if i % 2 else less, T0 + 60 * (40 + i), _price(data)) for i in range(n))


# ------------------------------------------------------------------ 3. server-depth benchmark
def test_the_benchmark_bars_are_at_server_depth(data):
    assert {tf: len(v) for tf, v in data.items()} == DEPTH and DEPTH[TF.H1] >= 4999
    e = _warm(data)
    assert e.pending and e.sweeps and e.pools                                           # the timed paths really do work


def test_ordinary_pass_is_within_budget(data):
    assert _ordinary(_warm(data), data) < ORDINARY_MS


def test_new_minute_pass_is_within_budget(data):
    assert _new_minute(_warm(data), data) < NEW_MINUTE_MS


def test_new_m5_bar_pass_is_within_budget(data):
    assert _new_bar(_warm(data), data) < NEW_BAR_MS


# ------------------------------------------------------------------ mutation checks: switching a fix off changes the timing path
def test_without_the_stale_swing_skip_the_new_minute_pass_is_much_slower(data, monkeypatch):
    e = _warm(data)
    fast = _new_minute(e, data)
    monkeypatch.setattr(SW, "_too_old", STALE_SKIP_OFF)
    slow = _new_minute(e, data, start=20)
    assert slow > 3 * fast and slow > NEW_MINUTE_MS


def test_without_the_pending_cache_the_ordinary_pass_is_much_slower(data, monkeypatch):
    e = _warm(data)
    fast = _ordinary(e, data)
    monkeypatch.setattr(SE.StrategyEngine, "_pending_for", _uncached)
    assert _ordinary(e, data) > 1.8 * fast


def test_stale_swings_never_reach_the_sweep_rule_or_the_equal_pivot_check(data, monkeypatch):
    seen, orig = [], SW._one

    def spy(cs, tf, pi, high, atr, p):
        seen.append(SW._too_old(len(cs), pi, tf, p))
        return orig(cs, tf, pi, high, atr, p)
    monkeypatch.setattr(SW, "_one", spy)
    cs = data[TF.H1]
    SW.detect_sweeps(cs, TF.H1, 11.0, T0)
    assert seen and not any(seen)
    seen.clear()
    SW.detect_sweeps(cs, TF.H1, 11.0, T0, include_inactive=True)                        # audit view: every swing, as before
    assert any(seen)


# ------------------------------------------------------------------ 1. parity: same active sweeps with and without the skip
@pytest.mark.parametrize("tf", [TF.M1, TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1])
def test_the_skip_changes_no_active_sweep(tf, monkeypatch):
    cs = walk(tf, 900, seed=5)
    atr = SE.reference_atr(SE.atr_series(cs, 14))
    cuts = range(300, len(cs) + 1, 25)
    run = lambda: [SW.detect_sweeps(cs[:k], tf, atr, cs[k - 1].ts + tf.seconds) for k in cuts]
    fixed = run()
    monkeypatch.setattr(SW, "_too_old", STALE_SKIP_OFF)
    assert run() == fixed and any(fixed)                                                # not vacuous: sweeps do occur


def test_the_boundary_age_is_never_skipped_while_it_could_still_be_active():
    p = SW.DEFAULT_SWEEP
    for tf in (TF.M1, TF.M5, TF.H1, TF.W1):
        limit = p.lookback + p.confirm_bars + p.expiry(tf)
        assert not SW._too_old(10_000, 9_999 - limit, tf, p) and SW._too_old(10_000, 9_998 - limit, tf, p)
        latest_confirm = p.lookback + p.confirm_bars - 1                                # furthest a confirm can sit from its swing
        assert limit - latest_confirm > p.expiry(tf)                                    # at the first skipped distance: already expired


# ------------------------------------------------------------------ 2. pending-level cache
def _uncached(self, tf, a):
    return pending_levels(a.candles, tf, a.atrs, zone_pivots(a.candles, a.atrs, tf, self.p, a.structure.pivots), self.p)


def _reference(data, price, monkeypatch):
    """The pending list a fresh engine with NO cache produces."""
    with monkeypatch.context() as m:
        m.setattr(SE.StrategyEngine, "_pending_for", _uncached)
        e = SE.StrategyEngine()
        e.run_all(data, price, T0)
        return e.pending


def _count(monkeypatch):
    calls, orig = [], SE.pending_levels

    def spy(candles, tf, *a, **k):
        calls.append(tf)
        return orig(candles, tf, *a, **k)
    monkeypatch.setattr(SE, "pending_levels", spy)
    return calls


def _append(data, tf, close):
    last = data[tf][-1]
    bar = Candle(last.ts + tf.seconds, last.c, max(last.c, close) + 1, min(last.c, close) - 1, close)
    return {**data, tf: [*data[tf][1:], bar]}


def test_nothing_is_recomputed_until_a_timeframe_gets_new_bars(data, monkeypatch):
    e = _warm(data)
    calls = _count(monkeypatch)
    for i in range(5):
        e.run_all(data, _price(data) + 7 * i, T0 + 60 * i)                              # price and minute move, bars do not
    e.run_all({tf: list(v) for tf, v in data.items()}, _price(data), T0 + 600)          # new list objects, same bars
    assert calls == []
    e.run_all(_append(data, TF.H4, data[TF.H4][-1].c + 2), _price(data), T0 + 700)
    assert calls == [TF.H4]


def test_a_new_h1_bar_recomputes_h1_only_although_every_analysis_is_rebuilt(data, monkeypatch):
    e = _warm(data)
    before = {tf: e._cache[tf] for tf in ZONE_TFS}
    calls = _count(monkeypatch)
    e.run_all(_append(data, TF.H1, data[TF.H1][-1].c + 2), _price(data), T0 + 60)
    assert all(e._cache[tf] is not before[tf] for tf in ZONE_TFS) and calls == [TF.H1]


def test_a_corrected_earlier_bar_is_picked_up_with_the_next_analysis(data, monkeypatch):
    e = _warm(data)
    calls = _count(monkeypatch)
    cs = list(data[TF.H4])
    cs[-40] = replace(cs[-40], h=cs[-40].h + 30)                                        # a reconcile fixes an old H4 wick
    e.run_all({**_append(data, TF.H1, data[TF.H1][-1].c), TF.H4: cs}, _price(data), T0 + 60)
    assert set(calls) == {TF.H1, TF.H4}


def test_the_live_price_filter_stays_fresh_mid_bar(data, monkeypatch):
    e = _warm(data)
    seen = set()
    for move in (0.0, -80.0, -25.0, 25.0, 80.0, 0.0):                                   # the price crosses levels inside one bar
        price = _price(data) + move
        e.run_all(data, price, T0 + 5)
        assert e.pending == _reference(data, price, monkeypatch)
        seen.add(tuple((lv["tf"], lv["bottom"]) for lv in e.pending))
    assert len(seen) > 2


def test_a_level_consumed_by_a_close_through_leaves_the_list(data, monkeypatch):
    e = _warm(data)
    tf = next(t for t in (TF.H1, TF.H4, TF.D1, TF.W1) if e._pend_cache[t][2])          # whichever timeframe has one
    lv = e._pend_cache[tf][2][0]
    through = lv["bottom"] - 60 if lv["kind"] == "SUPPORT" else lv["top"] + 60
    broken = _append(data, tf, through)
    e.run_all(broken, through, T0 + 60)
    assert lv["touch_ts"] not in [x["touch_ts"] for x in e._pend_cache[tf][2] if x["kind"] == lv["kind"]]
    assert e.pending == _reference(broken, through, monkeypatch)


def test_cached_levels_cannot_be_changed_through_the_published_list(data):
    e = _warm(data)
    e.pending[0]["bottom"] = -1.0
    e.run_all(data, _price(data), T0 + 5)
    assert all(lv["bottom"] > 0 for lv in e.pending)
