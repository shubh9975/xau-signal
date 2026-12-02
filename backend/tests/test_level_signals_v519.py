"""v5.19 zone/marked-level + closed-candle confirmations: the three reference situations, built from synthetic H1 candles."""
from app.engine.entities import Candle, Side, TF, Zone, ZoneState
from app.engine.level_signals import SCAN_TFS, marked_zone, scan_level_signals

H = 3600
T0 = 1_795_000_000 // H * H


def bars(spec, tf_s=H):
    """spec = [(o, h, l, c), ...] oldest first; a quiet lead-in of 40 bars gives the engine something to read."""
    lead = [Candle(T0 + i * tf_s, 3600.0, 3603.0, 3597.0, 3600.0) for i in range(40)]
    return lead + [Candle(T0 + (40 + i) * tf_s, *row) for i, row in enumerate(spec)]


def run(cs, level, now_extra=2):
    now = cs[-1].ts + H * now_extra
    return scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": level}], now)


def test_pin_below_the_line_closing_above_is_a_buy():
    # pin through 3,532.107 (70/30: 80% lower wick) that closes above it; the stop just beyond the wick is <= $17
    cs = bars([(3538.0, 3540.0, 3530.0, 3539.0)])
    sigs = run(cs, 3532.107)
    assert [s["side"] for s in sigs] == ["BUY"] and sigs[0]["tf"] == "H1" and sigs[0]["source"] == "MARKED"
    s = sigs[0]
    assert s["entry"] == 3539.0 and 10.0 <= s["entry"] - s["sl"] <= 17.0       # SL inside $10-$17
    assert s["rr1"] >= 2.0 and s["counts"] is True


def test_wick_into_the_level_with_a_close_still_inside_gives_no_signal():
    cs = bars([(3540.0, 3545.0, 3520.0, 3531.5)])                              # closes BELOW the line: never a BUY
    assert all(s["side"] != "BUY" for s in run(cs, 3532.107))
    far = bars([(3600.0, 3604.0, 3596.0, 3602.0)])                             # nowhere near the line: nothing
    assert run(far, 3532.107) == []


def test_v5232_selling_pin_closing_above_the_marked_line_is_still_a_sell():
    # v5.23.2: pin-first RESTORED on marked levels — the pin's rejection decides even if the close
    # is a fraction past the line (v5.23.1 wrongly applied the band close-side gate to marked lines).
    cs = bars([(3672.0, 3682.0, 3671.5, 3672.8)])                              # 88% upper wick, close 0.23 ABOVE the line
    sigs = run(cs, 3672.568)
    assert [s["side"] for s in sigs] == ["SELL"] and sigs[0]["kind"] == "REJECTION_CLOSE"


def test_v523b_selling_pin_closing_below_the_marked_line_is_a_sell():
    cs = bars([(3672.3, 3682.0, 3671.5, 3672.0)])                              # same pin, close 0.57 BELOW the line
    sigs = run(cs, 3672.568)
    assert [s["side"] for s in sigs] == ["SELL"] and sigs[0]["kind"] == "REJECTION_CLOSE"
    assert sigs[0]["sl"] > 3682.0                                              # stop sits beyond the pin's wick extreme


def test_v5232_buying_pin_closing_below_the_marked_line_is_still_a_buy():
    # v5.23.2: pin-first RESTORED on marked levels (see the selling-pin test above).
    cs = bars([(3533.0, 3533.5, 3523.0, 3531.9)])                              # long lower wick, close 0.2 BELOW the line
    sigs = run(cs, 3532.107)
    assert [s["side"] for s in sigs] == ["BUY"] and sigs[0]["kind"] == "REJECTION_CLOSE"


def test_v523b_forming_candle_is_dropped_even_if_passed_in():
    cs = bars([(3672.3, 3682.0, 3671.5, 3672.0)])
    out = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": 3672.568}], cs[-1].ts + 600)
    assert all(s["ts"] != cs[-1].ts for s in out)                              # 10 min into the 1h candle: not read


def test_candle_with_no_pin_and_small_body_follows_the_plain_close():
    from app.engine.level_signals import candle_direction
    z = marked_zone(3672.568)
    assert candle_direction(Candle(0, 3676.96, 3682.05, 3672.42, 3679.29), z)[0] is Side.BUY      # upper wick only 29%: not a pin
    from dataclasses import replace
    wide = replace(z, top=3675.0, bottom=3670.0)
    assert candle_direction(Candle(0, 3672.0, 3673.0, 3671.0, 3672.3), wide) is None              # no pin, close inside a real zone


def test_plain_close_just_above_the_line_counts_in_plain_close_mode():
    cs = bars([(3535.0, 3536.0, 3529.0, 3535.5)])                              # wick through, plain close above, small body
    assert [s["side"] for s in run(cs, 3532.107)] == ["BUY"]


def test_v5232_full_body_momentum_candle_through_the_line_is_a_signal():
    # v5.23.2: true momentum (body >= 70%) now signals in scan AND live ladder alike.
    # Plain closes (small body) stay rejection-only in scan — see _is_momentum.
    cs = bars([(3680.0, 3681.0, 3668.0, 3669.0)])                              # 85% body, no pin: momentum SELL
    sigs = run(cs, 3672.568)
    assert [s["side"] for s in sigs] == ["SELL"] and sigs[0]["kind"] == "FULL_CANDLE"
    assert 10.0 <= sigs[0]["sl"] - sigs[0]["entry"] <= 17.0 and sigs[0]["rr1"] >= 2.0 and sigs[0]["counts"] is True


def test_unclosed_candle_never_signals():
    cs = bars([(3551.36, 3556.36, 3515.78, 3548.78)])
    now = cs[-1].ts + 600                                                      # only 10 minutes into the candle
    out = scan_level_signals({TF.H1: cs[:-1]}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": 3532.107}], now)
    assert out == []                                                           # the engine only ever receives CLOSED bars


def test_pin_whose_stop_would_exceed_17_dollars_is_clamped_to_17():
    cs = bars([(3551.36, 3556.36, 3515.78, 3548.78)])                          # the stop beyond that wick needs ~$34
    sigs = run(cs, 3532.107)                                                   # approved: clamped to the $17 cap
    assert sigs and all(s["sl_clamped"] and s["risk_usd"] == 17.0 for s in sigs)
    assert all(s["sl_structural_usd"] > 17 and "clamped" in s["note"] for s in sigs)


def test_only_one_signal_per_utc_day_counts():
    a = (3538.0, 3540.0, 3530.0, 3539.0)
    cs = bars([a, (3600.0, 3601.0, 3590.0, 3600.0), (3538.5, 3540.5, 3530.5, 3539.5)])
    sigs = run(cs, 3532.107)
    day = {s["close_ts"] // 86400 for s in sigs}
    for d in day:
        assert sum(1 for s in sigs if s["close_ts"] // 86400 == d and s["counts"]) == 1


def test_marked_level_is_a_zero_width_zone_and_scan_tfs_are_1h_first():
    z = marked_zone(3532.107)
    assert z.top == z.bottom == 3532.107 and z.state is ZoneState.VALID
    assert SCAN_TFS[0] is TF.H1 and set(SCAN_TFS) == {TF.H1, TF.M30, TF.M15, TF.M5}
    assert isinstance(Zone, type) and Side.BUY.value == "BUY"
