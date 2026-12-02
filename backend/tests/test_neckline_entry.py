"""E13: neckline pullback entry needs the break, the pullback and a CLOSED 5m AND 15m confirming candle."""
from app.engine.entities import Candle, Side
from app.engine.neckline import find_neck_confirmation, neck_candle
from app.engine.params import DEFAULT_PARAMS as P

NECK = 4000.0


def C(o, h, l, c, i=0):
    return Candle(i * 900, o, h, l, c)


def test_sell_shapes_70_30_any_colour_and_full_bearish():
    assert neck_candle(C(3996, 4001, 3994, 3995), NECK, Side.SELL, P)[0] == "WICK_70_30"   # red, 71% upper wick
    assert neck_candle(C(3995, 4001, 3994, 3996), NECK, Side.SELL, P)[0] == "WICK_70_30"   # green body allowed
    assert neck_candle(C(3999, 3999.5, 3990, 3990.5), NECK, Side.SELL, P)[0] == "MOMENTUM"  # full red, closes near low
    assert neck_candle(C(3999, 3999.5, 3988, 3990.5), NECK, Side.SELL, P) is None          # red body 74% but 22% lower
                                                                                           # wick: not near its low
    assert neck_candle(C(3999, 4002, 3996, 4001), NECK, Side.SELL, P) is None              # closes above the neck
    assert neck_candle(C(3999.6, 4000, 3999, 3999.7), NECK, Side.SELL, P) is None          # inside the pip buffer
    assert neck_candle(C(3997, 3999, 3992, 3995), NECK, Side.SELL, P) is None              # neither shape


def test_buy_mirror():
    assert neck_candle(C(4004, 4006, 3999, 4005), NECK, Side.BUY, P)[0] == "WICK_70_30"
    assert neck_candle(C(4001, 4010, 4000.5, 4009.5), NECK, Side.BUY, P)[0] == "MOMENTUM"


def test_needs_pullback_to_the_neckline():
    away = [C(3990, 3992, 3985, 3986, i) for i in range(5)] + [C(3992, 3993, 3984, 3984.5, 5)]
    assert find_neck_confirmation(away, NECK, 1.0, Side.SELL, P) is None                    # never came back
    one = away[:-1] + [C(3996, 4001, 3994, 3995, 5)]           # tags the neck AND rejects in the same candle
    assert find_neck_confirmation(one, NECK, 1.0, Side.SELL, P) is None                     # not its own pullback
    back = away[:-2] + [C(3992, 3999.8, 3991, 3998, 4), C(3996, 4001, 3994, 3995, 5)]       # pullback, then reject
    assert find_neck_confirmation(back, NECK, 1.0, Side.SELL, P)[0] == 5
