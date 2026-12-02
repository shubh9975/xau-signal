"""Zone marking, the user's rules (see app/engine/zones.py):
3 touches (latest 3 only) · body-to-wick bounds · 30m/1h/4h/D/W only · lives until a 1h close through it ·
flip once (SBR/RBS) then drop · no age limit, no age decay.
Scenarios are zigzags recreated from the PDF pages at XAUUSD prices.
"""

import pytest

from app.engine.entities import Candle, Pivot, TF, ZoneRole, ZoneState
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.structure import atr_series, read_structure
from app.engine.zones import body_wick_bounds, mark_zones
from tests.fixtures import path_candles, reference_chart_candles


def zones_for(points, bars=8, tf=TF.H4):
    cs = path_candles(points, bars)
    st = read_structure(cs)
    return cs, st, mark_zones(cs, tf, atr_series(cs), st.pivots)


def near(zones, level, tol=3.0):
    return [z for z in zones if z.bottom - tol <= level <= z.top + tol]


def test_body_wick_bounds():
    """Support = lowest wick → median body bottom; resistance = median body top → highest wick."""
    sup = [Pivot(0, 0, "L", 3960.0, 3968.0), Pivot(10, 1, "L", 3958.0, 3972.0), Pivot(20, 2, "L", 3963.0, 3975.0)]
    top, bottom = body_wick_bounds(sup)
    assert bottom == 3958.0 and top == 3972.0                       # lowest wick, median of 3968/3972/3975
    res = [Pivot(0, 0, "H", 4100.0, 4060.0), Pivot(9, 1, "H", 4099.0, 4050.0), Pivot(19, 2, "H", 4104.0, 4070.0)]
    top, bottom = body_wick_bounds(res)
    assert top == 4104.0 and bottom == 4060.0                       # no ATR width clamp: $44 zone kept as marked


def test_three_touches_required_latest_three_only():
    """A support touched 5x: the zone is built from the LATEST 3 touches only; 2 touches is not a zone."""
    _, _, zs = zones_for([4060, 4000, 4050, 4004, 4055, 4001, 4058, 3999, 4060, 4002, 4070])
    z = near(zs, 4000)
    assert z and len(z[0].touches) == 3
    assert [t.ts for t in z[0].touches] == sorted(t.ts for t in z[0].touches)
    _, _, two = zones_for([4060, 4000, 4050, 4001, 4080])
    assert not near(two, 4000)


def test_p16_support_touched_three_times_then_broken_flips_to_resistance():
    """D2 §7 p.16: support touched 3x then a close through it → kept once as resistance (SBR)."""
    _, _, zs = zones_for([4060, 4000, 4040, 4020, 4080, 4041, 4060, 4000, 4080,
                          4040, 4062, 4001, 4040, 3960])
    sup = near(zs, 4000)
    assert len(sup) == 1 and len(sup[0].touches) == 3
    assert all(t.from_side == "above" for t in sup[0].touches)
    assert sup[0].flipped and sup[0].role is ZoneRole.RESISTANCE      # never drawn as support again
    assert not near(zs, 4080)                                        # only 2 touches → not a zone


def test_p24_multi_touch_support():
    _, _, zs = zones_for([3700, 3625, 3680, 3626, 3690, 3624, 3700, 3625, 3740, 3701, 3760])
    z = near(zs, 3625)[0]
    assert len(z.touches) == 3 and z.tradable and z.state is ZoneState.VALID


def test_mixed_highs_and_lows_never_form_one_zone():
    """D2 §11 p.20 stacked levels touched once as resistance and once as support: 2 touches of
    different kinds each → no 3-touch zone (highs and lows are never mixed)."""
    _, _, zs = zones_for([4000, 4060, 4030, 4100, 4061, 4140, 4101, 4180, 4102, 4220])
    assert zs == []


def test_flip_once_then_drop():
    once = [4060, 4000, 4040, 4001, 4050, 3999, 4030, 3960, 3999, 3940]
    _, _, zs = zones_for(once)
    z = near(zs, 4000)
    assert z and z[0].flipped and z[0].breaks == 1 and z[0].role is ZoneRole.RESISTANCE
    _, _, zs2 = zones_for(once[:-1] + [4060])                        # closes back above the flipped level
    assert not near(zs2, 4000)                                       # dropped while price is back above it
    _, _, zs3 = zones_for(once[:-1] + [4060, 3990])                  # ...and closes below again (approved v5.17)
    z3 = near(zs3, 4000)
    assert z3 and z3[0].flipped and z3[0].role is ZoneRole.RESISTANCE   # re-flipped, not lost


def test_wick_through_is_not_a_break():
    """Only a CLOSE through the zone breaks it; a deep wick that closes back is still a touch."""
    cs = path_candles([4060, 4000, 4050, 4001, 4055, 4000, 4060], 8)
    i = 31
    c = cs[i]
    cs[i] = Candle(c.ts, c.o, c.h, c.l - 4.0, c.c)
    st = read_structure(cs)
    z = near(mark_zones(cs, TF.H4, atr_series(cs), st.pivots), 4000)[0]
    assert z.breaks == 0 and z.state is ZoneState.VALID


def test_break_is_judged_on_1h_closes():
    """A 4h zone survives a 4h bar whose WICK went through, and breaks on a 1h CLOSE through it."""
    cs, st, zs = zones_for([4060, 4000, 4050, 4001, 4055, 3999, 4070])
    z = near(zs, 4000)[0]
    assert not z.flipped
    last = cs[-1].ts + 14400
    h1 = [Candle(last + i * 3600, 4010, 4012, 3990, 4005) for i in range(3)]       # wicks below, closes above
    assert not near(mark_zones(cs, TF.H4, atr_series(cs), st.pivots, P, cs + h1), 4000)[0].flipped
    h1b = h1 + [Candle(last + 3 * 3600, 4001, 4002, 3985, 3990)]                    # 1h close below the zone
    assert near(mark_zones(cs, TF.H4, atr_series(cs), st.pivots, P, cs + h1b), 4000)[0].flipped


def test_no_age_expiry_and_no_age_decay():
    pts = [4060, 4000, 4040, 4001, 4050, 3999, 4100]
    cs = path_candles(pts, 8)
    st = read_structure(cs)
    fresh = near(mark_zones(cs, TF.H4, atr_series(cs), st.pivots), 4000)[0]
    old = cs + [Candle(cs[-1].ts + (i + 1) * 14400, 4100, 4101, 4099, 4100) for i in range(600)]
    st2 = read_structure(old)
    aged = near(mark_zones(old, TF.H4, atr_series(old), st2.pivots), 4000)
    assert aged and aged[0].strength == fresh.strength                # still there, same strength


def test_zones_only_on_30m_to_weekly():
    cs = path_candles([4060, 4000, 4050, 4001, 4055, 3999, 4070], 8)
    st = read_structure(cs)
    for tf in (TF.M5, TF.M15):
        assert mark_zones(cs, tf, atr_series(cs), st.pivots) == []   # 5m/15m use the 1h zone unchanged
    for tf in (TF.M30, TF.H1, TF.H4, TF.W1):
        assert mark_zones(cs, tf, atr_series(cs), st.pivots)
    assert mark_zones(cs, TF.D1, atr_series(cs), st.pivots) == []     # daily needs the latest 4 touches (approved v5.17)


@pytest.mark.parametrize("seed", range(1, 9))
def test_reference_chart(seed):
    """The 1H reference chart rebuilt by an earlier session (tests/fixtures.py). Under the latest-3-touch,
    body-to-wick rule: resistance = median body top of the last 3 highs → highest of their wicks;
    support = 3 touches, broken by a 1h close, kept as a flipped level."""
    cs = reference_chart_candles(seed=seed)
    st = read_structure(cs)
    zs = mark_zones(cs, TF.H1, atr_series(cs), st.pivots)
    assert len(zs) == 2, [(z.bottom, z.top) for z in zs]
    sup, res = zs
    assert res.bottom == pytest.approx(4127.0, abs=1.5) and res.top == pytest.approx(4150.0, abs=1.5)
    assert len(res.touches) == 3 and res.state is ZoneState.VALID and not res.flipped
    assert sup.bottom == pytest.approx(4030.0, abs=1.5) and len(sup.touches) == 3
    assert sup.flipped and sup.role is ZoneRole.RESISTANCE


def test_tp_is_the_next_opposing_zone_never_skipped():
    from app.engine.candle_score import score
    from app.engine.entities import Side, Trigger, Zone, ZoneRole
    from app.engine.risk import build_plan

    def z(i, bottom, top, tf=TF.H1):
        return Zone(f"z{i}", tf, top, bottom, ZoneState.VALID, [], 0, 0, 0, 0, role=ZoneRole.RESISTANCE)
    sup = Zone("s", TF.H1, 4005.0, 4000.0, ZoneState.VALID, [], 0, 0, 0, 0, role=ZoneRole.SUPPORT)
    rej = Candle(0, 4004.0, 4005.0, 3995.0, 4004.5)
    conf = Candle(900, 4004.5, 4008.5, 4004.0, 4008.0)                 # entry 4008, stop 3994.2 → risk $13.80
    trig = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, conf, 1, score(conf), 0.9, rejection=rej)
    far_h4, near_m30 = z(1, 4070.0, 4080.0, TF.H4), z(2, 4040.0, 4045.0, TF.M30)
    plan, _ = build_plan(Side.BUY, trig, sup, [far_h4, near_m30], 3.0, 0.3, P)
    assert plan.tp1 == pytest.approx(4039.7) and plan.tp2 == pytest.approx(4069.7)   # in price order, any TF
    too_close = z(3, 4015.0, 4018.0)                                   # next zone only 0.5R away
    plan, why = build_plan(Side.BUY, trig, sup, [far_h4, too_close], 3.0, 0.3, P)
    assert plan is None and "R4" in why                                # trade skipped, the zone is NOT skipped


def test_context_zones_on_5m_15m_are_display_only_and_same_rule():
    """v5.18: 5m/15m get 3-touch zones with the SAME rule as 1h, but only when asked (context=True); the trading path
    (mark_zones default) still returns nothing for them, so no setup/TP can use one."""
    cs = path_candles([4060, 4000, 4050, 4001, 4055, 3999, 4070], 8)
    st = read_structure(cs)
    at = atr_series(cs)
    for tf in (TF.M5, TF.M15):
        assert mark_zones(cs, tf, at, st.pivots) == []
        ctx = mark_zones(cs, tf, at, st.pivots, context=True)
        h1 = mark_zones(cs, TF.H1, at, st.pivots)
        assert [(z.bottom, z.top, len(z.touches)) for z in ctx] == [(z.bottom, z.top, len(z.touches)) for z in h1]
        assert all(len(z.touches) == 3 for z in ctx)
