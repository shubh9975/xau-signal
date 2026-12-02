"""v5.23: v12/v15 close-outside rule in the level-signal paths (scan + live ladder).

A pin/momentum candle that closes INSIDE a real zone band is a false consideration: no signal.
BUY needs a close above the band top, SELL a close below the band bottom. Marked levels are
zero-width lines, so the user-approved pin-first rule stands there unchanged (covered by the
v5.19 "even if it closes above/below the line" tests)."""
from app.engine.entities import Candle, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import candle_direction, live_signals, scan_level_signals

H = 3600
T0 = 1_795_000_000 // H * H
ATR = {TF.H1: 25.0, TF.M5: 4.0, TF.M15: 6.0, TF.M30: 8.0}


def band(tf, top, bottom):
    return Zone(id=f"z-{tf.value}-{bottom}", tf=tf, top=top, bottom=bottom, state=ZoneState.VALID,
                touches=[None] * 3, pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.IN_ZONE)


def bars(spec, tf_s=H):
    lead = [Candle(T0 + i * tf_s, 3600.0, 3603.0, 3597.0, 3600.0) for i in range(40)]
    return lead + [Candle(T0 + (40 + i) * tf_s, *row) for i, row in enumerate(spec)]


def test_buying_pin_closing_inside_a_support_band_is_no_signal():
    z = band(TF.H1, 3540.0, 3530.0)
    pin = Candle(0, 3538.0, 3539.0, 3528.0, 3535.0)   # 64% lower wick, 27% body: a buying pin, close INSIDE
    assert candle_direction(pin, z) is None
    cs = bars([(3538.0, 3539.0, 3528.0, 3535.0)])
    assert scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [z], [], cs[-1].ts + 2 * H) == []


def test_selling_pin_closing_inside_a_resistance_band_is_no_signal():
    z = band(TF.H1, 3682.0, 3672.0)
    pin = Candle(0, 3674.0, 3682.0, 3673.0, 3675.0)   # 78% upper wick, 11% body: a selling pin, close INSIDE
    assert candle_direction(pin, z) is None
    cs = bars([(3674.0, 3682.0, 3673.0, 3675.0)])
    assert scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [z], [], cs[-1].ts + 2 * H) == []


def test_pin_closing_outside_the_band_still_signals_both_sides():
    z_sup = band(TF.H1, 3540.0, 3530.0)
    cs = bars([(3541.0, 3542.0, 3528.0, 3541.5)])     # buying pin, close ABOVE the band top
    sigs = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [z_sup], [], cs[-1].ts + 2 * H)
    assert [s["side"] for s in sigs] == ["BUY"] and sigs[0]["kind"] == "REJECTION_CLOSE"
    assert 10.0 <= sigs[0]["entry"] - sigs[0]["sl"] <= 17.0 and sigs[0]["rr1"] >= 2.0
    z_res = band(TF.H1, 3682.0, 3672.0)
    cs = bars([(3671.0, 3682.0, 3670.0, 3670.5)])     # selling pin, close BELOW the band bottom
    sigs = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [z_res], [], cs[-1].ts + 2 * H)
    assert [s["side"] for s in sigs] == ["SELL"] and sigs[0]["kind"] == "REJECTION_CLOSE"
    assert 10.0 <= sigs[0]["sl"] - sigs[0]["entry"] <= 17.0 and sigs[0]["rr1"] >= 2.0


def test_live_ladder_waits_when_the_pin_closes_inside_the_band():
    z = band(TF.M30, 3540.0, 3530.0)
    touch = T0 + 10 * H
    lead = [Candle(touch - (40 - i) * 300, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(40)]
    inside_pin = Candle(touch, 3538.0, 3539.0, 3528.0, 3535.0)   # buying pin, close INSIDE the band
    [s] = live_signals({TF.M5: lead + [inside_pin]}, ATR, [z], [], 3535.0, touch + 320)
    assert s["state"] == "WAITING" and s["side"] is None


def test_live_ladder_confirms_when_the_pin_closes_outside_the_band():
    z = band(TF.M30, 3540.0, 3530.0)
    touch = T0 + 10 * H
    lead = [Candle(touch - (40 - i) * 300, 3690.0, 3691.0, 3689.0, 3690.0) for i in range(40)]
    pin = Candle(touch, 3541.0, 3542.0, 3528.0, 3541.5)          # buying pin, close ABOVE the band top
    [s] = live_signals({TF.M5: lead + [pin]}, ATR, [z], [], 3541.5, touch + 320)
    assert s["state"] == "CONFIRMED" and s["side"] == "BUY" and s["tf"] == "M5"
    assert 10.0 <= s["entry"] - s["sl"] <= 17.0 and s["rr1"] >= 2.0
