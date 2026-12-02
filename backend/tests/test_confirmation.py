"""Candle confirmation rules (E7, E1', E2', E8, R1')."""
import pytest

from app.engine.confirmation import (clean_close, cross_tf_check, find_confirmations,
                                     rejection_seen, rejection_wick)
from app.engine.entities import Candle, SetupState, Side, TF, TradePlan, Zone, ZoneRole, ZoneState
from app.engine.strategy_engine import _outcome

SUP = Zone("s", TF.M30, top=4005.0, bottom=4000.0, state=ZoneState.VALID, touches=[], pokes=0,
           breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)
RES = Zone("r", TF.M30, top=4105.0, bottom=4100.0, state=ZoneState.VALID, touches=[], pokes=0,
           breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.RESISTANCE)
ATR = 4.0


def C(i, o, h, l, c):
    return Candle(i * 900, o, h, l, c)


# ---------------------------------------------------------------- answer 1: clean close
def test_clean_close_needs_buffer_and_most_of_body_outside():
    assert clean_close(C(0, 4004.0, 4012.0, 4003.5, 4011.0), SUP, Side.BUY)      # 6/7 of body above top
    assert not clean_close(C(0, 4001.0, 4006.0, 4000.5, 4005.6), SUP, Side.BUY)  # close above, but within buffer
    assert not clean_close(C(0, 4001.0, 4008.0, 4000.5, 4007.0), SUP, Side.BUY)  # only 2/6 of body above top
    assert clean_close(C(0, 4101.0, 4101.5, 4093.0, 4094.0), RES, Side.SELL)     # mirror at resistance


# ---------------------------------------------------------------- answer 2: wick rule
def test_wick_is_70pct_any_body_colour():
    """Notes §5/§6 (v5.25.7 F4 UPDATED: the canonical pin is a 50% wick, >= 2x the other wick, body <= 35%): a rejection candle whether the body is green or red."""
    assert rejection_wick(C(0, 4004.0, 4005.0, 4000.0, 4005.0), SUP, Side.BUY, 0.6) == 80.0   # 80% wick, strong
    assert rejection_wick(C(0, 4005.0, 4007.0, 4001.0, 4006.0), SUP, Side.BUY, 0.6) == pytest.approx(66.7, abs=0.1)   # F4 UPDATED: 66.7% is a pin now (was None under the 70% rule)
    assert rejection_wick(C(0, 4003.0, 4006.0, 4002.0, 4004.5), SUP, Side.BUY, 0.6) is None   # 25% wick
    red = rejection_wick(C(0, 4006.0, 4006.2, 4000.0, 4005.0), SUP, Side.BUY, 0.6)            # RED body, 81% wick
    assert red == pytest.approx(80.6, abs=0.1)                                                 # colour no longer matters
    assert rejection_wick(C(0, 4101.0, 4104.0, 4099.2, 4100.0), RES, Side.SELL, 0.6) == pytest.approx(62.5, abs=0.1)  # F4 UPDATED: 62.5% is a pin now (was None)
    assert rejection_wick(C(0, 4100.0, 4105.0, 4099.5, 4101.0), RES, Side.SELL, 0.6) == pytest.approx(72.7, abs=0.1)


def test_standalone_full_candle_trigger():
    """A full bullish momentum candle (green, body >= 70%, closes near its high) that tags the zone and closes
    cleanly above it is a trigger on its own. A full green body that closes FAR from its high is not."""
    cs = [C(0, 4030.0, 4031.0, 4019.0, 4020.0), C(1, 4020.0, 4021.0, 4009.0, 4010.0),
          C(2, 4006.0, 4008.0, 4005.5, 4007.0),             # small GREEN candle: no trigger shape
          C(3, 4002.0, 4012.6, 4001.5, 4012.0)]             # tags 4000–4005, body 90%, upper wick 5%, clean close
    t = find_confirmations(cs, TF.M15, SUP, Side.BUY, ATR)
    assert len(t) == 1 and t[0].kind == "FULL_CANDLE" and t[0].idx == 3
    far = cs[:3] + [C(3, 4002.0, 4013.5, 4001.9, 4012.0)]   # body 87%, but upper wick 13% (> 10%): not near the high
    assert find_confirmations(far, TF.M15, SUP, Side.BUY, ATR) == []


def _buy_sequence(confirm_close=4012.0, rej_wick_low=4000.5):
    return [
        C(0, 4030.0, 4031.0, 4019.0, 4020.0),
        C(1, 4020.0, 4021.0, 4009.0, 4010.0),
        C(2, 4010.0, 4011.0, 4006.0, 4007.0),
        C(3, 4006.5, 4008.0, rej_wick_low, 4007.5),            # 70/30: 80% lower wick into the zone, clean close
        C(4, 4007.5, confirm_close + 0.5, 4006.8, confirm_close),  # full green momentum candle
    ]


def test_rejection_then_momentum_close_both_fire():
    d = find_confirmations(_buy_sequence(), TF.M15, SUP, Side.BUY, ATR)
    assert [(x.idx, x.rejection_idx, x.kind) for x in d] == [(3, 3, "REJECTION_CLOSE"), (4, 3, "FULL_CANDLE")]
    assert d[0].wick_pct >= 70 and d[0].strong_wick                 # 6/7.5 = 80% lower wick


def test_a_plain_candle_after_the_rejection_is_not_a_trigger():
    """The old two-candle rule let ANY clean close after a rejection fire. Now the closing candle itself must be
    a 70/30 or a momentum candle."""
    cs = _buy_sequence()[:-1] + [C(4, 4007.5, 4012.5, 4006.0, 4010.0)]   # body 38%, wicks 23% / 38%: no shape
    assert [x.idx for x in find_confirmations(cs, TF.M15, SUP, Side.BUY, ATR)] == [3]


def test_rejection_alone_is_seen_and_fires_only_if_it_closes_beyond():
    cs = _buy_sequence()[:-1]                                  # no confirming candle yet
    one = find_confirmations(cs, TF.M15, SUP, Side.BUY, ATR)  # the 70/30 candle closes cleanly above: it is the signal
    assert len(one) == 1 and one[0].idx == one[0].rejection_idx == 3
    seen = rejection_seen(cs, SUP, Side.BUY, ATR)
    assert seen is not None and seen[1] >= 70
    inside = cs[:3] + [C(3, 4003.5, 4004.5, 4000.2, 4004.4)]   # 70/30 shape but closes INSIDE the zone
    assert find_confirmations(inside, TF.M15, SUP, Side.BUY, ATR) == []
    assert rejection_seen(inside, SUP, Side.BUY, ATR) is not None   # watch state only


def test_confirming_close_inside_zone_does_not_fire():
    cs = _buy_sequence(confirm_close=4005.3)                   # closes above top but within the pip buffer
    assert [x.idx for x in find_confirmations(cs, TF.M15, SUP, Side.BUY, ATR)] == [3]   # only the rejection itself


def test_buy_needs_a_close_strictly_above_and_sell_strictly_below():
    at_top = _buy_sequence()[:-1] + [C(4, 4000.2, 4005.1, 4000.1, 4005.0)]    # momentum shape, closes AT the top
    assert 4 not in [x.idx for x in find_confirmations(at_top, TF.M15, SUP, Side.BUY, ATR)]
    sell = [C(0, 4070.0, 4081.0, 4069.0, 4080.0), C(1, 4080.0, 4091.0, 4079.0, 4090.0),
            C(2, 4096.0, 4104.0, 4095.5, 4103.0),
            C(3, 4104.8, 4104.9, 4099.9, 4100.0)]                            # full red, closes AT the bottom
    assert find_confirmations(sell, TF.M15, RES, Side.SELL, ATR) == []


# ---------------------------------------------------------------- engulfing is not a third trigger
def test_engulfing_counts_only_when_it_is_one_of_the_two_shapes():
    base = [C(0, 4030.0, 4031.0, 4019.0, 4020.0), C(1, 4020.0, 4021.0, 4009.0, 4010.0)]
    prev = C(2, 4009.0, 4009.5, 4001.0, 4002.0)                # red candle dipping into the zone
    good = C(3, 4001.8, 4013.0, 4001.5, 4012.0)                # engulfs, full green body, closes near its high
    wicky = C(3, 4001.8, 4015.0, 4001.5, 4012.0)               # engulfs + closes above, but 22% upper wick
    bad = C(3, 4001.8, 4010.0, 4001.5, 4009.4)                 # engulfs but most of body is inside the zone
    t = find_confirmations(base + [prev, good], TF.M15, SUP, Side.BUY, ATR)
    assert [x.kind for x in t] == ["FULL_CANDLE"]
    assert find_confirmations(base + [prev, wicky], TF.M15, SUP, Side.BUY, ATR) == []
    assert find_confirmations(base + [prev, bad], TF.M15, SUP, Side.BUY, ATR) == []


def test_sell_mirror_at_resistance():
    cs = [C(0, 4070.0, 4081.0, 4069.0, 4080.0), C(1, 4080.0, 4091.0, 4079.0, 4090.0),
          C(2, 4090.0, 4096.0, 4089.0, 4095.0),
          C(3, 4097.5, 4104.5, 4096.0, 4096.5),                # 70/30: 82% upper wick into resistance
          C(4, 4096.5, 4097.0, 4089.5, 4090.0)]                # full red momentum, closes near its low
    t = find_confirmations(cs, TF.M15, RES, Side.SELL, ATR)
    assert [(x.idx, x.kind, x.side) for x in t] == [(3, "REJECTION_CLOSE", Side.SELL), (4, "FULL_CANDLE", Side.SELL)]


# ---------------------------------------------------------------- answer 5: lenient cross-TF
def test_cross_tf_lenient_check():
    exec_close = 5 * 900
    held = [Candle(1800 * 2, 4010.0, 4013.0, 4006.0, 4011.0)]                       # M30 closed at 5400 above zone
    assert cross_tf_check(held, TF.M30, SUP, Side.BUY, exec_close)["ok"]
    back = [Candle(1800 * 2, 4010.0, 4013.0, 4001.0, 4003.0)]                       # M30 closed back inside
    assert not cross_tf_check(back, TF.M30, SUP, Side.BUY, exec_close)["ok"]
    pending = cross_tf_check([Candle(0, 1, 1, 1, 1)], TF.M30, SUP, Side.BUY, exec_close)
    assert pending["ok"] and not pending["checked"]                                  # still forming: passes


def test_close_back_inside_before_tp1_invalidates():
    plan = TradePlan(Side.BUY, 4012.0, 4002.5, 4000.0, 4040.0, 4050.0, 2.3, 3.2, False, "")
    cs = _buy_sequence() + [C(5, 4012.0, 4013.0, 4003.0, 4004.0)]                  # closes back in the zone
    assert _outcome(plan, cs, 4, SUP) is SetupState.INVALIDATED
    ok = _buy_sequence() + [C(5, 4012.0, 4041.0, 4010.0, 4039.0)]
    assert _outcome(plan, ok, 4, SUP) is SetupState.TP1_HIT
