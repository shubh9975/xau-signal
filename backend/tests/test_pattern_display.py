"""Display-only additions: potential (still-forming) patterns and nearest support/resistance always shown."""
from app.engine.entities import Candle, Pivot, Side, TF, Zone, ZoneState
from app.engine.params import DEFAULT_PARAMS as P, MODES
from app.engine.patterns import potential
from app.engine.strategy_engine import StrategyEngine

ATR = 10.0
O = 3600.0          # real gold prices: the peak tolerance includes 0.10 % of price (v5.13)


def _bars(prices):
    return [Candle(i * 3600, p + O, p + O + 1, p + O - 1, p + O) for i, p in enumerate(prices)]


def _pv(i, ts, kind, price, body):
    return Pivot(i, ts, kind, price + O, body + O)


def test_potential_double_top_and_bottom():
    cs = _bars([100, 110, 120, 130, 120, 110, 100, 110, 120, 128])          # back up to the first top (~131)
    piv = [_pv(3, 3 * 3600, "H", 131, 130), _pv(6, 6 * 3600, "L", 99, 100)]
    pts = potential(cs, TF.H1, piv, ATR, [], P)
    assert len(pts) == 1 and pts[0].type == "DOUBLE_TOP" and pts[0].status == "POTENTIAL"
    assert pts[0].direction is Side.SELL and pts[0].neckline == 99 + O
    cs2 = _bars([130, 120, 110, 100, 110, 120, 130, 120, 110, 102])
    piv2 = [_pv(3, 3 * 3600, "L", 99, 100), _pv(6, 6 * 3600, "H", 131, 130)]
    assert potential(cs2, TF.H1, piv2, ATR, [], P)[0].type == "DOUBLE_BOTTOM"
    cs3 = _bars([100, 110, 120, 130, 120, 110, 100, 110, 140, 150])          # overshoots the first top: gone
    assert potential(cs3, TF.H1, piv, ATR, [], P) == []


def test_potential_head_and_shoulders():
    cs = _bars([100, 120, 105, 140, 104, 110, 118, 121])
    piv = [_pv(1, 3600, "H", 121, 120), _pv(2, 7200, "L", 104, 105),
           _pv(3, 3 * 3600, "H", 141, 140), _pv(4, 4 * 3600, "L", 103, 104)]
    pts = potential(cs, TF.H1, piv, ATR, [], P)
    assert [pt.type for pt in pts] == ["HEAD_SHOULDERS"] and pts[0].key_prices["head"] == 141 + O


def _z(i, top, bottom, state=ZoneState.VALID):
    return Zone(f"z{i}", TF.H1, top, bottom, state, [], 0, 0, 0, 0)


def test_nearest_support_and_resistance_always_displayed():
    eng = StrategyEngine()
    far_sup, near_res = _z(1, 3600, 3595, ZoneState.FORMING), _z(2, 3810, 3800)
    shown = eng._display_zones(MODES["intraday"], {TF.H1: [far_sup, near_res]}, 3733.0, 1.0)
    assert {z.id for z in shown} == {"z1", "z2"}                    # both far outside the ATR display range
