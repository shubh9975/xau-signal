"""v5.22 LIVE ladder: 5m first, else wait for 15m, 30m, 1h. Higher timeframes that agree (above all with a pin) raise
the confidence; an opposite higher-TF pin lowers it and can flip the direction. Only LIVE visits are returned."""
from app.engine.entities import Candle, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import live_signals

H = 3600
T0 = 1_795_000_000 // H * H
LEVEL = 3672.568
ATR = {TF.M5: 4.0, TF.M15: 6.0, TF.M30: 8.0, TF.H1: 12.0}


def lead(tf: TF, n: int, end: int) -> list[Candle]:
    """quiet bars far ABOVE the level (no touch), ending right before `end`"""
    s = tf.seconds
    return [Candle(end - (n - i) * s, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(n)]


def run(cbt, now, price=3669.0, zones=(), marked=LEVEL):
    mk = [{"tf": "H1", "price": marked}] if marked else []
    return live_signals(cbt, ATR, list(zones), mk, price, now)


TOUCH = T0 + 10 * H                                                  # the 5m candle that tags the level
SELL_CLOSE_5M = Candle(TOUCH, 3676.0, 3676.5, 3668.0, 3669.0)          # tags 3,672.568, closes clearly below


def test_5m_close_below_the_level_is_a_live_sell():
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M]}
    now = TOUCH + 300 + 20
    [s] = run(cbt, now)
    assert s["state"] == "CONFIRMED" and s["side"] == "SELL" and s["tf"] == "M5" and s["live"]
    assert s["confidence"] == 40 and s["conf_label"] == "LOW"
    rows = {r["tf"]: r for r in s["ladder"]}
    assert rows["M5"]["status"] == "CLOSE" and rows["M5"]["side"] == "SELL"
    assert rows["M15"]["status"] == "WAITING" and rows["M15"]["next_close"] == TOUCH + 900   # waiting for the 15m close
    assert s["sl"] > s["entry"] and 10 <= s["sl"] - s["entry"] <= 17                        # locked risk numbers


def test_15m_bearish_pin_at_the_same_visit_raises_confidence():
    pin15 = Candle(TOUCH, 3670.0, 3676.5, 3668.5, 3669.5)               # 81% upper wick, 6% body: selling pin
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M, Candle(TOUCH + 300, 3669, 3670, 3668, 3669),
                                             Candle(TOUCH + 600, 3669, 3670, 3668, 3669.5)],
           TF.M15: lead(TF.M15, 20, TOUCH) + [pin15]}
    [s] = run(cbt, TOUCH + 900 + 20)
    assert s["side"] == "SELL" and s["tf"] == "M5"                     # 5m gave the signal first
    assert s["confidence"] == 40 + 15 and s["conf_label"] == "MEDIUM"   # 15m pin agrees: boost
    m15 = {r["tf"]: r for r in s["ladder"]}["M15"]
    assert m15["status"] == "PIN" and m15["upper_pct"] == 81 and m15["body_pct"] == 6   # % of the higher-TF candle


def test_only_one_live_signal_the_area_price_is_at():
    other = 3600.0                                                     # second marked level, visited earlier
    old = Candle(TOUCH - 2 * H, 3604.0, 3605.0, 3598.0, 3599.0)
    m5 = lead(TF.M5, 10, TOUCH - 2 * H) + [old] + [Candle(TOUCH - 2 * H + k * 300, 3690, 3691, 3689, 3690) for k in range(1, 24)]
    cbt = {TF.M5: m5 + [SELL_CLOSE_5M]}
    out = live_signals(cbt, ATR, [], [{"tf": "H1", "price": LEVEL}, {"tf": "H1", "price": other}], 3669.0, TOUCH + 320)
    assert len(out) == 1 and out[0]["zone_top"] == LEVEL


def test_no_5m_confirmation_waits_for_15m():
    z = Zone(id="z", tf=TF.M30, top=3675.0, bottom=3670.0, state=ZoneState.VALID, touches=[None] * 3, pokes=0,
             breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.IN_ZONE)
    inside = Candle(TOUCH, 3673.0, 3674.0, 3671.0, 3672.2)             # no pin, no momentum, closes INSIDE the zone
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [inside]}
    [s] = run(cbt, TOUCH + 320, price=3672.0, zones=[z], marked=None)
    assert s["state"] == "WAITING" and s["side"] is None
    assert s["waiting_for"] == "M15" and s["waiting_until"] == TOUCH + 900


def test_opposite_1h_pin_flips_the_direction_longer_tf_is_stronger():
    h1_pin = Candle(TOUCH, 3680.0, 3681.0, 3668.0, 3679.5)             # buying pin: 88% lower wick at the level
    m5 = lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M] + [Candle(TOUCH + k * 300, 3679, 3680, 3678, 3679.5) for k in range(1, 12)]
    cbt = {TF.M5: m5, TF.H1: lead(TF.H1, 10, TOUCH) + [h1_pin]}
    [s] = run(cbt, TOUCH + H + 20, price=3679.5)
    assert s["side"] == "BUY" and s["tf"] == "H1" and s["state"] == "CONFLICT"
    assert s["confidence"] == 70 + 10 - 10                             # 1h pin, minus the opposite 5m close


def test_old_visits_are_not_live():
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M] + [Candle(TOUCH + k * 300, 3660, 3661, 3659, 3660) for k in range(1, 80)]}
    assert run(cbt, TOUCH + 6 * H, price=3660.0) == []                  # confirmed > 4 h ago: history, not live


def test_stopped_signal_leaves_the_live_view():
    # v5.25.7 F7 note: unchanged and still valid. The stopping candle here re-touches the level, so the ladder re-reads it (a new BUY) and no SELL stays.
    # A stop / TP1 candle that does NOT re-touch the area now leaves a terminal SL_HIT / TP1_HIT row: tests/test_terminal_rows_v5257.py.
    after = [Candle(TOUCH + 300, 3669, 3690, 3668, 3689)]               # trades straight through the stop
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M] + after}
    assert all(s["state"] == "WAITING" or s["side"] != "SELL" for s in run(cbt, TOUCH + 620, price=3689.0))


# ---- v5.25.7 review: the live ladder follows the same confirmation rules as the scan --------------------------------------------
def test_plain_close_beyond_a_marked_level_is_not_a_live_signal():
    # 56% body, not a pin (body > 35%), not momentum (body < 70%): the scan blocks it under REJECTION_ONLY,
    # so the ladder must too (it used to confirm a plain close as a FULL_CANDLE BUY/SELL).
    plain = Candle(TOUCH, 3674.0, 3677.0, 3668.0, 3669.0)
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [plain]}
    [s] = run(cbt, TOUCH + 320)
    assert s["state"] == "WAITING" and s["side"] is None
    assert s["waiting_for"] == "M15" and s["waiting_until"] == TOUCH + 900


def test_pin_off_the_h1_band_inside_a_wider_h4_band_confirms_from_the_h1_band():
    # the H1 support 3601-3612 sits inside the H4 support 3595-3630: one merged area 3595-3630. A buying pin
    # closing at 3613 is above the H1 top but inside the merged area: judged off the H1 band it confirms.
    h1z = Zone(id="h1", tf=TF.H1, top=3612.0, bottom=3601.0, state=ZoneState.VALID, touches=[None] * 3, pokes=0,
               breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)
    h4z = Zone(id="h4", tf=TF.H4, top=3630.0, bottom=3595.0, state=ZoneState.VALID, touches=[None] * 3, pokes=0,
               breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)
    # v5.25.7 F8 UPDATE: the pin now OPENS at 3612.5, above the H1 band top 3612 (it used to open at 3611, inside the band, which F8 refuses). Wick, close and the SL are unchanged.
    pin = Candle(TOUCH, 3612.5, 3613.5, 3601.5, 3613.0)               # buying pin: 92% lower wick, 4% body
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [pin]}
    [s] = run(cbt, TOUCH + 320, price=3613.0, zones=[h1z, h4z], marked=None)
    assert s["state"] == "CONFIRMED" and s["side"] == "BUY" and s["tf"] == "M5"
    assert s["entry"] == 3613.0 and s["sl"] == 3600.7                   # stop beyond the pin's own wick (3601.5 - 0.80)
    assert s["zone_top"] == 3630.0 and s["zone_bottom"] == 3595.0       # the card still shows the merged area
    assert s["counts"] is True


def test_stale_live_confirmation_never_takes_the_days_slot():
    # an M5 confirmation older than its 1 h staleness limit is shown but counts=False, with the reason in `gate`.
    cbt = {TF.M5: lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M]}
    [s] = run(cbt, TOUCH + 2 * H + 20)                                  # confirmed ~2 h ago, still inside the 4 h hold
    assert s["state"] == "CONFIRMED" and s["side"] == "SELL"
    assert s["counts"] is False and s["gate"] is not None and "stale" in s["gate"]


# ---- v5.25.7 A5-F6 (approved): an active CONFIRMED read outranks a WAITING area; display order only ---------------------------------
def _two_areas(price_candle):
    """A: marked 3672.568, confirmed SELL at TOUCH (price has since left it). B: marked 3650, visited now by `price_candle`."""
    m5 = lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M]
    m5 += [Candle(TOUCH + 300 * k, 3669, 3670, 3668.5, 3669) for k in range(1, 12)]
    t = TOUCH + 300 * 12
    m5 += [Candle(t, 3655, 3655.5, 3651.0, 3654.0), price_candle(t + 300)]
    return live_signals({TF.M5: m5}, ATR, [], [{"tf": "H1", "price": LEVEL}, {"tf": "H1", "price": 3650.0}], 3650.0, t + 620)


def test_waiting_area_at_price_never_hides_a_confirmed_signal_at_a_just_left_zone():
    [s] = _two_areas(lambda t: Candle(t, 3650.6, 3651.2, 3649.9, 3650.5))       # B: tags the level, no confirming candle yet
    assert s["state"] == "CONFIRMED" and s["side"] == "SELL" and s["zone_top"] == LEVEL
    assert s["at_zone_now"] is False                                            # price already left it: still the one shown
    assert s["tradeable"] is True and s["entry"] == 3669.0 and s["sl"] == 3679.0   # the signal itself is unchanged (staleness, not order, decides counts)


def test_confirmed_at_price_still_wins_and_a_waiting_area_is_shown_when_nothing_is_confirmed():
    [s] = _two_areas(lambda t: Candle(t, 3650.4, 3651.0, 3649.8, 3650.0))       # B confirms too (close below the level)
    assert s["state"] == "CONFIRMED" and s["zone_top"] == 3650.0 and s["at_zone_now"] is True   # both confirmed: price-at-zone first
    only_wait = live_signals({TF.M5: lead(TF.M5, 40, TOUCH) + [Candle(TOUCH, 3674.0, 3677.0, 3668.0, 3669.0)]},
                             ATR, [], [{"tf": "H1", "price": LEVEL}], 3669.0, TOUCH + 320)
    assert [x["state"] for x in only_wait] == ["WAITING"]                        # a WAITING area is still shown when nothing is confirmed
