"""Support / resistance zones: the user's rules, exactly.

  1. A zone exists only with 3 touches, and only the LATEST 3 touches count (older ones are dropped).
     A touch is a swing low (support) or swing high (resistance) at the level. Highs and lows never mix.
     Only touches in the level's CURRENT role count: none from before the last close through it (answer A).
     Fewer than 3 since then → a 2-touch level waiting for its 3rd touch, not a zone.
  2. Body-to-wick from those 3 touches:  support    = lowest wick  → median body BOTTOM
                                         resistance = median body TOP → highest wick
     No ATR width clamp.
  3. Marked on 30m, 1h, 4h, daily and weekly candles (each TF its own candles). Never on 5m/15m: those
     timeframes use the 1h zone unchanged.
  4. A zone lives until a 1H CLOSE through it. No age limit, no strength decay for age.
  5. Broken once → kept as a flipped level (support→resistance = SBR, resistance→support = RBS).
     A 1h close back through the flipped level drops it. No toggling.
"""
from __future__ import annotations

import logging
from statistics import median

from .params import DEFAULT_PARAMS, EngineParams
from .structure import reference_atr
from .entities import Candle, Pivot, TF, Touch, Zone, ZoneRole, ZoneState

log = logging.getLogger("zones")

ZONE_TFS: tuple[TF, ...] = (TF.M30, TF.H1, TF.H4, TF.D1, TF.W1)
CONTEXT_TFS: tuple[TF, ...] = (TF.M5, TF.M15)    # v5.18: same 3-touch rule, DISPLAY ONLY (never a setup, never a TP)
TOUCHES = 3


def _cluster_wick(pivots: list[Pivot], tol: float, max_width: float, min_gap: int) -> list[list[Pivot]]:
    """Group swings by WICK price only: a swing joins a group when its wick is within `tol` of the group's
    wick range and the range stays within max_width. Bodies never widen the range, so one long-wick candle
    cannot drag a wick $13 away into the level (the bounds still come from bodies + wicks afterwards)."""
    clusters: list[list[Pivot]] = []
    bands: list[list[float]] = []
    for pv in pivots:
        best, best_d = -1, float("inf")
        for ci, (lo, hi) in enumerate(bands):
            if pv.idx - clusters[ci][-1].idx < min_gap:
                continue
            w = pv.price
            d = 0.0 if lo <= w <= hi else min(abs(w - lo), abs(w - hi))
            if d > tol or max(hi, w) - min(lo, w) > max_width:
                continue
            if d < best_d:
                best, best_d = ci, d
        if best < 0:
            clusters.append([pv])
            bands.append([pv.price, pv.price])
        else:
            clusters[best].append(pv)
            b = bands[best]
            b[0], b[1] = min(b[0], pv.price), max(b[1], pv.price)
    return clusters


def cluster(pivots: list[Pivot], tol: float, max_width: float, min_gap: int, by: str = "band",
            merge: bool = True) -> list[list[Pivot]]:
    if by == "wick":
        return _cluster_wick(pivots, tol, max_width, min_gap)
    return _cluster(pivots, tol, max_width, min_gap, merge)


def zone_swing_k(tf: TF, p: EngineParams) -> float:
    return dict(p.zone_swing_k).get(tf.value, p.swing_k_atr)


def zone_pivots(candles: list[Candle], atrs: list[float], tf: TF, p: EngineParams,
                pivots: list[Pivot] | None = None) -> list[Pivot]:
    """Swings used for zones on this TF: the structure swings when the size is the same, else a zigzag
    with this TF's zone swing size."""
    k = zone_swing_k(tf, p)
    if pivots is not None and k == p.swing_k_atr:
        return pivots
    from .structure import zigzag
    return zigzag(candles, atrs, k)


def _cluster(pivots: list[Pivot], tol: float, max_width: float, min_gap: int,
             merge: bool = False) -> list[list[Pivot]]:
    """Z2' wick-anchored band clustering (v5.6 and earlier; cluster_by="band").

    Each zone's band spans every member's wick AND body edge (the Golden Rule area
    between the first touch's wick and the later touches' bodies). A new swing joins
    the band when its WICK lands inside it (± tol), as long as the band stays within
    max_width. This reproduces a wide zone such as the reference chart's
    4,127-4,147 resistance (top = 1st-touch wick, bottom = bodies of touches 2-6)
    without chaining unrelated levels together.
    """
    clusters: list[list[Pivot]] = []
    bands: list[list[float]] = []
    for pv in pivots:
        best, best_d = -1, float("inf")
        for ci, (lo, hi) in enumerate(bands):
            if pv.idx - clusters[ci][-1].idx < min_gap:
                continue
            w = pv.price
            d = 0.0 if lo <= w <= hi else min(abs(w - lo), abs(w - hi))
            if d > tol:
                continue
            new_lo = min(lo, w, pv.body_edge)
            new_hi = max(hi, w, pv.body_edge)
            if new_hi - new_lo > max_width:
                # long-wick candle: admit it on its wick alone if that still fits
                new_lo, new_hi = min(lo, w), max(hi, w)
                if new_hi - new_lo > max_width:
                    continue
            if d < best_d:
                best, best_d = ci, d
        if best < 0:
            lo, hi = sorted((pv.price, pv.body_edge))
            if hi - lo > max_width:                     # seed band = wick plus as much body as fits
                lo, hi = (pv.price, pv.price + max_width) if pv.kind == "L" else (pv.price - max_width, pv.price)
            clusters.append([pv])
            bands.append([lo, hi])
        else:
            clusters[best].append(pv)
            b = bands[best]
            w = pv.price
            lo2, hi2 = min(b[0], w, pv.body_edge), max(b[1], w, pv.body_edge)
            if hi2 - lo2 > max_width:
                lo2, hi2 = min(b[0], w), max(b[1], w)
            b[0], b[1] = lo2, hi2
            if merge:
                _merge_near(clusters, bands, best, tol, max_width)
    return clusters


def _merge_near(clusters: list[list[Pivot]], bands: list[list[float]], i: int, tol: float, max_width: float) -> None:
    """Fold any other group whose band lies within `tol` of group i's band into group i (same price area =
    one level), repeating until nothing else is that close."""
    changed = True
    while changed:
        changed = False
        for j in range(len(bands)):
            if j == i:
                continue
            (lo, hi), (lo2, hi2) = bands[i], bands[j]
            gap = max(lo2 - hi, lo - hi2, 0.0)
            if gap <= tol and max(hi, hi2) - min(lo, lo2) <= max_width:
                clusters[i] = sorted(clusters[i] + clusters[j], key=lambda pv: pv.ts)
                bands[i] = [min(lo, lo2), max(hi, hi2)]
                del clusters[j], bands[j]
                if j < i:
                    i -= 1
                changed = True
                break


def _overlap_frac(a: Zone, b: Zone) -> float:
    inter = min(a.top, b.top) - max(a.bottom, b.bottom)
    if inter <= 0:
        return 0.0
    return inter / max(min(a.width, b.width), 1e-9)


def body_wick_bounds(touches: list[Pivot], build: str = "body_wick") -> tuple[float, float]:
    """(top, bottom) from the latest 3 touches. Support: lowest wick → median body bottom.
    Resistance: median body top → highest wick. build="wick_wick" (weekly): the touches' reaction
    extremes only: support lowest → highest of the 3 wick lows; resistance lowest → highest of the 3 highs."""
    if build == "wick_wick":
        ws = [t.price for t in touches]
        return max(max(ws), min(ws) + 0.01), min(ws)
    pick = max if build == "body_outer" else median     # v5.17: outermost body edge (per timeframe, see zone_build)
    if touches[0].kind == "L":
        bottom = min(t.price for t in touches)
        top = pick(t.body_edge for t in touches)
    else:
        top = max(t.price for t in touches)
        bottom = min(t.body_edge for t in touches) if build == "body_outer" else median(t.body_edge for t in touches)
    return max(top, bottom + 0.01), bottom


def _closed_through(c: Candle, top: float, bottom: float, support: bool) -> bool:
    return c.c < bottom if support else c.c > top


def current_role_touches(cl: list[Pivot], candles: list[Candle], support: bool,
                         build: str = "body_wick", n: int = TOUCHES) -> tuple[list[Pivot], float, float]:
    """Answers A and B: only touches made in the level's CURRENT role count. Walking back from the latest
    touch, any close through the level (below a support / above a resistance) ends the older role, so
    every touch before that close is dropped (e.g. Sep 2025 highs of an old resistance never count for
    the support it became). Repeats until stable. Returns (touches, top, bottom) of the latest 3, or fewer
    touches if fewer remain (then it is a level waiting for its 3rd touch, not a zone)."""
    cl = sorted(cl, key=lambda pv: pv.ts)
    while True:
        last = cl[-n:]
        top, bottom = body_wick_bounds(last, build)
        cut = next((k for k in range(last[-1].idx - 1, cl[0].idx, -1)
                    if _closed_through(candles[k], top, bottom, support)), None)
        if cut is None:
            return last, top, bottom
        cl = [pv for pv in cl if pv.idx > cut]
        if not cl:
            return [], top, bottom


def lifecycle(top: float, bottom: float, support: bool, h1: list[Candle], after_ts: int) -> tuple[str, bool]:
    """Walk CLOSED 1h candles after the 3rd touch. Returns (state, retested):
    'VALID' (never closed through), 'FLIPPED' (closed through once), or 'DROPPED' (closed back through)."""
    flipped = retested = dropped = False
    for c in h1:
        if c.ts < after_ts:
            continue
        if not flipped:
            if _closed_through(c, top, bottom, support):         # (re-)flip: also after a drop (approved v5.17)
                flipped, dropped, retested = True, False, False
        else:
            if _closed_through(c, top, bottom, not support):     # closed back through the flipped level
                flipped, dropped, retested = False, True, False
            elif (c.h >= bottom) if support else (c.l <= top):    # came back to the flipped level
                retested = True
    if dropped:
        return "DROPPED", retested                                # dropped now; a later close through re-flips it
    return ("FLIPPED" if flipped else "VALID"), retested


def mark_zones(candles: list[Candle], tf: TF, atrs: list[float], pivots: list[Pivot],
               p: EngineParams = DEFAULT_PARAMS, h1: list[Candle] | None = None, context: bool = False) -> list[Zone]:
    """Zones for one timeframe. `h1` = closed 1h candles for the break rule (defaults to `candles`).
    context=True also allows 5m/15m (display-only context zones, same rule as 1h)."""
    n = len(candles)
    atr = reference_atr(atrs)
    need = dict(p.zone_touches).get(tf.value, TOUCHES)     # v5.17 approved: 4 on daily only, 3 elsewhere
    if (tf not in ZONE_TFS and not (context and tf in CONTEXT_TFS)) or n < 10 or atr <= 0 or len(pivots) < need:
        return []
    if h1 is None and tf is not TF.H1:
        # the zone lifetime rule needs 1h closes; without them the zone's own-TF closes are used instead,
        # which can keep a broken zone alive (or drop a live one) on the wrong timeframe's closes.
        log.warning("mark_zones %s: no 1h candles supplied, lifetime judged on own-TF closes", tf.value)
    life = h1 if h1 is not None else candles
    build = dict(p.zone_build).get(tf.value, "body_wick")
    zones: list[Zone] = []
    for kind in ("L", "H"):
        support = kind == "L"
        same = [pv for pv in pivots if pv.kind == kind]
        if len(same) < need:
            continue
        # grouping tolerance from the volatility AT the swings, so quiet (or wild) later bars never
        # dissolve or reshape an old zone (no age effect)
        piv_atr = median(atrs[pv.idx] for pv in same if pv.idx < len(atrs) and atrs[pv.idx] > 0) or atr
        for cl in cluster(same, p.cluster_tol_atr * piv_atr, p.width_max_atr * piv_atr, p.min_bars_between_touches,
                          p.cluster_by, p.cluster_merge):
            if len(cl) < need:
                continue
            # only touches in the current role: none before the last close through the level (A / B)
            last3, top, bottom = current_role_touches(cl, candles, support, build, need)
            if len(last3) < need:
                continue                                   # fewer than 3 since the last break: not a zone yet
            third_close = candles[last3[-1].idx].ts + tf.seconds
            state, retested = lifecycle(top, bottom, support, life, third_close)
            if state == "DROPPED":
                continue
            flipped = state == "FLIPPED"
            z = Zone(
                id=f"{tf.value}-{kind}-{last3[0].ts}-{round((top + bottom) / 2)}",
                tf=tf, top=round(top, 3), bottom=round(bottom, 3),
                state=(ZoneState.RETESTED if retested else ZoneState.BROKEN) if flipped else ZoneState.VALID,
                touches=[Touch(pv.idx, pv.ts, "above" if support else "below", round(pv.price, 3)) for pv in last3],
                pokes=0, breaks=1 if flipped else 0, first_touch_ts=last3[0].ts, last_touch_idx=last3[-1].idx,
                flipped=flipped,
                role=(ZoneRole.RESISTANCE if support else ZoneRole.SUPPORT) if flipped else
                     (ZoneRole.SUPPORT if support else ZoneRole.RESISTANCE),
            )
            last = candles[-1]
            if not flipped and last.l <= z.top and last.h >= z.bottom:
                z.live_touch = Touch(n - 1, last.ts, "above" if support else "below",
                                     round(last.l if support else last.h, 3))
            z.base_strength = z.strength = 50.0 + (10.0 if z.state is ZoneState.RETESTED else 0.0)   # no age term
            zones.append(z)

    # ONE zone per price area (v5.14): zones on this TF that overlap (> merge_overlap) are the same level.
    # Keep the one that reached 3 touches FIRST; later overlapping swings are reactions at that level and
    # never stack a second band on it. (Keeping the newer one instead drew 3,834.80 under the user's
    # 1h support 3,841.13–3,853.62, the same failure as cluster_merge.)
    zones.sort(key=lambda z: (z.touches[-1].ts, z.touches[0].ts))
    kept: list[Zone] = []
    for z in zones:
        if all(_overlap_frac(z, k) <= p.merge_overlap for k in kept):
            kept.append(z)
    kept.sort(key=lambda z: z.mid)
    return kept


def pending_levels(candles: list[Candle], tf: TF, atrs: list[float], pivots: list[Pivot],
                   p: EngineParams = DEFAULT_PARAMS) -> list[dict]:
    """Levels with exactly need-1 touches (2, or 3 on daily): NOT zones (a zone needs `need`). Listed in the side
    panel only as 'waiting for its 3rd touch' (4th on daily); never drawn on the chart and never used for a setup."""
    atr = reference_atr(atrs)
    need = dict(p.zone_touches).get(tf.value, TOUCHES)
    if tf not in ZONE_TFS or len(candles) < 10 or atr <= 0:
        return []
    out = []
    for kind in ("L", "H"):
        support = kind == "L"
        same = [pv for pv in pivots if pv.kind == kind]
        if len(same) < need - 1:
            continue
        piv_atr = median(atrs[pv.idx] for pv in same if pv.idx < len(atrs) and atrs[pv.idx] > 0) or atr
        for cl in cluster(same, p.cluster_tol_atr * piv_atr, p.width_max_atr * piv_atr, p.min_bars_between_touches,
                          p.cluster_by, p.cluster_merge):
            cur, top, bottom = current_role_touches(cl, candles, support, dict(p.zone_build).get(tf.value, "body_wick"),
                                                    need)
            if len(cur) != need - 1:
                continue
            cl = cur
            if any(_closed_through(c, top, bottom, support) for c in candles[cl[-1].idx + 1:]):
                continue                                   # already closed through: not a level any more
            out.append({"tf": tf.value, "kind": "SUPPORT" if support else "RESISTANCE", "bottom": round(bottom, 2),
                        "top": round(top, 2), "touches": need - 1, "touch_ts": [pv.ts for pv in cl]})
    return out


def in_progress_touch(zone: Zone, candle: Candle, pad: float) -> bool:
    """True if the latest candle is currently testing the zone (pad in price units)."""
    return candle.l <= zone.top + pad and candle.h >= zone.bottom - pad
