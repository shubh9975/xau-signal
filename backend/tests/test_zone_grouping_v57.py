"""v5.7 zone fixes: same-area groups merge (1h 3,878–3,888 row), per-TF zone swing size (4h/D/W),
weekly bounds from the 3 touches' reaction extremes."""
from dataclasses import replace

from app.engine.entities import Pivot, TF
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.zones import body_wick_bounds, cluster, zone_swing_k

TOL, WMAX = 5.11, 43.8          # 0.35 × 14.59 and 3 × 14.59: the 1h numbers zone-truth printed


def H(i, high, body_top):
    return Pivot(i * 10, i * 3600, "H", high, body_top)


# the shape zone-truth described: in-band swings in two groups, one group also holding a far wick
SWINGS = [H(0, 3879.0, 3872.0),          # s1   (group A)
          H(1, 3901.18, 3886.0),         # long upper wick, body inside the area
          H(2, 3888.0, 3881.0),          # s2 → joins the 3901 group
          H(3, 3884.0, 3879.0), H(4, 3886.0, 3880.0), H(5, 3883.0, 3878.0),
          H(6, 3880.0, 3874.0)]          # s6: fits both groups equally


def latest3(groups):
    big = max(groups, key=len)
    return sorted(big, key=lambda p: p.ts)[-3:]


def test_old_grouping_split_the_level_and_kept_the_far_wick():
    gs = cluster(SWINGS, TOL, WMAX, 3, "band", merge=False)
    assert len(gs) == 2
    with_far = next(g for g in gs if any(p.price == 3901.18 for p in g))
    assert sorted(p.price for p in with_far)[-1] == 3901.18


def test_same_area_groups_merge_so_the_real_latest_three_count():
    gs = cluster(SWINGS, TOL, WMAX, 3, "band", merge=True)
    assert len(gs) == 1 and len(gs[0]) == 7
    l3 = latest3(gs)
    assert [p.price for p in l3] == [3886.0, 3883.0, 3880.0]          # 3901.18 is no longer among the latest 3
    top, bottom = body_wick_bounds(l3)
    assert (bottom, top) == (3878.0, 3886.0)                          # median body top → highest wick


def test_zone_swing_size_per_timeframe():
    assert [zone_swing_k(tf, P) for tf in (TF.M30, TF.H1, TF.H4, TF.D1, TF.W1)] == [1.0, 1.0, 0.6, 0.3, 0.5]      # daily 0.3 approved v5.17
    assert P.swing_k_atr == 1.0                                       # structure / patterns unchanged


def test_weekly_bounds_from_reaction_extremes():
    lows = [Pivot(0, 0, "L", 3473.0, 3600.0), Pivot(9, 1, "L", 3537.1, 3640.0), Pivot(19, 2, "L", 3501.5, 3700.0)]
    assert body_wick_bounds(lows, "wick_wick") == (3537.1, 3473.0)    # 64 wide, not lowest wick → median body
    assert body_wick_bounds(lows) == (3640.0, 3473.0)                 # body-to-wick would be 167 wide
    assert dict(P.zone_build) == {"W1": "wick_wick", "D1": "wick_wick"}   # daily wick-to-wick approved v5.17
    assert dict(replace(P, zone_build=()).zone_build) == {}


# ------------------------------------------------------------------ answers A and B: current role only
def _bars(closes):
    from app.engine.entities import Candle
    return [Candle(i * 3600, c, c + 1, c - 1, c) for i, c in enumerate(closes)]


def test_only_touches_after_the_last_close_through_count():
    from app.engine.zones import current_role_touches
    # support 3,650–3,660 area: lows at idx 2 and 5, then a close BELOW at idx 8, then lows at 11, 14
    closes = [3700] * 20
    closes[8] = 3600                                      # 1h close through the support: older role ends here
    cs = _bars(closes)
    L = lambda i, w, b: Pivot(i, i * 3600, "L", w, b)
    lows = [L(2, 3650.0, 3660.0), L(5, 3651.0, 3659.0), L(11, 3652.0, 3661.0), L(14, 3650.5, 3660.5)]
    cur, top, bottom = current_role_touches(lows, cs, True)
    assert [pv.idx for pv in cur] == [11, 14]             # only 2 since the break → waiting for its 3rd touch
    lows.append(L(17, 3651.5, 3660.0))
    cur, top, bottom = current_role_touches(lows, cs, True)
    assert [pv.idx for pv in cur] == [11, 14, 17]         # 3 touches after the break → a zone from those 3
    assert bottom == 3650.5 and top == 3660.5


def test_no_break_keeps_the_latest_three():
    from app.engine.zones import current_role_touches
    cs = _bars([3700] * 20)
    lows = [Pivot(i, i * 3600, "L", 3650.0 + k, 3660.0) for k, i in enumerate((2, 6, 10, 14))]
    cur, _, _ = current_role_touches(lows, cs, True)
    assert [pv.idx for pv in cur] == [6, 10, 14]
