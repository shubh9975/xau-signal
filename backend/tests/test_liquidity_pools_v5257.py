"""v5.25.7 resting (un-swept) liquidity pools per timeframe: RESTING -> SWEPT, dropped on a structural break. Context only."""
import pytest

from app.engine.entities import Candle, TF
from app.engine.sweeps import POOL_TFS, SweepParams, detect_pools, detect_sweeps, scan_pools

T0 = 1_800_000_000 // 86400 * 86400
TFS = (TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1)
ATR = 4.0


def flat(i, tf, start=T0):
    return Candle(start + i * tf.seconds, 3640.0, 3641.0, 3639.0, 3640.0)


def spike(i, tf, top, start=T0):
    return Candle(start + i * tf.seconds, 3640.0, top, 3640.0, 3645.0 if top < 3662 else 3640.0)


def series(tf, spikes=((8, 3660.0),), n=26, extra=(), start=T0):
    """Flat range with swing highs (bar, top) rising $20+ above it, then optional extra bars appended."""
    tops = dict(spikes)
    cs = [spike(i, tf, tops[i], start) if i in tops else flat(i, tf, start) for i in range(n)]
    return cs + [Candle(start + (n + k) * tf.seconds, *row) for k, row in enumerate(extra)]


def now_after(cs, tf):
    return cs[-1].ts + tf.seconds + 1


def pools(cs, tf, swept=()):
    return detect_pools(cs, tf, ATR, now_after(cs, tf), set(swept))


@pytest.mark.parametrize("tf", TFS)
def test_untouched_swing_high_is_a_resting_pool_on_each_timeframe(tf):
    cs = series(tf)
    r = pools(cs, tf)
    assert len(r) == 1
    p = r[0]
    assert p["tf"] == tf.value and p["type"] == "high" and p["status"] == "RESTING" and p["level"] == 3660.0
    assert p["id"] == f"pool-high-{tf.value}-{cs[8].ts}" and p["pivot_ts"] == cs[8].ts and p["touches"] == 1
    assert p["side_liquidity"].startswith("buy-side") and p["distance"] == 20.0 and p["age_bars"] == 17
    assert p["role"] == "context" and p["counts"] is False and p["creates_trade"] is False and p["sweep_id"] is None


def test_resting_swing_low_is_sell_side_liquidity_below_price():
    tf = TF.M30
    cs = [Candle(T0 + i * tf.seconds, 3640.0, 3641.0, 3620.0 if i == 8 else 3639.0, 3640.0) for i in range(26)]
    cs[8] = Candle(cs[8].ts, 3640.0, 3640.5, 3620.0, 3635.0)
    r = pools(cs, tf)
    assert [(p["type"], p["level"], p["status"]) for p in r] == [("low", 3620.0, "RESTING")]
    assert r[0]["side_liquidity"].startswith("sell-side") and r[0]["distance"] == -20.0


def test_resting_becomes_swept_when_price_sweeps_it_then_is_no_longer_resting():
    tf = TF.M30
    before = series(tf)
    assert [p["status"] for p in pools(before, tf)] == ["RESTING"]                                   # untouched: visible as resting liquidity
    after = series(tf, extra=[(3640.0, 3661.2, 3640.0, 3657.0)])                                      # pokes $1.2 through 3660, closes back under
    sw = detect_sweeps(after, tf, ATR, now_after(after, tf))
    assert [s["type"] for s in sw] == ["bearish"] and sw[0]["level"] == 3660.0
    got = pools(after, tf, [s["id"] for s in sw])
    assert [(p["status"], p["sweep_id"], p["swept_ts"]) for p in got] == [("SWEPT", sw[0]["id"], after[-1].ts)]
    assert not [p for p in got if p["status"] == "RESTING"]                                           # a swept pool is never offered as resting
    assert got[0]["level"] == 3660.0 and got[0]["id"] == f"pool-high-{tf.value}-{after[8].ts}"        # same pool id before and after


def test_a_swept_pool_without_a_displayed_sweep_is_dropped_not_left_resting():
    tf = TF.H1
    after = series(tf, extra=[(3640.0, 3661.2, 3640.0, 3657.0)])
    assert pools(after, tf) == []                                                                     # swept, but the sweep is not in the active list


def test_acceptance_beyond_or_a_failed_breakout_breaks_the_pool_structurally():
    tf = TF.H1
    accepted = series(tf, extra=[(3640.0, 3664.0, 3640.0, 3662.5), (3662.5, 3665.0, 3661.0, 3663.0)])  # closes beyond and stays
    assert pools(accepted, tf) == []
    deep = series(tf, extra=[(3640.0, 3669.0, 3640.0, 3657.0)])                                        # $9 poke > 0.5 x ATR: a failed breakout
    sw = detect_sweeps(deep, tf, ATR, now_after(deep, tf))
    assert sw == [] and pools(deep, tf, []) == []


def test_an_unfinished_candle_never_changes_a_pool():
    tf = TF.M15
    cs = series(tf, extra=[(3640.0, 3664.0, 3640.0, 3662.5)])                                          # last bar closes beyond the high
    forming_now = cs[-1].ts + tf.seconds - 1
    assert [p["status"] for p in detect_pools(cs, tf, ATR, forming_now, set())] == ["RESTING"]         # not closed: ignored
    assert detect_pools(cs, tf, ATR, forming_now + 2, set()) == []                                     # closed: the pool is broken


def test_equal_highs_are_one_pool_with_a_touch_count_and_the_oldest_anchor():
    tf = TF.H4
    cs = series(tf, spikes=((8, 3660.0), (16, 3660.4)))
    r = pools(cs, tf)
    assert len(r) == 1 and r[0]["touches"] == 2 and r[0]["level"] == 3660.4 and r[0]["pivot_ts"] == cs[8].ts
    far = series(tf, spikes=((8, 3666.0), (16, 3660.0)))                                                # > 0.15 x ATR apart: two pools
    assert sorted(p["level"] for p in pools(far, tf)) == [3660.0, 3666.0]


def test_only_significant_swings_count():
    tf = TF.H1
    ripple = series(tf, spikes=((8, 3642.0),))                                                          # 3 above a 3639 floor < 1.0 x ATR(4)
    assert pools(ripple, tf) == []
    real = series(tf, spikes=((8, 3645.0),))                                                            # 6 >= 4
    assert [p["level"] for p in pools(real, tf)] == [3645.0]


def test_per_timeframe_cap_keeps_the_three_nearest_resting_highs():
    tf = TF.M30
    cs = series(tf, spikes=((8, 3670.0), (14, 3665.0), (20, 3660.0), (26, 3655.0), (32, 3650.0)), n=40)
    r = pools(cs, tf)
    assert [p["level"] for p in r] == [3650.0, 3655.0, 3660.0]                                          # nearest first, max 3
    assert len(detect_pools(cs, tf, ATR, now_after(cs, tf), set(), SweepParams(pool_max_per_side=5))) == 5


def test_stale_pools_beyond_the_lookback_are_dropped():
    tf = TF.H1
    cs = series(tf, n=260)
    assert pools(cs, tf) == []                                                                          # the swing is 251 bars old > 200


def test_scan_pools_runs_every_timeframe_independently_and_sorts_high_timeframe_first():
    by_tf = {tf: series(tf) for tf in TFS}
    now = max(now_after(by_tf[tf], tf) for tf in TFS)
    out = scan_pools(by_tf, {tf: ATR for tf in TFS}, [], now)
    assert [p["tf"] for p in out] == ["D1", "H4", "H1", "M30", "M15", "M5"] and all(p["status"] == "RESTING" for p in out)
    quiet = dict(by_tf)
    quiet[TF.M15] = [flat(i, TF.M15) for i in range(26)]                                                # no swing on M15 only
    assert "M15" not in {p["tf"] for p in scan_pools(quiet, {tf: ATR for tf in TFS}, [], now)}
    assert TF.M1 not in POOL_TFS and set(TFS) <= set(POOL_TFS)


def test_engine_snapshot_carries_pools_and_they_never_touch_signals(monkeypatch):
    import asyncio
    from app.data.adapters.mock import MockHistory, MockMarket
    from app.engine.params import ENGINE_TFS
    from app.engine.strategy_engine import StrategyEngine
    from app.models.schemas import SignalSnapshot
    h = MockHistory(MockMarket(seed=2), days=60, weekly_years=10)
    c = {tf: asyncio.run(h.fetch(tf, 500)) for tf in ENGINE_TFS}
    e = StrategyEngine()
    e.run_all(c, c[TF.M5][-1].c)
    assert isinstance(e.pools, list) and e.pools
    assert all(p["role"] == "context" and p["counts"] is False and p["creates_trade"] is False for p in e.pools)
    assert {p["status"] for p in e.pools} <= {"RESTING", "SWEPT"}
    ids_with = [s["id"] for s in e.level_signals]
    e2 = StrategyEngine()
    monkeypatch.setattr("app.engine.strategy_engine.scan_pools", lambda *a, **k: [])
    e2.run_all(c, c[TF.M5][-1].c)
    assert e2.pools == [] and [s["id"] for s in e2.level_signals] == ids_with                          # pools on / off: identical signals
    assert "liquidity_pools" in SignalSnapshot.model_fields


# ---- v5.25.7 review: every active sweep is returned; a bad first poke does not kill the pool; SWEPT pools are capped ----
def test_detect_sweeps_returns_every_active_sweep_not_just_the_newest():
    tf = TF.M5
    cs = [flat(i, tf) for i in range(31)]
    cs[8] = Candle(T0 + 8 * 300, 3640.0, 3660.0, 3639.0, 3640.0)          # swing high 3660, swept at bar 12
    cs[12] = Candle(T0 + 12 * 300, 3640.0, 3661.5, 3639.0, 3658.0)        # pokes $1.50, closes back
    cs[20] = Candle(T0 + 20 * 300, 3640.0, 3650.0, 3639.0, 3640.0)        # swing high 3650, swept at bar 24
    cs[24] = Candle(T0 + 24 * 300, 3640.0, 3651.5, 3639.0, 3648.0)        # pokes $1.50, closes back
    sw = detect_sweeps(cs, tf, 5.0, now_after(cs, tf))
    assert [(s["type"], s["level"]) for s in sw] == [("bearish", 3650.0), ("bearish", 3660.0)]   # newest first


def test_a_too_deep_first_poke_does_not_kill_a_later_valid_sweep():
    # swing high 3633 on a 3620 base: bar 38 pokes $5.00 (> 0.5 x ATR 5 = $2.50) and closes back below the level
    # in its own bar, bar 43 pokes $2.00 (in range) and closes back. The first poke used to kill the pivot
    # outright; only a poke bar that itself closes beyond the level consumes it (a $5 poke must not hide a
    # $2 sweep 5 bars later).
    tf = TF.M5
    cs = [Candle(T0 + i * 300, 3620.0, 3621.0, 3619.0, 3620.0) for i in range(50)]
    cs[10] = Candle(T0 + 10 * 300, 3620.0, 3633.0, 3619.0, 3620.0)
    cs[38] = Candle(T0 + 38 * 300, 3620.0, 3638.0, 3619.0, 3632.0)
    cs[43] = Candle(T0 + 43 * 300, 3620.0, 3635.0, 3619.0, 3632.5)
    sw = detect_sweeps(cs, tf, 5.0, now_after(cs, tf))
    assert len(sw) == 1 and sw[0]["level"] == 3633.0 and sw[0]["sweep_ts"] == cs[43].ts
    assert sw[0]["penetration"] == 2.0 and sw[0]["status"] == "active"


def test_swept_pools_are_capped_to_the_three_nearest_like_resting_ones():
    # four swing highs, each swept in turn (the earlier too-deep pokes are retried past, not fatal): the SWEPT
    # list keeps the 3 nearest (3645 / 3650 / 3655), the furthest (3660) is dropped instead of bypassing the cap.
    tf = TF.M30
    cs = [flat(i, tf) for i in range(40)]
    for bar, top in ((8, 3660.0), (12, 3655.0), (16, 3650.0), (20, 3645.0)):
        cs[bar] = Candle(T0 + bar * 1800, 3640.0, top, 3639.0, 3640.0)
    cs[24] = Candle(T0 + 24 * 1800, 3640.0, 3661.0, 3639.0, 3644.0)      # sweeps 3660 by $1.00, closes below every level
    cs[28] = Candle(T0 + 28 * 1800, 3640.0, 3656.0, 3639.0, 3644.0)      # sweeps 3655 by $1.00
    cs[32] = Candle(T0 + 32 * 1800, 3640.0, 3651.0, 3639.0, 3644.0)      # sweeps 3650 by $1.00
    cs[36] = Candle(T0 + 36 * 1800, 3640.0, 3646.0, 3639.0, 3644.0)      # sweeps 3645 by $1.00
    sw = detect_sweeps(cs, tf, ATR, now_after(cs, tf))
    assert [(s["type"], s["level"]) for s in sw] == [("bearish", 3645.0), ("bearish", 3650.0),
                                                    ("bearish", 3655.0), ("bearish", 3660.0)]
    got = pools(cs, tf, [s["id"] for s in sw])
    assert [p["level"] for p in got if p["status"] == "SWEPT"] == [3645.0, 3650.0, 3655.0]
