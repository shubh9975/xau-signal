"""v5.13 strict pattern rules: real patterns are detected, fake ones are rejected (all four detectors).

H1 bars, ATR 10 → peak tolerance = min(0.25 × 10, 0.10 % of ~3,680) = $2.50; neckline depth >= $10;
decisive close = close beyond the neckline − $0.50; stale 24 h after the breakout candle closed.
Double bottom / inverse H&S use the exact mirror image of the top/H&S bars.
"""
from app.engine.entities import Candle, Pivot, TF
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.patterns import detect, double, head_shoulders, peak_tol

ATR = 10.0
M = 7380.0                                                   # mirror axis: tops become bottoms at ~3,660–3,700
H = 3600


def C(i, o, h, l, c):
    return Candle(i * H, o, h, l, c)


def mirror(cs):
    return [Candle(c.ts, M - c.o, M - c.l, M - c.h, M - c.c) for c in cs]


def mpv(pv):
    return Pivot(pv.idx, pv.ts, "L" if pv.kind == "H" else "H", M - pv.price, M - pv.body_edge)


# ---- a textbook double top: peaks 3,700 / 3,701 ($1 apart), swing low 3,680 between, close 3,677 below it
DT = [C(0, 3670, 3675, 3668, 3674), C(1, 3674, 3690, 3673, 3689), C(2, 3689, 3700, 3686, 3692),
      C(3, 3692, 3693, 3684, 3686), C(4, 3686, 3687, 3682, 3683), C(5, 3683, 3684, 3680, 3682),
      C(6, 3682, 3692, 3681, 3691), C(7, 3691, 3697, 3690, 3696), C(8, 3696, 3701, 3693, 3694),
      C(9, 3694, 3695, 3685, 3686), C(10, 3686, 3687, 3681, 3682),
      C(11, 3682, 3683, 3676, 3677),                         # decisive CLOSE below 3,680 − 0.50
      C(12, 3677, 3675, 3670, 3671)]                         # still below, not back at the neckline
A, B, Cp = Pivot(2, 2 * H, "H", 3700, 3692), Pivot(5, 5 * H, "L", 3680, 3682), Pivot(8, 8 * H, "H", 3701, 3694)


def test_peak_tolerance_v5256_is_1_2_atr_capped_at_0_45_pct():
    """v5.25.6 (user request) widened 0.25 ATR / 0.10 % (old: $2.50 at ATR 10, $3.68 at the real H4 ATR) so a double top whose peaks are ~$14
    apart on H1 is one level. Old values: peak_tol(10, 3680) = 2.5 and peak_tol(26.78, 3680) = 3.68."""
    assert (P.pattern_equal_tol_atr, P.pattern_equal_tol_pct) == (1.20, 0.45)
    assert peak_tol(ATR, 3680.0, P) == 12.0                                   # ATR 10: 1.2 x ATR
    assert round(peak_tol(26.78, 3680.0, P), 2) == 16.56                      # real H4 ATR: capped at 0.45 % of price
    assert round(peak_tol(13.36, 3625.0, P), 2) == 16.03                      # real H1 ATR (24 Nov): ~$16 -> $14 apart is one level


def test_real_double_top_is_detected_and_broken():
    pt, why = double(DT, TF.H1, A, B, Cp, ATR, P)
    assert pt is not None and pt.type == "DOUBLE_TOP" and pt.status == "CONFIRMED", why
    assert pt.neckline == 3682 and pt.break_ts == 11 * H     # M1: the trough candle's BODY bottom min(3683, 3682), not its wick low 3680
    assert [x.type for x in detect(DT, TF.H1, [A, B, Cp], ATR, [], P)] == ["DOUBLE_TOP"]


def test_real_double_bottom_is_detected_and_broken():
    pt, why = double(mirror(DT), TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt is not None and pt.type == "DOUBLE_BOTTOM" and pt.status == "CONFIRMED", why
    assert pt.neckline == M - 3682                            # M1 mirror: max(open, close) of the trough candle


def test_peaks_14_dollars_apart_are_rejected():
    cs = DT[:8] + [C(8, 3696, 3714, 3693, 3694)] + DT[9:]
    pt, why = double(cs, TF.H1, A, B, Pivot(8, 8 * H, "H", 3714, 3694), ATR, P)
    assert pt is None and "$14.00 apart" in why
    pt, why = double(mirror(cs), TF.H1, mpv(A), mpv(B), mpv(Pivot(8, 8 * H, "H", 3714, 3694)), ATR, P)
    assert pt is None and "$14.00 apart" in why


def test_a_wick_through_the_neckline_is_not_a_break():
    cs = DT[:11] + [C(11, 3682, 3683, 3670, 3682.2)]         # wick to 3,670, CLOSE 3,682.2 above the neckline (3,682 body edge - 0.50 buffer)
    pt, why = double(cs, TF.H1, A, B, Cp, ATR, P)
    assert pt is not None and pt.status == "FORMING" and pt.break_ts is None and "wick does not count" in why
    pt, _ = double(mirror(cs), TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt.status == "FORMING"


def test_a_stale_broken_pattern_is_rejected():
    far = [C(13 + k, 3660 - k, 3662 - k, 3650 - k, 3652 - k) for k in range(25)]   # 25 more hours, far below
    pt, why = double(DT + far, TF.H1, A, B, Cp, ATR, P)
    assert pt is None and why.startswith("stale")
    assert detect(DT + far, TF.H1, [A, B, Cp], ATR, [], P) == []
    pt, why = double(mirror(DT + far), TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt is None and why.startswith("stale")


def test_no_clear_swing_low_between_the_peaks_is_rejected():
    shallow = Pivot(5, 5 * H, "L", 3695, 3696)               # only $5 below the peaks (< 1 ATR)
    pt, why = double(DT, TF.H1, A, shallow, Cp, ATR, P)
    assert pt is None and "no clear swing low" in why


def test_close_back_above_the_neckline_fails_the_pattern():
    cs = DT + [C(13, 3671, 3690, 3670, 3688)]                # closes back above 3,680 + retest band
    pt, why = double(cs, TF.H1, A, B, Cp, ATR, P)
    assert pt is not None and pt.status == "FALSE" and "closed back above" in why
    assert pt.break_ts == 11 * H                            # it did break first — then failed, and says so


def test_retest_state_when_price_returns_to_the_neckline():
    cs = DT + [C(13, 3671, 3679, 3670, 3676)]                # high back at the neckline, close still below
    pt, _ = double(cs, TF.H1, A, B, Cp, ATR, P)
    assert pt.status == "CONFIRMED" and pt.at_neckline is True


# ---- head & shoulders: shoulders 3,700 / 3,701, head 3,720, troughs 3,680 / 3,681, close below the neckline
HS = [C(0, 3670, 3675, 3668, 3674), C(1, 3674, 3700, 3673, 3690), C(2, 3690, 3691, 3680, 3682),
      C(3, 3682, 3705, 3681, 3703), C(4, 3703, 3720, 3700, 3705), C(5, 3705, 3706, 3684, 3685),
      C(6, 3685, 3686, 3681, 3683), C(7, 3683, 3701, 3682, 3695), C(8, 3695, 3696, 3683, 3684),
      C(9, 3684, 3685, 3674, 3675), C(10, 3675, 3676, 3668, 3670)]
HP = [Pivot(1, H, "H", 3700, 3690), Pivot(2, 2 * H, "L", 3680, 3682), Pivot(4, 4 * H, "H", 3720, 3705),
      Pivot(6, 6 * H, "L", 3681, 3683), Pivot(7, 7 * H, "H", 3701, 3695)]


def test_real_head_and_shoulders_and_inverse_are_detected():
    pt, why = head_shoulders(HS, TF.H1, *HP, ATR, P)
    assert pt is not None and pt.type == "HEAD_SHOULDERS" and pt.status == "CONFIRMED" and pt.break_ts == 9 * H, why
    pt, why = head_shoulders(mirror(HS), TF.H1, *[mpv(x) for x in HP], ATR, P)
    assert pt is not None and pt.type == "INV_HEAD_SHOULDERS" and pt.status == "CONFIRMED", why


def test_fake_head_and_shoulders_are_rejected():
    lopsided = HP[:4] + [Pivot(7, 7 * H, "H", 3714, 3695)]   # right shoulder $14 above the left
    cs = HS[:7] + [C(7, 3683, 3714, 3682, 3695)] + HS[8:]
    pt, why = head_shoulders(cs, TF.H1, *lopsided, ATR, P)
    assert pt is None and "$14.00 apart" in why
    pt, why = head_shoulders(mirror(cs), TF.H1, *[mpv(x) for x in lopsided], ATR, P)
    assert pt is None and "$14.00 apart" in why
    no_close = HS[:9] + [C(9, 3684, 3685, 3670, 3683)]       # only a wick under the neckline
    pt, _ = head_shoulders(no_close, TF.H1, *HP, ATR, P)
    assert pt.status == "FORMING" and pt.break_ts is None
    far = [C(11 + k, 3660 - k, 3662 - k, 3650 - k, 3652 - k) for k in range(25)]
    pt, why = head_shoulders(HS + far, TF.H1, *HP, ATR, P)
    assert pt is None and why.startswith("stale")


def test_a_pattern_never_contradicts_itself():
    cases = [DT, DT[:11] + [C(11, 3682, 3683, 3670, 3681)], DT + [C(13, 3671, 3679, 3670, 3676)]]
    for cs in cases:
        for pt in detect(cs, TF.H1, [A, B, Cp], ATR, [], P) + detect(mirror(cs), TF.H1,
                                                                     [mpv(A), mpv(B), mpv(Cp)], ATR, [], P):
            assert pt.status in ("FORMING", "CONFIRMED", "FALSE")
            assert (pt.status == "FORMING") == (pt.break_ts is None)     # forming ⇔ no close beyond the neckline
