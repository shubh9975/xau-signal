"""v5.25 liquidity sweeps: detection on every timeframe, acceptance / unfinished / expiry rules, zone confluence,
and strict non-interference with COUNTS, the 1/day cap, SL/RR rules and zone-rejection signals."""
from __future__ import annotations

import pytest

from app.engine.entities import Candle, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import scan_level_signals
from app.engine.sweeps import SweepParams, SWEEP_TFS, annotate_signals, detect_sweeps, scan_sweeps

BASE = 1_700_006_400            # multiple of 604800 -> aligned bar opens on every timeframe incl. W1
ATR = 5.0
ALL_TFS = [TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1]


def bars(tf: TF, rows: list[tuple]) -> list[Candle]:
    return [Candle(BASE + i * tf.seconds, *map(float, r)) for i, r in enumerate(rows)]


def now_after(tf: TF, cs: list[Candle]) -> int:
    return cs[-1].ts + tf.seconds


def flip(rows: list[tuple]) -> list[tuple]:
    """Mirror a bearish scenario into a bullish one around 3600."""
    return [(7200 - o, 7200 - l, 7200 - h, 7200 - c) for o, h, l, c in rows]


def bearish_rows(sweep_close: float = 3629.0, next_close: float | None = None, sweep_high: float = 3635.0,
                 tail: int = 0, tail_close: float = 3622.0) -> list[tuple]:
    rows = [(3600, 3602, 3598, 3601)] * 30                       # quiet base
    rows.append((3610, 3633, 3608, 3612))                        # 30: swing high 3633 (buy-side liquidity)
    rows += [(3612, 3620, 3605, 3612)] * 7                       # 31-37: lower highs
    rows.append((3625, sweep_high, 3622, sweep_close))           # 38: the sweep bar
    if next_close is not None:
        rows.append((sweep_close, max(sweep_close, next_close), min(sweep_close, next_close) - 1, next_close))
    rows += [(tail_close, tail_close + 2, tail_close - 2, tail_close)] * tail
    return rows


# ------------------------------------------------------------------------------------------------ detection rules
def test_bearish_sweep_detected_and_is_context_only():
    cs = bars(TF.M15, bearish_rows())
    (sw,) = detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs))
    assert (sw["type"], sw["bias"], sw["tf"], sw["status"]) == ("bearish", "SELL", "M15", "active")
    assert sw["level"] == 3633.0 and sw["extreme"] == 3635.0 and sw["bars_to_confirm"] == 1
    assert sw["counts"] is False and sw["creates_trade"] is False and sw["role"] == "context"


def test_bullish_sweep_detected_mirror():
    cs = bars(TF.M15, flip(bearish_rows()))
    (sw,) = detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs))
    assert (sw["type"], sw["bias"], sw["status"]) == ("bullish", "BUY", "active")
    assert sw["level"] == 3567.0 and sw["extreme"] == 3565.0


def test_acceptance_close_beyond_level_is_not_a_sweep():
    for rows in (bearish_rows(sweep_close=3635.0, next_close=3636.0),          # closes above, stays above
                 bearish_rows(sweep_close=3635.0)):                            # closes above, no more bars
        cs = bars(TF.M15, rows)
        assert detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs)) == []
        assert detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs), include_inactive=True) == []
    cs = bars(TF.M15, flip(bearish_rows(sweep_close=3635.0, next_close=3636.0)))   # bullish acceptance
    assert detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs)) == []


def test_next_closed_candle_confirms_only_when_confirm_bars_is_2():
    cs = bars(TF.M15, bearish_rows(sweep_close=3635.0, next_close=3628.0))
    now = now_after(TF.M15, cs)
    (sw,) = detect_sweeps(cs, TF.M15, ATR, now)                                    # default confirm_bars = 2
    assert sw["bars_to_confirm"] == 2 and sw["confirm_ts"] == cs[-1].ts
    assert detect_sweeps(cs, TF.M15, ATR, now, SweepParams(confirm_bars=1)) == []


def test_unfinished_candle_never_signals():
    cs = bars(TF.M15, bearish_rows())
    still_forming = cs[-1].ts + TF.M15.seconds - 1                                 # sweep bar not closed yet
    assert detect_sweeps(cs, TF.M15, ATR, still_forming) == []
    assert len(detect_sweeps(cs, TF.M15, ATR, still_forming + 1)) == 1             # the moment it closes


def test_poke_deeper_than_tolerance_is_not_a_sweep():
    # v5.25.7 #11 UPDATED: the default tolerance is 0.9 x ATR (was 0.5), so the "too deep" poke is now 0.9 x ATR + $0.50 and the wider setting 1.5
    cs = bars(TF.M15, bearish_rows(sweep_high=3633 + 0.9 * ATR + 0.5))
    assert detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs)) == []
    assert len(detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs), SweepParams(sweep_tol_atr=1.5))) == 1


def test_tolerance_scales_with_the_timeframe_atr():
    """The same $2 poke is a sweep when the TF ATR is $5 (cap 0.9 x ATR = $4.5; was 0.5 x = $2.5) but not when ATR is $2 (cap $1.8; was $1)."""
    cs = bars(TF.M5, bearish_rows())
    now = now_after(TF.M5, cs)
    assert len(detect_sweeps(cs, TF.M5, 5.0, now)) == 1
    assert detect_sweeps(cs, TF.M5, 2.0, now) == []


def test_default_tolerance_is_0_9_atr_and_the_minimum_poke_is_max_50c_or_a_tenth_atr():
    p = SweepParams()                  # v5.25.7 #11 UPDATED: sweep_tol_atr 0.9 (was 0.5, test was named ..._half_an_atr_...); the floor is unchanged
    assert p.sweep_tol_atr == 0.9 and p.floor(2.0) == 0.5 and p.floor(20.0) == 2.0


@pytest.mark.parametrize("poke,atr,expect", [(0.01, 5.0, 0), (0.49, 5.0, 0), (0.50, 5.0, 1),      # $0.50 floor
                                              (1.5, 20.0, 0), (2.0, 20.0, 1)])                    # 0.1 x ATR floor = $2
def test_minimum_penetration_floor_blocks_tick_sized_pokes(poke, atr, expect):
    cs = bars(TF.M15, bearish_rows(sweep_high=3633 + poke, sweep_close=3629.0))
    assert len(detect_sweeps(cs, TF.M15, atr, now_after(TF.M15, cs))) == expect


def test_a_tick_under_the_floor_does_not_consume_the_pool_for_a_real_sweep_later():
    rows = bearish_rows(sweep_high=3633.01, sweep_close=3629.0) + [(3629, 3631, 3627, 3630)] * 2 \
        + [(3630, 3635.0, 3628, 3630.0)]                                                         # real $2 sweep later
    cs = bars(TF.M15, rows)
    (sw,) = detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs))
    assert sw["level"] == 3633.0 and sw["extreme"] == 3635.0 and sw["sweep_ts"] == cs[-1].ts


def test_expiry_per_timeframe():
    p = SweepParams()
    cs = bars(TF.H1, bearish_rows(tail=p.expiry(TF.H1) - 0))       # age == expiry bars -> still valid
    assert detect_sweeps(cs, TF.H1, ATR, now_after(TF.H1, cs))[0]["status"] == "active"
    cs = bars(TF.H1, bearish_rows(tail=p.expiry(TF.H1) + 1))       # one bar older -> expired
    now = now_after(TF.H1, cs)
    assert detect_sweeps(cs, TF.H1, ATR, now) == []
    assert detect_sweeps(cs, TF.H1, ATR, now, include_inactive=True)[0]["status"] == "expired"
    assert SweepParams().expiry(TF.D1) < SweepParams().expiry(TF.M5)      # lower TF lives more bars, HTF fewer


def test_invalidated_when_price_closes_beyond_the_level_and_holds():
    held = bearish_rows(tail=0) + [(3634, 3637, 3633, 3635)] * 2                   # 2 closes back above 3633
    cs = bars(TF.M15, held)
    now = now_after(TF.M15, cs)
    assert detect_sweeps(cs, TF.M15, ATR, now) == []
    assert detect_sweeps(cs, TF.M15, ATR, now, include_inactive=True)[0]["status"] == "invalidated"
    one_poke = bars(TF.M15, bearish_rows() + [(3634, 3637, 3633, 3635)])           # a single close beyond: not held
    assert detect_sweeps(one_poke, TF.M15, ATR, now_after(TF.M15, one_poke))[0]["status"] == "active"


def test_all_active_sweeps_are_returned_newest_first():
    # v5.25.7 review F1: detect_sweeps used to keep only the newest sweep per type (the "dedup"), hiding every
    # earlier ACTIVE sweep from the panel, from signal attachment, and from pool marking. All active sweeps are
    # returned now, newest first.
    rows = bearish_rows() + [(3612, 3620, 3605, 3612)] * 4 + [(3612, 3637, 3610, 3615)] + [(3615, 3618, 3608, 3612)] * 4
    rows += [(3614, 3639.0, 3613, 3630)]                                           # sweeps the new 3640 swing high
    cs = bars(TF.M15, rows)
    out = detect_sweeps(cs, TF.M15, ATR, now_after(TF.M15, cs), include_inactive=True)
    assert [s["type"] for s in out] == ["bearish"] * 3 and [s["level"] for s in out] == [3637.0, 3635.0, 3633.0]


# --------------------------------------------------------------------------------------------- every timeframe
@pytest.mark.parametrize("tf", ALL_TFS)
def test_each_timeframe_detects_its_own_sweep(tf):
    cs = bars(tf, bearish_rows())
    (sw,) = detect_sweeps(cs, tf, ATR, now_after(tf, cs))
    assert sw["tf"] == tf.value and sw["status"] == "active" and sw["id"].startswith(f"sweep-bearish-{tf.value}-")
    # the mirror case on the same timeframe
    cb = bars(tf, flip(bearish_rows()))
    (sb,) = detect_sweeps(cb, tf, ATR, now_after(tf, cb))
    assert sb["type"] == "bullish" and sb["tf"] == tf.value


def test_all_seven_timeframes_at_once_are_independent_none_missed_none_double_counted():
    data = {tf: bars(tf, bearish_rows() if i % 2 == 0 else flip(bearish_rows())) for i, tf in enumerate(ALL_TFS)}
    now = max(now_after(tf, cs) for tf, cs in data.items())
    out = scan_sweeps(data, {tf: ATR for tf in ALL_TFS}, [], [], now)
    assert sorted(s["tf"] for s in out) == sorted(t.value for t in ALL_TFS)        # exactly one per timeframe
    assert len({s["id"] for s in out}) == 7
    assert {s["tf"]: s["type"] for s in out} == {tf.value: ("bearish" if i % 2 == 0 else "bullish")
                                                  for i, tf in enumerate(ALL_TFS)}
    # M5…W1 all scanned; v5.25.4 adds M1 (backfilled at zones) as the 8th, last
    assert tuple(SWEEP_TFS) == (*sorted(ALL_TFS, key=lambda t: -t.seconds), TF.M1)


def test_a_timeframe_never_inherits_another_timeframes_sweep():
    only_h1 = {tf: (bars(tf, bearish_rows()) if tf is TF.H1 else bars(tf, [(3600, 3602, 3598, 3601)] * 70))
               for tf in ALL_TFS}
    now = max(now_after(tf, cs) for tf, cs in only_h1.items())
    out = scan_sweeps(only_h1, {tf: ATR for tf in ALL_TFS}, [], [], now)
    assert [s["tf"] for s in out] == ["H1"]                                        # H4/M15… do not echo the H1 sweep


# ------------------------------------------------------------------------- confluence and non-interference
def _zone(top: float, bottom: float, tf: TF = TF.H1) -> Zone:
    return Zone(id=f"z-{tf.value}-{bottom}", tf=tf, top=top, bottom=bottom, state=ZoneState.VALID, touches=[],
                pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.RESISTANCE)


def test_sweep_with_zone_is_flagged_confluence_and_the_zone_is_untouched():
    cs = bars(TF.M15, bearish_rows())
    z = _zone(3640.0, 3631.0)
    before = (z.top, z.bottom, z.state, z.role, len(z.touches))
    (sw,) = scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [z], [], now_after(TF.M15, cs))
    assert sw["confluence"] is True and sw["zone_id"] == z.id and sw["zone_tf"] == "H1"
    assert (z.top, z.bottom, z.state, z.role, len(z.touches)) == before             # zone not changed or relabelled
    assert "does not create" in sw["note"]


def test_bearish_sweep_in_a_support_zone_is_not_confluence_and_bullish_in_resistance_neither():
    cs = bars(TF.M15, bearish_rows())
    now = now_after(TF.M15, cs)
    support = _zone(3640.0, 3631.0)
    support.role = ZoneRole.SUPPORT
    (sw,) = scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [support], [], now)
    assert sw["confluence"] is False and sw["zone_id"] is None
    inside = _zone(3640.0, 3631.0)
    inside.role = ZoneRole.IN_ZONE
    assert scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [inside], [], now)[0]["confluence"] is False
    cb = bars(TF.M15, flip(bearish_rows()))
    res = _zone(3569.0, 3560.0)                                    # RESISTANCE role, contains the bullish level 3567
    (bu,) = scan_sweeps({TF.M15: cb}, {TF.M15: ATR}, [res], [], now_after(TF.M15, cb))
    assert bu["type"] == "bullish" and bu["confluence"] is False
    res.role = ZoneRole.SUPPORT
    assert scan_sweeps({TF.M15: cb}, {TF.M15: ATR}, [res], [], now_after(TF.M15, cb))[0]["confluence"] is True
    # a marked (gold) level stays direction-agnostic
    assert scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [support], [{"price": 3633.0}], now)[0]["marked_level"] == 3633.0


def test_sweep_alone_is_context_only():
    cs = bars(TF.M15, bearish_rows())
    (sw,) = scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [_zone(3500.0, 3490.0)], [], now_after(TF.M15, cs))
    assert sw["confluence"] is False and sw["zone_id"] is None
    assert sw["counts"] is False and sw["creates_trade"] is False and "COUNTS" in sw["note"]


def test_marked_level_confluence():
    cs = bars(TF.M15, bearish_rows())
    (sw,) = scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [], [{"price": 3633.2, "tf": "H1"}], now_after(TF.M15, cs))
    assert sw["confluence"] is True and sw["marked_level"] == 3633.2


def test_a_sweep_never_creates_a_level_signal_or_counts():
    """With NO zone / marked level the scanner produces no signal, sweep or not: a sweep alone cannot trade."""
    cs = bars(TF.M15, bearish_rows())
    now = now_after(TF.M15, cs)
    assert scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [], [], now)                     # the sweep exists…
    assert scan_level_signals({TF.M15: cs}, {TF.M15: ATR}, [], [], now) == []        # …and still no signal


def test_annotation_is_additive_and_never_changes_class_counts_or_risk_fields():
    cs = bars(TF.M15, bearish_rows())
    (sw,) = scan_sweeps({TF.M15: cs}, {TF.M15: ATR}, [], [], now_after(TF.M15, cs))
    sig = {"id": "SELL-M15-1", "side": "SELL", "tf": "M15", "ts": sw["sweep_ts"], "counts": False, "class": "extra",
           "sl": 1.0, "tp1": 2.0, "rr1": 1.2, "tradeable": False}
    (out,) = annotate_signals([sig], [sw])
    assert out["sweep_context"]["level"] == 3633.0
    assert {k: v for k, v in out.items() if k != "sweep_context"} == sig             # nothing else changed
    assert "sweep_context" not in sig                                                # original not mutated
    other_tf = {**sig, "tf": "H1"}
    assert annotate_signals([other_tf], [sw]) == [other_tf]                          # other timeframe: untouched
    wrong_side = {**sig, "side": "BUY"}
    assert annotate_signals([wrong_side], [sw]) == [wrong_side]
    assert annotate_signals([sig], []) == [sig]


def test_engine_run_all_produces_a_real_sweep_and_never_a_trade():
    """Non-vacuous: the engine pass must surface the sweep we planted on H1 (and every other timeframe)."""
    from app.engine.strategy_engine import StrategyEngine
    from app.engine.params import ENGINE_TFS
    eng = StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    now = max(now_after(tf, cs) for tf, cs in data.items())
    before = eng.level_signals
    eng.run_all(data, 3629.0, now)
    assert len(eng.sweeps) > 0
    assert {s["tf"] for s in eng.sweeps} >= {"H1", "M15"}
    assert all(s["type"] == "bearish" and s["counts"] is False and s["creates_trade"] is False for s in eng.sweeps)
    assert not any(sig.get("counts") for sig in eng.level_signals)          # a sweep alone never takes the COUNTS slot


def test_engine_logs_instead_of_hiding_a_sweep_failure(monkeypatch, caplog):
    import logging
    from app.engine import strategy_engine as se
    from app.engine.params import ENGINE_TFS
    def boom(*a, **k):
        raise RuntimeError("sweep boom")
    monkeypatch.setattr(se, "scan_sweeps", boom)
    eng = se.StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    with caplog.at_level(logging.ERROR, logger="engine"):
        eng.run_all(data, 3629.0, max(now_after(tf, cs) for tf, cs in data.items()))
    assert eng.sweeps == []
    assert any("liquidity sweep scan failed" in r.message and r.exc_info for r in caplog.records)


# ------------------------------------------------------------------------------------- the two screenshot cases
def _bearish_screenshot_m15() -> list[Candle]:
    """M15 XAUUSD 23 Nov (MT5 screenshot), RECONSTRUCTED by eye from the pixels (approximate OHLC, not feed data):
    first circled swing high ~3630.4, a rally above it, a second wick to ~3636.8, then a sharp fall to ~3608."""
    rows = [(3548, 3552, 3544, 3550)] * 6 + [
        (3556, 3560, 3550, 3558), (3558, 3566, 3555, 3564), (3564, 3575, 3562, 3572), (3572, 3590, 3570, 3586),
        (3586, 3602, 3584, 3600),                                                    # leg up before the spike
        (3598, 3630.4, 3596, 3622),                                                  # first circle: swing high 3630.4
        (3622, 3626, 3606, 3608), (3608, 3612, 3598, 3600), (3600, 3606, 3592, 3596), (3596, 3604, 3591, 3603),
        (3603, 3610, 3600, 3608), (3608, 3614, 3606, 3612), (3612, 3620, 3610, 3618), (3618, 3626, 3616, 3622),
        (3622, 3628, 3620, 3626),
        (3626, 3634.5, 3624, 3633.3),                                                # blue candle: closes ABOVE 3630.4
        (3633.3, 3636.8, 3629.0, 3631.5),                                            # second circle: wick to 3636.8
        (3631.5, 3632.0, 3622.0, 3625.0),                                            # closes back below 3630.4
        (3625.0, 3626.0, 3614.0, 3616.0), (3616.0, 3617.0, 3606.0, 3608.9)]          # sharp fall
    return bars(TF.M15, rows)


def _bullish_screenshot_m15() -> list[Candle]:
    """15m OANDA XAUUSD (TradingView screenshot), RECONSTRUCTED by eye: the "1st" low ~3517.5, then a grab wick
    through it (to ~3517.0 and ~3514.7) that closes back above, then a sharp reversal up."""
    rows = [(3560, 3562, 3552, 3556), (3556, 3558, 3546, 3548), (3548, 3550, 3538, 3540), (3540, 3544, 3532, 3534),
            (3534, 3538, 3526, 3530), (3530, 3534, 3525, 3527), (3527, 3530, 3522, 3524),
            (3523, 3524.5, 3517.5, 3523.5),                                          # the "1st" low 3517.5
            (3524, 3545, 3521.6, 3543), (3543, 3544, 3535, 3537), (3537, 3538, 3525, 3528),
            (3528, 3529, 3519.5, 3521),
            (3533, 3534, 3517.0, 3521.4),                                            # dips under 3517.5, closes above
            (3521, 3524, 3514.7, 3522.5), (3522, 3524, 3514.7, 3520.0),              # the "liquidity grab" wicks
            (3520, 3552, 3519, 3550), (3550, 3556, 3546, 3553)]                      # reversal up
    return bars(TF.M15, rows)


def test_screenshot_bullish_grab_below_3517_5_is_detected():
    cs = _bullish_screenshot_m15()
    (sw,) = detect_sweeps(cs, TF.M15, 6.0, now_after(TF.M15, cs))
    assert (sw["type"], sw["bias"], sw["status"]) == ("bullish", "BUY", "active")
    assert sw["level"] == 3517.5 and sw["extreme"] == 3514.7 and sw["tf"] == "M15"


def test_screenshot_bearish_sweep_above_the_prior_m15_high():
    cs = _bearish_screenshot_m15()
    out = detect_sweeps(cs, TF.M15, 8.0, now_after(TF.M15, cs), include_inactive=True)
    # Under the strict rule the blue candle that first traded above 3630.4 also CLOSED above it (3633.3) and the next
    # closed bar (3631.5) stayed above too, so within the 2-bar window that is acceptance, not a sweep. This test pins
    # today's honest behaviour; it is reported to the user rather than tuned away.
    assert out == []
    # sensitivity: my pixel read puts the second wick bar's close at ~3631.5, a hair ABOVE the level. If it closes at or
    # below 3630.4 the 2-bar rule sees a sweep, but the poke is $6.4 = 0.8 ATR(8): beyond the 0.5 ATR cap, so the default
    # still rejects it; it takes SWEEP_TOL_ATR >= 0.8 to accept it.
    rows = list(_bearish_screenshot_m15())
    rows[-4] = Candle(rows[-4].ts, 3633.3, 3636.8, 3629.0, 3630.0)
    now = now_after(TF.M15, rows)
    assert detect_sweeps(rows, TF.M15, 8.0, now) == []
    (sw,) = detect_sweeps(rows, TF.M15, 8.0, now, SweepParams(sweep_tol_atr=1.0, min_reject_atr=0.0))   # 0.4 back < 0.1 ATR default
    assert (sw["type"], sw["level"], sw["extreme"], sw["bars_to_confirm"]) == ("bearish", 3630.4, 3636.8, 2)
