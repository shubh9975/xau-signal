"""Golden tests: the engine must reproduce every worked example in the PDF (rule C3)."""
import pytest

from app.engine.candle_score import score
from app.engine.entities import Candle, Control, Side
from app.engine.triggers import engulfing, rejection
from tests.fixtures import candle_from_pct

GOLDEN = [
    # (lower, body, upper, green, expected_buy, expected_control, source)
    (50, 30, 20, True, 80, Control.BUY, "D1 p.5 Shubham: 50+30 = 80% buyers"),
    (20, 30, 50, False, 20, Control.SELL, "D1 p.6 Vivek: 50+30 = 80% sellers"),
    (50, 50, 0, False, 50, Control.NEUTRAL, "D1 p.8 candle C: 50/50 neutral"),
    (80, 20, 0, False, 80, Control.BUY, "D1 p.8 candle B: 80% bullish"),
    (50, 50, 0, True, 100, Control.BUY, "D1 p.8 candle D: 100% bullish"),
    (70, 30, 0, False, 70, Control.BUY, "D1 p.9: 70 wick + 30 red body = 70% buying"),
    (70, 30, 0, True, 100, Control.BUY, "D1 p.9: 70 wick + 30 green body = 100% buying"),
    (5, 20, 75, False, 5, Control.SELL, "D1 p.10: 75 upper + 20 red = 95% selling"),
    (20, 60, 20, False, 20, Control.SELL, "D2 p.11: 20 upper + 60 body = 80% selling"),
    (20, 60, 20, True, 80, Control.BUY, "D4 p.4: 20/60/20 green"),
    (0, 100, 0, False, 0, Control.SELL, "D2 p.13 candle E: 100% seller control"),
]


@pytest.mark.parametrize("lower,body,upper,green,exp_buy,exp_ctrl,src", GOLDEN)
def test_pdf_examples(lower, body, upper, green, exp_buy, exp_ctrl, src):
    r = score(candle_from_pct(lower, body, upper, green))
    assert r.buy_pct == pytest.approx(exp_buy, abs=0.01), src
    assert r.sell_pct == pytest.approx(100 - exp_buy, abs=0.01), src
    assert r.control is exp_ctrl, src


def test_full_control_flag():
    assert score(candle_from_pct(0, 100, 0, False)).full_control
    assert not score(candle_from_pct(20, 60, 20, False)).full_control


def test_weak_rejection_does_not_flip_control():
    """D2 §2: green rejection scoring ~45% buying -> sellers still in control."""
    r = score(candle_from_pct(15, 30, 55, True))       # 15 + 30 = 45% buying
    assert r.buy_pct == pytest.approx(45)
    assert r.control is Control.SELL
    assert not rejection(candle_from_pct(15, 30, 55, True), Side.BUY)


def test_doji_and_zero_range():
    assert score(Candle(0, 100, 100, 100, 100)).control is Control.NEUTRAL
    d = score(Candle(0, 100, 110, 80, 100))             # doji with long lower wick
    assert d.buy_pct == pytest.approx(66.67, abs=0.01)


def test_engulfing_definition():
    prev = Candle(0, 105, 106, 99, 100)                 # red
    bull = Candle(0, 99.8, 107, 99, 106.5)              # green body covers prev body
    assert engulfing(prev, bull) is Side.BUY
    weak = Candle(0, 101, 104, 99, 103)                 # does not cover
    assert engulfing(prev, weak) is None
    prev_g = Candle(0, 100, 106, 99, 105)
    bear = Candle(0, 105.2, 106, 98, 99.5)
    assert engulfing(prev_g, bear) is Side.SELL
