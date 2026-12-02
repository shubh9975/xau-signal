"""E11 X-setup / Equilibrium: converging R1/R2 + S1/S2, breakout, pullback to the X level."""
from dataclasses import replace

from app.engine.entities import Candle, Side, TF
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.strategy_engine import StrategyEngine
from app.engine.xpattern import detect_x, simulate


def path(pts, n=20, t0=1_790_000_000, step=900, ns=None):
    out, ts, prev = [], t0, pts[0]
    ns = ns or [n] * (len(pts) - 1)
    for (a, b), n in zip(zip(pts, pts[1:]), ns):
        for i in range(1, n + 1):
            c = a + (b - a) * i / n
            out.append(Candle(ts, prev, max(prev, c) + 0.3, min(prev, c) - 0.3, c))
            prev, ts = c, ts + step
    return out


def mirror(cs, axis=8000.0):
    return [Candle(c.ts, axis - c.o, axis - c.l, axis - c.h, axis - c.c) for c in cs]


# start → S1 4000 → R1 4040 → S2 4012 → R2 4030 → drift → breakout 4036 → pullback to X → rally
BUY_PTS = [4020, 4000, 4040, 4012, 4030, 4025, 4030, 4024.4, 4080]   # drift stays inside the triangle
NS = [20, 20, 20, 20, 20, 4, 4, 30]                             # quick breakout + pullback (≤ 12 bars)


def _x(cs, p=P):
    a = StrategyEngine(p).analyze_tf(TF.M15, cs)
    return detect_x(cs, TF.M15, a.structure.pivots, a.atrs, p)


def test_buy_x_setup_breakout_retest_and_guarded_stop():
    cs = path(BUY_PTS, ns=NS)
    xs = [x for x in _x(cs) if x.state == "RETEST"]
    assert xs, [(x.side, x.state, x.note) for x in _x(cs)]
    x = xs[-1]
    assert x.side is Side.BUY and x.r2.price < x.r1.price and x.s2.price > x.s1.price
    assert abs(x.eq - 4024.5) < 2.0                                   # apex level of the two lines
    risk = x.entry - x.sl
    assert P.sl_min_usd <= risk <= P.sl_max_usd                       # $10 floor / $17 cap
    assert x.sl < x.s2.price and x.tp1 == round(x.entry + 2 * risk, 2) and x.tp2 > x.tp1
    assert simulate(x, cs, 60)[0] == "TP1"


def test_sell_x_setup_is_the_mirror():
    cs = mirror(path(BUY_PTS, ns=NS))
    x = [x for x in _x(cs) if x.state == "RETEST"][-1]
    assert x.side is Side.SELL and x.sl > x.r2.price and x.tp1 < x.entry
    assert simulate(x, cs, 60)[0] == "TP1"


def test_no_pullback_means_skip():
    cs = path([4020, 4000, 4040, 4012, 4030, 4025, 4090], ns=[20, 20, 20, 20, 20, 12])       # breakout runs straight to target
    assert {x.state for x in _x(cs)} <= {"MISSED", "BREAKOUT"} and _x(cs)


def test_stop_beyond_20_dollars_is_skipped():
    big = [4000 + (v - 4000) * 3 for v in BUY_PTS]                     # same shape, 3× larger
    wide = [x for x in _x(path(big, ns=NS)) if x.s1.price < 4001]      # the S1 3999.7 → S2 triangle
    assert wide and all(x.state == "SKIPPED" and "$17 cap" in x.note for x in wide)


def test_no_look_ahead_breakout_needs_confirmed_pivots():
    cs = path(BUY_PTS, ns=NS)
    a = StrategyEngine().analyze_tf(TF.M15, cs)
    early = detect_x(cs, TF.M15, a.structure.pivots, a.atrs, P, upto=95)   # before any breakout
    assert early == []


def test_toggle_and_boost_only():
    from app.engine import confluence
    base = {"structure": 1, "zone": 0.6, "trigger": 0.8, "pattern": 0, "rr": 0.5}
    assert confluence.raw_score({**base, "xset": 1}, None) == confluence.raw_score(base, None) + P.w_x
    assert P.x_enabled and set(P.x_tfs) == {"M5", "M15", "M30", "H1", "H4"}
    assert replace(P, x_enabled=False).x_enabled is False
