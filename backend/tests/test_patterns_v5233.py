"""v5.23.3 pattern lifecycle: M15 evaluated directly, FORMING / CONFIRMED / FALSE labelled
explicitly, and a CONFIRMED pattern alone never becomes a trade.

M15 bars, ATR 10 → peak tolerance $2.50, neckline depth >= $10, decisive close beyond neckline − $0.50.
"""
from app.engine.entities import Candle, Pivot, Side, TF, Trend
from app.engine.params import DEFAULT_PARAMS as P, MODES
from app.engine.patterns import detect, double, potential
from app.engine.strategy_engine import Context, StrategyEngine

ATR = 10.0
M = 7380.0
S = 900  # M15 bar spacing


def C(i, o, h, l, c):
    return Candle(i * S, o, h, l, c)


def mirror(cs):
    return [Candle(c.ts, M - c.o, M - c.l, M - c.h, M - c.c) for c in cs]


def mpv(pv):
    return Pivot(pv.idx, pv.ts, "L" if pv.kind == "H" else "H", M - pv.price, M - pv.body_edge)


# Textbook double top on 15m: peaks 3,700 / 3,701, swing low 3,680, close 3,677 below it
DT15 = [C(0, 3670, 3675, 3668, 3674), C(1, 3674, 3690, 3673, 3689), C(2, 3689, 3700, 3686, 3692),
        C(3, 3692, 3693, 3684, 3686), C(4, 3686, 3687, 3682, 3683), C(5, 3683, 3684, 3680, 3682),
        C(6, 3682, 3692, 3681, 3691), C(7, 3691, 3697, 3690, 3696), C(8, 3696, 3701, 3693, 3694),
        C(9, 3694, 3695, 3685, 3686), C(10, 3686, 3687, 3681, 3682),
        C(11, 3682, 3683, 3676, 3677),                         # decisive CLOSE below 3,680 − 0.50
        C(12, 3677, 3675, 3670, 3671)]
A, B, Cp = Pivot(2, 2 * S, "H", 3700, 3692), Pivot(5, 5 * S, "L", 3680, 3682), Pivot(8, 8 * S, "H", 3701, 3694)


def test_m15_double_top_and_bottom_detected_from_15m_candles():
    pt, why = double(DT15, TF.M15, A, B, Cp, ATR, P)
    assert pt is not None and pt.type == "DOUBLE_TOP" and pt.tf is TF.M15 and pt.status == "CONFIRMED", why
    assert pt.neckline == 3682 and pt.break_ts == 11 * S      # M1: body bottom of the trough candle (wick low is 3,680)
    assert [x.type for x in detect(DT15, TF.M15, [A, B, Cp], ATR, [], P)] == ["DOUBLE_TOP"]
    pt, why = double(mirror(DT15), TF.M15, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt is not None and pt.type == "DOUBLE_BOTTOM" and pt.tf is TF.M15 and pt.status == "CONFIRMED", why


def test_forming_shows_neckline_and_the_close_still_needed():
    cs = DT15[:11] + [C(11, 3682, 3683, 3670, 3682.2)]         # wick to 3,670, CLOSE 3,682.2 above the neckline (3,682 - 0.50)
    pt, why = double(cs, TF.M15, A, B, Cp, ATR, P)
    assert pt is not None and pt.status == "FORMING" and pt.break_ts is None
    assert pt.neckline == 3682 and pt.needs_close == "15m close below 3,681.50"
    assert "needs 15m close below 3,681.50" in why and "wick does not count" in why
    pt, _ = double(mirror(cs), TF.M15, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt.status == "FORMING" and pt.needs_close == "15m close above 3,698.50"


def test_wick_through_neckline_never_confirms_but_close_does():
    wick = DT15[:11] + [C(11, 3682, 3683, 3670, 3682.2)]
    pt, _ = double(wick, TF.M15, A, B, Cp, ATR, P)
    assert pt.status == "FORMING" and pt.needs_close != ""
    pt, _ = double(DT15, TF.M15, A, B, Cp, ATR, P)
    assert pt.status == "CONFIRMED" and pt.needs_close == "" and pt.break_ts == 11 * S


def test_false_when_price_breaks_invalidation_before_confirming():
    cs = DT15[:9] + [C(9, 3694, 3710, 3693, 3705)]             # closes ABOVE the higher peak before any break
    pt, why = double(cs, TF.M15, A, B, Cp, ATR, P)
    assert pt is not None and pt.status == "FALSE" and pt.break_ts is None
    assert "invalidated" in why and "before the neckline broke" in why
    assert detect(cs, TF.M15, [A, B, Cp], ATR, [], P)[0].status == "FALSE"   # shown, not dropped
    back = DT15 + [C(13, 3671, 3690, 3670, 3688)]              # broke, then closed back above the neckline
    pt, why = double(back, TF.M15, A, B, Cp, ATR, P)
    assert pt.status == "FALSE" and pt.break_ts == 11 * S and "closed back above" in why


def test_potential_m15_also_carries_the_needed_close():
    cs = [Candle(i * S, p + 3600, p + 3601, p + 3599, p + 3600) for i, p in
          enumerate([100, 110, 120, 130, 120, 110, 100, 110, 120, 128])]
    piv = [Pivot(3, 3 * S, "H", 3731, 3730), Pivot(6, 6 * S, "L", 3699, 3700)]
    pts = potential(cs, TF.M15, piv, ATR, [], P)
    assert len(pts) == 1 and pts[0].status == "POTENTIAL"
    assert pts[0].needs_close == "15m close below 3,698.50" and "needs 15m close below" in pts[0].note


class _A:
    def __init__(self, candles, atr=3.0):
        self.candles, self.atr = candles, atr


def test_confirmed_pattern_alone_is_never_a_trade():
    pt, _ = double(DT15, TF.M15, A, B, Cp, ATR, P)
    assert pt.status == "CONFIRMED" and pt.entry_state == "FORMING"   # detection sets no entry state
    assert not hasattr(pt, "entry") and not hasattr(pt, "sl")         # no entry / SL / TP on a pattern
    # and a FALSE pattern never reaches the neckline-entry flow at all
    false_pt, _ = double(DT15[:9] + [C(9, 3694, 3710, 3693, 3705)], TF.M15, A, B, Cp, ATR, P)
    assert false_pt.status == "FALSE"
    eng = StrategyEngine()
    m15 = [Candle(i * S, 4004, 4005, 4001, 4002) for i in range(3)]
    out = eng._neck_candidates(MODES["intraday"], Trend.DOWN,
                               {TF.M5: _A(m15), TF.M15: _A(m15)}, [], [false_pt], 3997.5,
                               Context(now=6 * S), {})
    assert out == []
