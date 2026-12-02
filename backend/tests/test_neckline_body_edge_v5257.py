"""v5.25.7 REVIEW M1 (approved): the double top / bottom neckline is the BODY edge of the single trough pivot candle:
min(open, close) of the lowest-low candle for a double top, max(open, close) of the highest-high candle for a double bottom.
Not the wick extreme, not a multi-candle median. Peak equality, depth and the clear-low rule are still judged on wicks."""
from __future__ import annotations

import pytest

from app.engine.entities import Candle, Pivot, TF
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.patterns import double, trough_neck
from tests.test_patterns_strict import ATR, A, B, Cp, DT, H, M, C, mirror, mpv

BUF = P.clean_close_buffer_usd                                    # 0.50


def _with(idx: int, candle: Candle, base=DT) -> list[Candle]:
    out = list(base)
    out[idx] = candle
    return out


# ---- double top: min(open, close) of the lowest-low trough candle ------------------------------------------------------------------
@pytest.mark.parametrize("o, c, expected", [(3683.0, 3682.0, 3682.0),       # red trough candle: the close is the body bottom
                                            (3682.0, 3684.0, 3682.0)])      # green trough candle: the open is the body bottom
def test_double_top_neckline_is_min_open_close_of_the_trough_candle(o, c, expected):
    cs = _with(5, C(5, o, 3685.0, 3680.0, c))                                # the wick low 3680 is the lowest low between the peaks
    pt, why = double(cs, TF.H1, A, B, Cp, ATR, P)
    assert pt is not None, why
    assert pt.neckline == expected and pt.neckline != B.price == 3680.0     # body edge, not the wick extreme
    assert trough_neck(cs, B, True) == expected


def test_double_top_uses_only_the_trough_candle_not_a_median_or_the_lowest_body_of_its_neighbours():
    # the neighbour (bar 4) has a LOWER body bottom (3681.5) than the trough candle (3682.0) but a higher wick low (3681.4 > 3680)
    cs = _with(4, C(4, 3686.0, 3687.0, 3681.4, 3681.5))
    pt, _ = double(cs, TF.H1, A, B, Cp, ATR, P)
    assert pt.neckline == 3682.0                                            # not 3681.5 (lowest body) and not a median of bars 4-6
    assert pt.neckline not in (3681.5, (3681.5 + 3682.0 + 3681.0) / 3)


# ---- double bottom: max(open, close) of the highest-high trough candle ---------------------------------------------------------------
@pytest.mark.parametrize("o, c, expected_from_original", [(3683.0, 3682.0, 3683.0), (3682.0, 3684.0, 3684.0)])
def test_double_bottom_neckline_is_max_open_close_of_the_trough_candle(o, c, expected_from_original):
    cs = mirror(_with(5, C(5, o, 3685.0, 3680.0, c)))                        # mirrored: the original wick low 3680 becomes the highest high 7380 - 3680
    pt, why = double(cs, TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt is not None and pt.type == "DOUBLE_BOTTOM", why
    mirrored_body_top = M - min(o, c)
    assert pt.neckline == mirrored_body_top == max(cs[5].o, cs[5].c)
    assert pt.neckline != mpv(B).price == M - 3680.0                         # not the wick extreme
    assert trough_neck(cs, mpv(B), False) == mirrored_body_top


def test_double_bottom_uses_only_the_trough_candle():
    cs = mirror(_with(4, C(4, 3686.0, 3687.0, 3681.4, 3681.5)))
    pt, _ = double(cs, TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt.neckline == M - 3682.0 and pt.neckline != M - 3681.5


# ---- confirmation threshold follows the body-edge neckline (close beyond neckline -/+ $0.50; a wick never counts) ------------------------
def test_double_top_confirms_on_a_close_below_the_body_edge_minus_buffer_only():
    neck = 3682.0
    forming = _with(11, C(11, 3682.0, 3683.0, 3670.0, neck - BUF + 0.01))     # wick far below, close $0.49 below the neckline: inside the buffer
    pt, _ = double(forming[:12], TF.H1, A, B, Cp, ATR, P)
    assert pt.status == "FORMING" and pt.needs_close == "1h close below 3,681.50"
    just_above = _with(11, C(11, 3682.0, 3683.0, 3670.0, 3681.6))             # close 3681.6 is above 3681.50: still FORMING (a wick never counts)
    assert double(just_above[:12], TF.H1, A, B, Cp, ATR, P)[0].status == "FORMING"
    confirmed = _with(11, C(11, 3682.0, 3683.0, 3676.0, neck - BUF - 0.01))
    pt, _ = double(confirmed[:12], TF.H1, A, B, Cp, ATR, P)
    assert pt.status == "CONFIRMED" and pt.break_ts == 11 * H and pt.needs_close == ""


def test_a_close_between_the_wick_low_and_the_body_edge_now_confirms_a_double_top():
    # close 3681.0 is above the old wick neckline - 0.50 (3679.50) so it never confirmed before M1; it is $1.00 below the body edge 3682: now it does
    cs = _with(11, C(11, 3682.0, 3683.0, 3680.5, 3681.0))
    pt, _ = double(cs[:12], TF.H1, A, B, Cp, ATR, P)
    assert pt.status == "CONFIRMED" and pt.neckline == 3682.0


def test_double_bottom_confirms_on_a_close_above_the_body_edge_plus_buffer_only():
    neck = M - 3682.0                                                        # 3698.0
    cs = mirror(DT[:11])
    f = cs + [Candle(11 * H, M - 3682.0, M - 3670.0, M - 3683.0, neck + BUF - 0.01)]
    assert double(f, TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)[0].status == "FORMING"
    ok = cs + [Candle(11 * H, M - 3682.0, M - 3670.0, M - 3683.0, neck + BUF + 0.01)]
    pt, _ = double(ok, TF.H1, mpv(A), mpv(B), mpv(Cp), ATR, P)
    assert pt.status == "CONFIRMED" and pt.needs_close == ""


def test_swing_selection_is_still_judged_on_wicks():
    # a trough whose WICK is not the lowest low between the peaks is rejected exactly as before (the body edge only sets the neckline)
    cs = _with(6, C(6, 3682.0, 3692.0, 3679.0, 3691.0))                       # a lower wick (3679) AFTER the pivot at 3680
    pt, why = double(cs, TF.H1, A, B, Cp, ATR, P)
    assert pt is None and "no clear swing low" in why
