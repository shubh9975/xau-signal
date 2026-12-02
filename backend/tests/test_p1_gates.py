"""P1 gates: one trade per day across modes, M5 + M15 confirmation, neckline breakout excluded."""
from app.engine.entities import Candle, Side, SetupState, TF, Trigger, Zone, ZoneRole, ZoneState
from app.engine.neckline import breakout_index, find_neck_confirmation
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.strategy_engine import Context, OpenTrade, StrategyEngine
from tests.test_review_fixes import T0, _cand


def test_one_trade_per_day_across_all_modes():
    eng = StrategyEngine()
    c = _cand()                                           # trigger candle at T0
    day_ts = c.trigger.candle.ts
    assert eng._entry_block("swing", day_ts + 900, day_ts, Context(now=day_ts + 900), "swing:x") is None
    eng.book["intraday"] = OpenTrade(f"intraday:{day_ts}", "intraday", c, day_ts, day_ts)
    msg = eng._entry_block("swing", day_ts + 900, day_ts, Context(now=day_ts + 900), "swing:x")
    assert msg and "Daily cap" in msg                     # another mode, same UTC day → blocked
    assert eng._entry_block("intraday", day_ts + 900, day_ts, Context(now=day_ts + 900),
                            f"intraday:{day_ts}") is None  # the open trade itself is not blocked by itself
    nxt = (day_ts // 86400 + 1) * 86400 + 3600
    assert eng._entry_block("swing", nxt + 900, nxt, Context(now=nxt + 900), "swing:y") is None


ZONE = Zone("s", TF.H1, top=4005.0, bottom=4000.0, state=ZoneState.VALID, touches=[], pokes=0, breaks=0,
            first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)


class _A:
    def __init__(self, candles, atr=3.0):
        self.candles, self.atr = candles, atr


def _buy_confirmation(t0, step):
    """70/30 rejection candle wicking into 4000–4005, then a full green momentum candle (body 85%, closes near its
    high) closing cleanly above: both are valid triggers; the later one is the confirmation used."""
    return [Candle(t0 - 2 * step, 4012, 4013, 4008, 4009), Candle(t0 - step, 4009, 4009.5, 4006, 4007),
            Candle(t0, 4006.5, 4008, 4001, 4007.5), Candle(t0 + step, 4007.5, 4010, 4007.3, 4009.8)]


def test_zone_entry_needs_m5_and_m15():
    eng = StrategyEngine()
    m15 = _buy_confirmation(T0, 900)
    trig = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, m15[-1], 3, None, 0.9, rejection=m15[-2], rejection_idx=2)
    cfg = __import__("app.engine.params", fromlist=["MODES"]).MODES["intraday"]
    flat = [Candle(T0 + i * 300, 4020, 4021, 4019, 4020) for i in range(6)]       # M5 never touched the zone
    ok, _, missing = eng._mtf_confirm(cfg, {TF.M5: _A(flat), TF.M15: _A(m15)}, ZONE, Side.BUY, trig, _A(m15))
    assert not ok and missing == ["M5"]
    m5 = _buy_confirmation(T0 + 900, 300)                                          # M5 confirms inside that M15 bar
    ok, later, missing = eng._mtf_confirm(cfg, {TF.M5: _A(m5), TF.M15: _A(m15)}, ZONE, Side.BUY, trig, _A(m15))
    assert ok and missing == [] and later is None                                  # M15 closed last → it is the entry


def test_neckline_breakout_candle_is_not_the_pullback():
    neck = 4000.0
    piv = 0
    cs = [Candle(piv, 4004, 4005, 4001, 4002),
          Candle(900, 4002, 4001.5, 3994, 3995),          # breakout: closes through the neck (wick touched it)
          Candle(1800, 3995, 3996, 3990, 3991)]
    b = breakout_index(cs, neck, Side.SELL, piv, P)
    assert b == 1
    # the breakout candle itself would "confirm" (tags the neck, closes below) but is excluded
    assert find_neck_confirmation(cs, neck, 1.0, Side.SELL, P, b) is None
    cs.append(Candle(2700, 3992, 4001, 3994, 3995))         # tags the neck and rejects in ONE candle
    assert find_neck_confirmation(cs, neck, 1.0, Side.SELL, P, b) is None      # it cannot be its own pullback
    cs[3] = Candle(2700, 3991, 3999.8, 3990.5, 3998)        # genuine pullback to the neck (no rejection shape)
    cs.append(Candle(3600, 3995.5, 4001, 3994, 3995))       # then a pin (F4 UPDATED: the old row had open 3992 below its low 3994, a 43% body, no longer a pin; now a valid 79% upper wick, 7% body)
    assert find_neck_confirmation(cs, neck, 1.0, Side.SELL, P, b)[0] == 4


def _neck_setup(status, zone_touches, at_neckline=False):
    from app.engine.entities import Pattern, Touch, Trend
    from app.engine.params import MODES
    neck = 4000.0
    m15 = [Candle(i * 900, 4004, 4005, 4001, 4002) for i in range(3)] + [
        Candle(3 * 900, 4002, 4001.5, 3994, 3995),        # breakout
        Candle(4 * 900, 3995, 3999.8, 3994.5, 3998),     # pullback to the neck
        Candle(5 * 900, 3993, 4001, 3994, 3995)]          # then a 70/30 rejection below the neck
    m5 = [Candle(2700 + i * 300, c.o, c.h, c.l, c.c) for i, c in enumerate(m15)]   # same shapes on 5m, after the
                                                                                   # pattern's last pivot (900)
    pt = Pattern("DOUBLE_TOP", TF.H1, Side.SELL, status, {"top1": 4010, "top2": 4010}, [0, 900], neck)
    pt.at_neckline = at_neckline
    z = Zone("res", TF.H1, top=4001.0, bottom=3999.0, state=ZoneState.VALID,
             touches=[Touch(i, i, "below") for i in range(zone_touches)], pokes=0, breaks=0, first_touch_ts=0,
             last_touch_idx=0, role=ZoneRole.RESISTANCE)
    eng = StrategyEngine()
    out = eng._neck_candidates(MODES["intraday"], Trend.DOWN, {TF.M5: _A(m5, 3.0), TF.M15: _A(m15, 3.0)}, [],
                               [pt], 3997.5, Context(now=6 * 900), {TF.H1: [z]})
    return out[0], pt


def test_neckline_entry_needs_retest_and_3_touch_zone():
    c, pt = _neck_setup("CONFIRMED", 3, at_neckline=True)
    assert c.trigger is not None and pt.entry_state == "ENTRY_CONFIRMED"
    c, pt = _neck_setup("CONFIRMED", 2, at_neckline=True)       # neckline only at a 2-touch zone → watch only
    assert c.trigger is None and "3-touch" in pt.note
    c, pt = _neck_setup("CONFIRMED", 3)                         # break without a genuine retest → no entry
    assert c.trigger is None and pt.entry_state != "ENTRY_CONFIRMED"
