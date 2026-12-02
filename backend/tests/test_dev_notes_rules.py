"""Rules added from the Forex-Trading-dev notes: Z17 round figures, P6 M5 head & shoulders."""
from dataclasses import replace
from types import SimpleNamespace

from app.engine import confluence
from app.engine.entities import Candle, Side, TF, Zone, ZoneState
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.strategy_engine import StrategyEngine, _m5_hns_before


def _zone(bottom, top):
    return Zone(id="z", tf=TF.H1, top=top, bottom=bottom, state=ZoneState.VALID, touches=[], pokes=0,
                breaks=0, first_touch_ts=0, last_touch_idx=0, strength=60.0)


def test_z17_round_figure_every_100_dollars():
    assert confluence.round_level(_zone(4395, 4402)) == 4400
    assert confluence.round_level(_zone(4401, 4410)) == 4400          # within the $1 pad
    assert confluence.round_level(_zone(4294.19, 4300.68)) == 4300    # screenshot 1
    assert confluence.round_level(_zone(4440, 4452)) is None          # 4450 is no longer a round figure
    assert confluence.round_level(_zone(4402, 4440)) is None
    assert confluence.round_level(None) is None


def test_z17_is_a_boost_never_a_gate():
    base = {"structure": 1, "zone": 0.6, "trigger": 0.8, "pattern": 0, "rr": 0.5}
    plain = confluence.raw_score({**base, "round": 0.0}, None)
    assert confluence.raw_score({**base, "round": 1.0}, None) == plain + P.w_round
    assert confluence.raw_score(base, None) == plain                  # older callers without the key


def _path(pts, n=20, t0=1_790_000_000):
    out, ts, prev = [], t0, pts[0]
    for a, b in zip(pts, pts[1:]):
        for i in range(1, n + 1):
            c = a + (b - a) * i / n
            out.append(Candle(ts, prev, max(prev, c) + 0.3, min(prev, c) - 0.3, c))
            prev, ts = c, ts + 300
    return out


def test_p6_m5_head_and_shoulders_blocks_buys_only_and_without_look_ahead():
    cs = _path([4000, 4040, 4025, 4060, 4025, 4040, 4030])    # L-shoulder, head, R-shoulder, falling
    ta = StrategyEngine().analyze_tf(TF.M5, cs)
    last = SimpleNamespace(candle=cs[-1], idx=len(cs) - 1)
    hns = _m5_hns_before(ta, last, Side.BUY, P)
    assert hns is not None and hns.type == "HEAD_SHOULDERS"
    assert _m5_hns_before(ta, last, Side.SELL, P) is None                     # sells are not affected
    assert _m5_hns_before(ta, last, Side.BUY, replace(P, m5_hns_blocks_buy=False)) is None
    early = SimpleNamespace(candle=cs[70], idx=70)                            # before the right shoulder
    assert _m5_hns_before(ta, early, Side.BUY, P) is None


# ---------------------------------------------------------------- engulfing body + 50%, RBR/DBD, combo
from app.engine.confirmation import find_confirmations
from app.engine.entities import Trigger
from app.engine.supply_demand import find_bases, retested_base


def _c(ts, o, h, l, c):
    return Candle(ts, o, h, l, c)


def test_engulfing_is_not_its_own_trigger_only_the_two_shapes_count():
    """20 Nov rules: only 70/30 wick or full momentum candles trigger. An engulfing candle with a big upper wick
    (body 70%, upper wick 25%) is neither, so it no longer fires; a full momentum engulfing does (as FULL_CANDLE)."""
    z = _zone(4399.64, 4402.0)                                    # screenshot 4 demand zone
    buy = [_c(0, 4405, 4405.5, 4403, 4403.5), _c(900, 4403.5, 4404, 4399.9, 4400.5),
           _c(1800, 4400.2, 4407.5, 4399.8, 4405.6)]             # engulfs, closes above the zone, 25% upper wick
    assert find_confirmations(buy, TF.M15, z, Side.BUY, 2.0, P) == []
    buy[-1] = _c(1800, 4400.2, 4406.3, 4399.8, 4406.0)           # full green body, closes near its high
    assert [x.kind for x in find_confirmations(buy, TF.M15, z, Side.BUY, 2.0, P)] == ["FULL_CANDLE"]

    s = _zone(4398.0, 4400.36)                                    # mirror at supply
    sell = [_c(0, 4395, 4397, 4394.5, 4396.5), _c(900, 4396.5, 4400.1, 4396, 4399.5),
            _c(1800, 4399.8, 4400.2, 4393.5, 4394.0)]             # full red body, closes near its low
    assert [x.kind for x in find_confirmations(sell, TF.M15, s, Side.SELL, 2.0, P)] == ["FULL_CANDLE"]


def test_engulfing_plan_uses_body_50pct_as_limit_and_keeps_locked_stop_rules():
    from app.engine.risk import build_plan
    from app.engine.candle_score import score
    z = _zone(4399.64, 4402.0)
    conf = _c(1800, 4400.2, 4406.5, 4399.8, 4406.0)
    trig = Trigger("ENGULFING", TF.M15, Side.BUY, conf, 2, score(conf), 0.9, rejection=_c(900, 4403.5, 4404, 4399.9, 4400.5),
                   engulf_top=4406.0, engulf_bottom=4400.2)
    tgt = _zone(4440, 4445)
    plan, why = build_plan(Side.BUY, trig, z, [tgt], 2.0, 0.3, P)
    assert plan is not None, why
    # a fill at the 50% limit (4403.1) would leave only $7.10 to the $10-floored stop → limit dropped
    assert plan.limit_alt == plan.entry
    assert P.sl_min_usd <= plan.entry - plan.sl <= P.sl_max_usd   # $10 floor / $17 cap
    deep = Trigger("ENGULFING", TF.M15, Side.BUY, conf, 2, score(conf), 0.9,
                   rejection=_c(900, 4403.5, 4404, 4392.0, 4400.5), engulf_top=4406.0, engulf_bottom=4400.2)
    plan2, why2 = build_plan(Side.BUY, deep, z, [tgt], 2.0, 0.3, P)
    assert plan2 is not None, why2
    assert plan2.limit_alt == 4403.1                              # valid from the limit too: kept
    assert P.sl_min_usd <= plan2.limit_alt - plan2.sl <= P.sl_max_usd


def _leg(ts, o, c):
    return _c(ts, o, max(o, c) + 0.2, min(o, c) - 0.2, c)


def test_rbr_and_dbd_bases_detected_mirror_and_without_look_ahead():
    atr = 2.0
    rbr = [_leg(0, 4290, 4295), _leg(3600, 4295, 4294.4), _leg(7200, 4294.4, 4301), _leg(10800, 4301, 4310)]
    b = find_bases(rbr, atr, Side.BUY)
    assert len(b) == 1 and (b[0].kind, b[0].bottom, b[0].top) == ("RBR", 4294.4, 4295)
    assert find_bases(rbr, atr, Side.BUY, upto=1) == []                   # leg-out not closed yet
    dbd = [_leg(0, 4410, 4405), _leg(3600, 4405, 4405.6), _leg(7200, 4405.6, 4399), _leg(10800, 4399, 4390)]
    b = find_bases(dbd, atr, Side.SELL)
    assert len(b) == 1 and (b[0].kind, b[0].bottom, b[0].top) == ("DBD", 4405, 4405.6)
    assert find_bases(dbd, atr, Side.BUY) == []


def test_base_retest_requires_intact_base_inside_zone():
    atr, z = 2.0, _zone(4293.5, 4296)
    cs = [_leg(0, 4290, 4295), _leg(3600, 4295, 4294.4), _leg(7200, 4294.4, 4301), _leg(10800, 4301, 4310),
          _leg(14400, 4310, 4297), _leg(18000, 4297, 4295.5)]                # pulls back into the base
    assert retested_base(cs, atr, z, Side.BUY, 18000) is not None
    assert retested_base(cs, atr, _zone(4320, 4325), Side.BUY, 18000) is None # base not in this zone
    broken = cs[:5] + [_leg(18000, 4297, 4290)] + [_leg(21600, 4290, 4295)]  # closed below the base
    assert retested_base(broken, atr, z, Side.BUY, 21600) is None


def test_z18_z19_are_boosts_only():
    base = {"structure": 1, "zone": 0.6, "trigger": 0.8, "pattern": 0, "rr": 0.5, "round": 0}
    plain = confluence.raw_score(base, None)
    assert confluence.raw_score({**base, "sd_base": 1}, None) == plain + P.w_sd_base
    assert confluence.raw_score({**base, "sd_base": 1, "htf_combo": 1}, None) == \
        plain + P.w_sd_base + P.w_htf_combo



def test_tuned_scoring_rr_engulf_and_m5_hns_penalty():
    from app.engine.entities import TradePlan, Trend, Trigger
    from app.engine.candle_score import score
    def plan(rr):
        return TradePlan(Side.BUY, 100, 100, 90, 100 + 10 * rr, 100 + 10 * rr + 10, rr, rr + 1, False, "")
    comp = lambda rr: confluence.components(Trend.UP, Side.BUY, None, None, None, plan(rr))["rr"]
    assert comp(2.5) == comp(3.0) == 1.0 and comp(4.5) == 0.5 and comp(6.0) == 0.0     # R6
    c = Candle(0, 100, 101, 99, 100.8)
    rej = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, c, 0, score(c), 0.9)
    eng = Trigger("ENGULFING", TF.M15, Side.BUY, c, 0, score(c), 0.9)
    t = lambda tr: confluence.components(Trend.UP, Side.BUY, None, tr, None, None)["trigger"]
    assert t(eng) == round(0.9 * P.engulf_trigger_weight, 10) or abs(t(eng) - 0.54) < 1e-9
    assert t(rej) == 0.9
    base = {"structure": 1, "zone": 0.6, "trigger": 0.8, "pattern": 0, "rr": 0.5}
    assert confluence.raw_score({**base, "m5_hns": 1}, None) == confluence.raw_score(base, None) - P.w_m5_hns_penalty
    assert P.m5_hns_blocks_buy and not P.m5_hns_hard_block and P.w_flip == 0 and P.tp1_max_rr == 0.0
