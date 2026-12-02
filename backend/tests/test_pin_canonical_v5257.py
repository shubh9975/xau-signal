"""v5.25.7 REVIEW F4 (approved): ONE canonical pin (engine/pin.py) for the level engine and the mode engine:
wick >= 50% of the range, >= 2x the opposite wick, body <= 35%. The momentum rule (body >= 70%) is unchanged."""
from __future__ import annotations

import pytest

from app.engine.confirmation import rejection_wick, trigger_shape
from app.engine.entities import Candle, Side, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import candle_direction
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.pin import pin_wick_pct

SUP = Zone(id="s", tf=TF.H1, top=4005.0, bottom=4000.0, state=ZoneState.VALID, touches=[None] * 3, pokes=0, breaks=0,
           first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)
RES = Zone(id="r", tf=TF.H1, top=4100.0, bottom=4095.0, state=ZoneState.VALID, touches=[None] * 3, pokes=0, breaks=0,
           first_touch_ts=0, last_touch_idx=0, role=ZoneRole.RESISTANCE)


def _kind(c: Candle, z: Zone):
    d = candle_direction(c, z)
    return d[1] if d else None


def _shape(wick: float):
    """Range 100: the defending wick is `wick`%, the body min(35, 100 - wick)%, the far wick the rest (so wick >= 2x far wick and body <= 35)."""
    body = min(35.0, 100.0 - wick)
    far = 100.0 - wick - body
    return body, far


def buy(wick: float) -> Candle:      # low 4000, range 100: green, defending wick below
    body, _ = _shape(wick)
    return Candle(0, 4000.0 + wick, 4100.0, 4000.0, 4000.0 + wick + body)


def sell(wick: float) -> Candle:     # high 4100, range 100: red, defending wick above
    body, _ = _shape(wick)
    return Candle(0, 4100.0 - wick, 4100.0, 4000.0, 4100.0 - wick - body)


@pytest.mark.parametrize("w", [50.0, 55.0, 60.0, 65.0, 69.0])
def test_50_to_69_pct_pins_are_pins_in_both_engines(w):
    b, s = buy(w), sell(w)
    assert pin_wick_pct(b, Side.BUY) == pytest.approx(w, abs=0.1) and pin_wick_pct(s, Side.SELL) == pytest.approx(w, abs=0.1)
    assert candle_direction(b, SUP) == (Side.BUY, "REJECTION_CLOSE") and candle_direction(s, RES) == (Side.SELL, "REJECTION_CLOSE")   # level engine
    assert trigger_shape(b, Side.BUY, P)[0] == "WICK_70_30" and trigger_shape(s, Side.SELL, P)[0] == "WICK_70_30"                      # mode engine
    assert rejection_wick(b, SUP, Side.BUY, 0.6) == pytest.approx(w, abs=0.1)
    assert rejection_wick(s, RES, Side.SELL, 0.6) == pytest.approx(w, abs=0.1)


@pytest.mark.parametrize("w", [30.0, 40.0, 49.0])
def test_under_50_pct_is_not_a_pin_in_either_engine(w):
    b, s = buy(w), sell(w)
    assert pin_wick_pct(b, Side.BUY) is None and pin_wick_pct(s, Side.SELL) is None
    assert trigger_shape(b, Side.BUY, P) is None and trigger_shape(s, Side.SELL, P) is None
    assert rejection_wick(b, SUP, Side.BUY, 0.6) is None and rejection_wick(s, RES, Side.SELL, 0.6) is None
    assert _kind(b, SUP) != "REJECTION_CLOSE" and _kind(s, RES) != "REJECTION_CLOSE"     # a plain close beyond the band is FULL_CANDLE (blocked by REJECTION_ONLY), never a pin


def test_the_2x_and_body_conditions_still_apply_in_both_engines():
    far = Candle(0, 4055.0, 4100.0, 4000.0, 4060.0)          # 55% lower wick, but 40% far wick (< 2x): not a pin
    assert pin_wick_pct(far, Side.BUY) is None and trigger_shape(far, Side.BUY, P) is None
    assert rejection_wick(far, SUP, Side.BUY, 0.6) is None and _kind(far, SUP) != "REJECTION_CLOSE"
    fat = Candle(0, 4055.0, 4100.0, 4000.0, 4095.0)          # 55% lower wick, 40% body (> 35%): not a pin, not momentum
    assert pin_wick_pct(fat, Side.BUY) is None and trigger_shape(fat, Side.BUY, P) is None and rejection_wick(fat, SUP, Side.BUY, 0.6) is None


def test_both_engines_share_one_definition_and_the_old_70_rule_is_gone():
    assert P.rejection_min_wick_pct == 50.0
    import app.engine.level_signals as ls, app.engine.pin as pin
    assert (ls.PIN_WICK, ls.PIN_WICK_X, ls.PIN_BODY) == (pin.PIN_WICK, pin.PIN_WICK_X, pin.PIN_BODY) == (0.50, 2.0, 0.35)


def test_momentum_rule_is_unchanged():
    assert __import__("app.engine.level_signals", fromlist=["x"]).MOMENTUM_BODY == 0.70 and P.full_candle_body_pct == 70.0
    green = Candle(0, 4001.0, 4010.5, 4000.5, 4010.0)       # body 95%, far wick 5%
    assert trigger_shape(green, Side.BUY, P)[0] == "MOMENTUM"
    soft = Candle(0, 4003.0, 4010.0, 4000.0, 4008.0)        # body 50%: neither pin nor momentum
    assert trigger_shape(soft, Side.BUY, P) is None
