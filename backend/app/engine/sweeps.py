"""v5.25 Liquidity sweep / grab detection (CONTEXT ONLY: a sweep never creates a trade, a COUNTS slot or an entry).

Runs independently on EVERY timeframe (M5 … W1) from that timeframe's own CLOSED candles. A timeframe's sweep is
never inferred from, merged with or hidden behind another timeframe's.

  liquidity pool   = a confirmed swing high (buy-side liquidity) / swing low (sell-side) from `pivot_k`-bar fractals.
  bearish sweep    = the FIRST bar that trades above a swing high pokes at most `sweep_tol_atr` x ATR above it and the
                     sweep bar (or, if `confirm_bars` = 2, the next closed bar) CLOSES back below that high.
  bullish sweep    = the mirror image below a swing low.
  acceptance       = the bar closes beyond the level and no closed bar within the confirm window closes back: NOT a
                     sweep (the level is consumed; it never produces a signal).
  expiry           = a sweep is valid `expiry_bars[tf]` closed bars after its confirming close.
  invalidation     = `hold_bars` consecutive closes beyond the swept level after the sweep (price accepted there).

Defaults (state them, change them with SWEEP_* env vars): pivot_k 3 bars each side, lookback 60 bars,
swing height >= 0.5 x ATR, close back >= 0.1 x ATR inside the level, max poke 0.9 x ATR(tf) (v5.25.7 #11; was 0.5) (so a $2 poke means something different on M5 and D1) and a minimum poke of max($0.50, 0.1 x ATR),
confirm_bars 2, hold_bars 2, expiry (bars) M5 36 / M15 24 / M30 16 / H1 12 / H4 8 / D1 5 / W1 3.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

from .entities import Candle, TF, Zone, ZoneRole, ZoneState

SWEEP_TFS: tuple[TF, ...] = (TF.W1, TF.D1, TF.H4, TF.H1, TF.M30, TF.M15, TF.M5, TF.M1)   # M1: backfilled at zones only (v5.25.4)

_EXPIRY = {"M1": 60, "M5": 36, "M15": 24, "M30": 16, "H1": 12, "H4": 8, "D1": 5, "W1": 3}   # M1: 60 bars = 1 hour


@dataclass(frozen=True, slots=True)
class SweepParams:
    pivot_k: int = 3                  # bars each side that must be lower (high) / higher (low) than the pivot
    lookback: int = 60                # the swept pivot must be at most this many bars before the sweep bar
    sweep_tol_atr: float = 0.9        # max poke beyond the level, in ATR of THAT timeframe (v5.25.7 #11, approved: was 0.5; ATR = the engine's reference_atr median, floor unchanged)
    min_pen_usd: float = 0.50         # minimum poke floor in $ ...
    min_pen_atr: float = 0.1          # ... or this x ATR, whichever is larger: max(0.50, 0.1 x ATR)
    min_pen_usd_m1: float = 0.25      # M1 ONLY: floor = max(0.25, 0.1 x ATR_M1); every other timeframe keeps min_pen_usd
    confirm_bars: int = 2             # 1 = the sweep bar must close back itself; 2 = or the next closed bar
    hold_bars: int = 2                # consecutive closes beyond the swept level that invalidate a sweep
    expiry_bars: tuple = tuple(_EXPIRY.items())   # (tf, bars after the confirming close)
    zone_pad_atr: float = 0.15        # level counts as "at" a zone within this x ATR of its band
    min_swing_atr: float = 0.5        # the swept pivot must stand out: its swing height (pivot to the lowest low / highest high
                                      #   within pivot_k bars either side) is at least this x ATR of THAT timeframe
    min_reject_atr: float = 0.1       # the confirming close must sit back inside the level by at least this x ATR
    # v5.25.7 resting liquidity POOLS (display / context only; they never feed a signal, a zone, a score or a COUNTS slot)
    pool_lookback: int = 200          # a pool is an un-swept swing at most this many bars old
    pool_min_swing_atr: float = 1.0   # "significant": swing height (pivot to the extreme within pivot_k bars) >= this x ATR of THAT timeframe
    pool_touch_tol_atr: float = 0.15  # equal highs / lows: pivots within this x ATR of each other are ONE pool with touches = N
    pool_max_per_side: int = 3        # per timeframe: the N nearest resting highs above price and N nearest resting lows below it

    def floor(self, atr: float, tf: TF | None = None) -> float:
        return max(self.min_pen_usd_m1 if tf is TF.M1 else self.min_pen_usd, self.min_pen_atr * atr)

    def expiry(self, tf: TF) -> int:
        return dict(self.expiry_bars).get(tf.value, 12)

    @staticmethod
    def from_env() -> "SweepParams":
        def num(name: str, default, cast):
            try:
                return cast(os.environ.get(name, default))
            except (TypeError, ValueError):
                return default
        d = SweepParams()
        return SweepParams(pivot_k=max(1, num("SWEEP_PIVOT_K", d.pivot_k, int)),
                           lookback=max(5, num("SWEEP_LOOKBACK", d.lookback, int)),
                           sweep_tol_atr=max(0.0, num("SWEEP_TOL_ATR", d.sweep_tol_atr, float)),
                           min_pen_usd=max(0.0, num("SWEEP_MIN_PEN_USD", d.min_pen_usd, float)),
                           min_pen_usd_m1=max(0.0, num("SWEEP_MIN_PEN_USD_M1", d.min_pen_usd_m1, float)),
                           min_pen_atr=max(0.0, num("SWEEP_MIN_PEN_ATR", d.min_pen_atr, float)),
                           confirm_bars=min(2, max(1, num("SWEEP_CONFIRM_BARS", d.confirm_bars, int))),
                           hold_bars=max(1, num("SWEEP_HOLD_BARS", d.hold_bars, int)),
                           min_swing_atr=max(0.0, num("SWEEP_MIN_SWING_ATR", d.min_swing_atr, float)),
                           min_reject_atr=max(0.0, num("SWEEP_MIN_REJECT_ATR", d.min_reject_atr, float)))


DEFAULT_SWEEP = SweepParams()


def _closed(cs: list[Candle], tf: TF, now: int) -> list[Candle]:
    k = len(cs)
    while k and cs[k - 1].ts + tf.seconds > now:        # never act on an unfinished candle
        k -= 1
    return cs if k == len(cs) else cs[:k]


def _pivots(cs: list[Candle], k: int, high: bool) -> list[int]:
    out: list[int] = []
    for i in range(k, len(cs) - k):
        v = cs[i].h if high else cs[i].l
        left = [(c.h if high else c.l) for c in cs[i - k:i]]
        right = [(c.h if high else c.l) for c in cs[i + 1:i + k + 1]]
        if high and v > max(left) and v >= max(right):
            out.append(i)
        elif not high and v < min(left) and v <= min(right):
            out.append(i)
    return out


def _equal_groups(cs: list[Candle], tf: TF, atr: float, high: bool, p: SweepParams) -> list[dict]:
    """Significant pivots on one side, equal highs / lows joined in time order (the ONE grouping rule, used by the pools and by the sweep
    detector): within `pool_touch_tol_atr` x ATR and not taken by any bar between them. level = the extreme, members = pivot indexes."""
    n, floor, k = len(cs), p.floor(atr, tf), p.pivot_k
    tol, sign = p.pool_touch_tol_atr * atr, 1.0 if high else -1.0      # larger sign * price = further beyond
    groups: list[dict] = []
    for pi in _pivots(cs, k, high):
        if n - 1 - pi > p.pool_lookback:
            continue
        level = cs[pi].h if high else cs[pi].l
        win = cs[max(0, pi - k):pi + k + 1]
        swing = (level - min(c.l for c in win)) if high else (max(c.h for c in win) - level)
        if swing < p.pool_min_swing_atr * atr:
            continue
        for g in reversed(groups):
            out_most, in_most = max(g["level"], level, key=lambda v: sign * v), min(g["inner"], level, key=lambda v: sign * v)
            if abs(out_most - in_most) <= tol and not any(_pool_taken(c, out_most, high, floor) for c in cs[g["members"][-1] + 1:pi]):
                g.update(level=out_most, inner=in_most)
                g["members"].append(pi)
                break
        else:
            groups.append({"level": level, "inner": level, "members": [pi]})
    return groups


def _is_equal_pivot(cs: list[Candle], tf: TF, atr: float, pi: int, j: int, w: int, high: bool, p: SweepParams) -> bool:
    """True when the poke (bars j..w) beyond pivot `pi` is itself a later EQUAL high / low that the pool logic merges with `pi` into one
    resting pool: that is a second touch, not a sweep. M1 has no pools, so it never applies there."""
    if tf not in POOL_TFS:
        return False
    # cheap pre-check (a merge needs a bar of the poke within the tolerance of the level): the grouping only runs when it could matter
    level, tol = cs[pi].h if high else cs[pi].l, p.pool_touch_tol_atr * atr
    if not any(abs((cs[m].h if high else cs[m].l) - level) <= tol for m in range(j, w + 1)):
        return False
    return any(pi in g["members"] and any(j <= m <= w for m in g["members"]) for g in _equal_groups(cs, tf, atr, high, p))


def _one(cs: list[Candle], tf: TF, pi: int, high: bool, atr: float, p: SweepParams) -> dict | None:
    """Evaluate one liquidity pool. None = never taken, still pending confirmation, or accepted beyond (no sweep)."""
    n = len(cs)
    level = cs[pi].h if high else cs[pi].l
    tol, floor = p.sweep_tol_atr * atr, p.floor(atr, tf)
    win = cs[max(0, pi - p.pivot_k):pi + p.pivot_k + 1]
    swing = (level - min(c.l for c in win)) if high else (max(c.h for c in win) - level)
    if swing < p.min_swing_atr * atr:
        return None                                 # not a clearly defined prior swing: a ripple in a flat range

    def taken(c: Candle) -> bool:      # a tick under the floor that closes back is noise: it does not consume the pool
        return ((c.h - level >= floor or c.c > level) if high else (level - c.l >= floor or c.c < level))
    j = next((x for x in range(pi + 1, n) if taken(cs[x])), None)
    # every later taken bar is tried in turn -- but only while the pool is still live. A poke bar that itself
    # closes beyond the level broke the pool there (a failed breakout): a later reclaim is not a fresh sweep,
    # and neither is a sweep found after a real beyond-close inside the tried window. A poke that is too deep /
    # too shallow, or a close-back by a hair only, leaves the pool live for the next taken bar (a $5 poke that
    # closed back in its own bar must not hide a $2 sweep 5 bars later).
    min_reject = p.min_reject_atr * atr
    while j is not None and j - pi <= p.lookback:
        closed_back_any = False
        broke_in_window = False
        poke_closed_back = cs[j].c < level if high else cs[j].c > level
        for w in range(j, min(j + p.confirm_bars, n)):
            closed_back = cs[w].c < level if high else cs[w].c > level
            if not closed_back:
                if (cs[w].c - level >= min_reject) if high else (level - cs[w].c >= min_reject):
                    broke_in_window = True          # a real close beyond the level inside this window
                continue
            closed_back_any = True
            back = (level - cs[w].c) if high else (cs[w].c - level)
            if back < p.min_reject_atr * atr:
                continue                            # closed back by a hair only: no real rejection (may still confirm next bar)
            extreme = max(c.h for c in cs[j:w + 1]) if high else min(c.l for c in cs[j:w + 1])
            pen = (extreme - level) if high else (level - extreme)
            if pen > tol or pen < floor:
                if not poke_closed_back:
                    return None                     # the poke bar itself closed beyond: the pool broke there
                break                               # this poke does not qualify: try the next taken bar
            if _is_equal_pivot(cs, tf, atr, pi, j, w, high, p):
                return None                         # an equal high / low: the pool absorbs it, nothing was swept
            age = n - 1 - w
            status = "active"
            if age > p.expiry(tf):
                status = "expired"
            run = 0
            for c in cs[w + 1:]:                    # price accepted beyond the swept level = invalidated
                run = run + 1 if (c.c > level if high else c.c < level) else 0
                if run >= p.hold_bars:
                    status = "invalidated"
                    break
            return {"level": level, "pivot_idx": pi, "sweep_idx": j, "confirm_idx": w, "extreme": extreme,
                    "penetration": pen, "age": age, "status": status}
        if not closed_back_any:
            return None                             # acceptance: the level is consumed, it never produces a sweep
        if not poke_closed_back or broke_in_window:
            return None                             # the level broke on / inside this window: no later sweep of it
        j = next((x for x in range(j + 1, n) if taken(cs[x])), None)
    return None


def _too_old(n: int, pi: int, tf: TF, p: SweepParams) -> bool:
    """Speed only: True when a sweep of the swing at `pi` can no longer be ACTIVE. `_one` takes it at most `lookback` bars after the swing
    and confirms within `confirm_bars`, so its confirm bar is at most pi + lookback + confirm_bars - 1; beyond that distance the age is
    already past `expiry(tf)`, and `detect_sweeps` would drop the result anyway."""
    return n - 1 - pi > p.lookback + p.confirm_bars + p.expiry(tf)


def detect_sweeps(candles: list[Candle], tf: TF, atr: float, now: int, p: SweepParams = DEFAULT_SWEEP,
                  include_inactive: bool = False) -> list[dict]:
    """Sweeps on ONE timeframe from its own closed candles. EVERY active sweep of each type is returned, newest
    first (an earlier active sweep is not hidden behind a newer one: it can still attach to a signal, and its pool
    is SWEPT, not "taken without a sweep"). With include_inactive, every sweep of any status, for audit/tests."""
    cs = _closed(candles, tf, now)
    if len(cs) < 2 * p.pivot_k + 3 or atr <= 0:
        return []
    found: dict[str, list[dict]] = {"bearish": [], "bullish": []}
    for high in (True, False):
        typ = "bearish" if high else "bullish"
        for pi in _pivots(cs, p.pivot_k, high):
            if not include_inactive and _too_old(len(cs), pi, tf, p):
                continue                                    # speed only: before _one / the equal-pivot grouping (audit = no skip)
            r = _one(cs, tf, pi, high, atr, p)
            if r is None:
                continue
            c, w = cs[r["sweep_idx"]], cs[r["confirm_idx"]]
            found[typ].append({
                "id": f"sweep-{typ}-{tf.value}-{c.ts}", "kind": "liquidity_sweep", "type": typ, "tf": tf.value,
                "bias": "SELL" if high else "BUY",
                "side_liquidity": "buy-side (swing high)" if high else "sell-side (swing low)",
                "level": round(r["level"], 3), "pivot_ts": cs[r["pivot_idx"]].ts, "sweep_ts": c.ts,
                "confirm_ts": w.ts, "confirm_close_ts": w.ts + tf.seconds, "extreme": round(r["extreme"], 3),
                "penetration": round(r["penetration"], 3), "penetration_atr": round(r["penetration"] / atr, 2),
                "tolerance": round(p.sweep_tol_atr * atr, 3), "bars_to_confirm": r["confirm_idx"] - r["sweep_idx"] + 1,
                "age_bars": r["age"], "expires_in_bars": max(0, p.expiry(tf) - r["age"]), "status": r["status"],
                "valid_until_ts": w.ts + p.expiry(tf) * tf.seconds,       # attachment window ends: confirm_ts + expiry_bars x TF
                "role": "context", "counts": False, "creates_trade": False,
            })
    out: list[dict] = []
    for typ, rows in found.items():
        pool = rows if include_inactive else [r for r in rows if r["status"] == "active"]
        pool.sort(key=lambda r: (r["confirm_ts"], r["level"] if typ == "bearish" else -r["level"]), reverse=True)
        out.extend(pool)
    return out


def scan_sweeps(candles_by_tf: dict[TF, list[Candle]], atr_by_tf: dict[TF, float], zones: list[Zone],
                marked: list[dict], now: int, p: SweepParams = DEFAULT_SWEEP) -> list[dict]:
    """The main-loop entry: EVERY timeframe M5…W1, each from its own candles (never one TF inferred from another).
    Adds zone / marked-level confluence (read-only: no zone is changed, no signal created or relabelled)."""
    out: list[dict] = []
    live_zones = [z for z in zones if z.state is not ZoneState.RETIRED]
    for tf in SWEEP_TFS:
        cs, atr = candles_by_tf.get(tf) or [], atr_by_tf.get(tf, 0.0)
        for sw in detect_sweeps(cs, tf, atr, now, p):
            pad = p.zone_pad_atr * atr
            # a bearish sweep is confluent with RESISTANCE zones only, a bullish one with SUPPORT zones only (marked levels
            # are direction-agnostic): the
            # level sits inside the band (+pad). Highest timeframe zone first. Nothing about the zone changes.
            want = ZoneRole.RESISTANCE if sw["type"] == "bearish" else ZoneRole.SUPPORT     # role must match the sweep
            hits = sorted((z for z in live_zones if z.role is want and z.bottom - pad <= sw["level"] <= z.top + pad),
                          key=lambda z: -z.tf.seconds)
            z = hits[0] if hits else None
            mk = next((m for m in marked if abs(float(m.get("price", m.get("top", 0.0)) or 0.0) - sw["level"]) <= max(pad, 0.5)), None)
            sw["zone_id"], sw["zone_tf"] = (z.id, z.tf.value) if z else (None, None)
            sw["zone_top"], sw["zone_bottom"] = (round(z.top, 3), round(z.bottom, 3)) if z else (None, None)
            sw["marked_level"] = round(float(mk.get("price", mk.get("top"))), 3) if mk else None
            sw["confluence"] = bool(z or mk)
            sw["note"] = ("sweep + zone/marked level: context for an existing zone-rejection (pin) signal; it does not "
                          "create, replace or relabel one" if sw["confluence"] else
                          "sweep alone: context only, never a COUNTS trade")
            out.append(sw)
    return sorted(out, key=lambda s: (-s["confirm_close_ts"], -TF(s["tf"]).seconds))


POOL_TFS: tuple[TF, ...] = (TF.W1, TF.D1, TF.H4, TF.H1, TF.M30, TF.M15, TF.M5)     # M1 is backfilled at zones only: no pools


def _pool_taken(c: Candle, level: float, high: bool, floor: float) -> bool:
    """Same definition as a sweep's `taken`: a tick under the floor that closes back does not consume the pool."""
    return (c.h - level >= floor or c.c > level) if high else (level - c.l >= floor or c.c < level)


def detect_pools(candles: list[Candle], tf: TF, atr: float, now: int, swept_ids: set[str] | None = None,
                 p: SweepParams = DEFAULT_SWEEP) -> list[dict]:
    """Resting (un-swept) liquidity on ONE timeframe from its own closed candles (display / context only).

      pool      = a significant swing high (buy-side liquidity, above price) / swing low (sell-side, below price): a `pivot_k` fractal whose
                  swing height is >= `pool_min_swing_atr` x ATR, made at most `pool_lookback` bars ago.
      equal     = highs / lows within `pool_touch_tol_atr` x ATR are ONE pool with touches = N (level = the extreme, anchor = the oldest), also when
                  the later one trades more than the sweep floor beyond the earlier one: an equal level is not a take (approved). Not joined if any
                  bar between them took the combined level.
      RESTING   = no later closed bar has traded beyond the pool level (the sweep detector's own `taken` test). It stays listed until it is swept.
      SWEPT     = it was swept: either that sweep is one of `swept_ids` (the active sweeps drawn as SWP), or the pool was older than the sweep
                  detector's `lookback` when taken and the same sweep rules (poke, close back, expiry) hold over `pool_lookback` (approved;
                  `sweep_id` None: it is a pool status only, never a sweep, a sweep context or a signal). Never resting liquidity.
      gone      = taken without a sweep (acceptance beyond / a failed breakout / a deep poke): the structure broke through it, so it is dropped.
    Per timeframe the `pool_max_per_side` nearest resting pools per side are kept (nearest to the last close).
      liquidity = "external" when the pool IS the recent range's extreme (highest high / lowest low of the last `pool_lookback` bars, within the
                  equal-level tolerance; for a SWEPT pool, the range before its sweep bar), else "internal". A label only."""
    cs = _closed(candles, tf, now)
    if len(cs) < 2 * p.pivot_k + 3 or atr <= 0:
        return []
    n, floor, k = len(cs), p.floor(atr, tf), p.pivot_k
    swept_ids = swept_ids or set()
    last = cs[-1].c
    tol = p.pool_touch_tol_atr * atr
    out: list[dict] = []
    for high in (True, False):
        raw: list[dict] = []
        groups = _equal_groups(cs, tf, atr, high, p)       # equal highs / lows joined in time order
        for g in groups:
            level, first, touches = g["level"], g["members"][0], len(g["members"])
            if not any(_pool_taken(c, level, high, floor) for c in cs[g["members"][-1] + 1:]):
                raw.append({"level": level, "pi": first, "touches": touches, "status": "RESTING", "sweep_id": None, "swept_ts": None})
                continue
            for pi in reversed(g["members"]):
                own = cs[pi].h if high else cs[pi].l
                r = _one(cs, tf, pi, high, atr, p)
                sid = f"sweep-{'bearish' if high else 'bullish'}-{tf.value}-{cs[r['sweep_idx']].ts}" if r else None
                if not (sid and sid in swept_ids):
                    sid = None
                    j = next((x for x in range(pi + 1, n) if _pool_taken(cs[x], own, high, floor)), None)
                    if r is not None or j is None or n - 1 - pi <= p.lookback:
                        continue
                    # the pool is older than the sweep lookback: pool status only. What counts is the age at the SWEEP bar, so an
                    # earlier poke that did not qualify (while the pool was young) does not hide a later sweep of the old pool.
                    r = _one(cs, tf, pi, high, atr, replace(p, lookback=p.pool_lookback))
                    if r is None or r["status"] != "active" or r["sweep_idx"] - pi <= p.lookback:
                        continue
                raw.append({"level": own, "pi": pi, "touches": touches, "status": "SWEPT", "sweep_id": sid, "swept_ts": cs[r["sweep_idx"]].ts})
                break                                        # else: taken without a sweep = structurally broken, dropped
        # equal highs / lows -> one pool (RESTING pools only; a swept pool stands alone)
        resting = sorted((r for r in raw if r["status"] == "RESTING"), key=lambda r: r["level"], reverse=high)
        merged: list[dict] = []
        for r in resting:
            if merged and abs(merged[-1]["level"] - r["level"]) <= tol:
                merged[-1]["touches"] += r["touches"]
                merged[-1]["pi"] = min(merged[-1]["pi"], r["pi"])
            else:
                merged.append(dict(r))
        merged = [m for m in merged if (m["level"] > last if high else m["level"] < last)]    # buy-side above price, sell-side below
        merged.sort(key=lambda m: abs(m["level"] - last))
        # SWEPT pools get the same treatment under their own cap: only the side they belong to, nearest first,
        # equal levels merged, at most pool_max_per_side per side (they used to bypass all of it).
        swept = sorted((r for r in raw if r["status"] == "SWEPT"), key=lambda r: r["level"], reverse=high)
        swept_merged: list[dict] = []
        for r in swept:
            if swept_merged and abs(swept_merged[-1]["level"] - r["level"]) <= tol:
                swept_merged[-1]["touches"] += r["touches"]
                swept_merged[-1]["pi"] = min(swept_merged[-1]["pi"], r["pi"])
            else:
                swept_merged.append(dict(r))
        # an old pool (no SWP marker) stays listed while its sweep is active, even if one close sits back beyond the level
        swept_merged = [m for m in swept_merged if m["sweep_id"] is None or (m["level"] > last if high else m["level"] < last)]
        swept_merged.sort(key=lambda m: abs(m["level"] - last))
        for m in merged[:p.pool_max_per_side] + swept_merged[:p.pool_max_per_side]:
            end = n if m["swept_ts"] is None else next(i for i, c in enumerate(cs) if c.ts == m["swept_ts"])
            span = cs[max(0, n - p.pool_lookback):end] or cs[:end]
            extreme = max(c.h for c in span) if high else min(c.l for c in span)
            external = (m["level"] >= extreme - tol) if high else (m["level"] <= extreme + tol)
            out.append({
                "liquidity": "external" if external else "internal",
                "id": f"pool-{'high' if high else 'low'}-{tf.value}-{cs[m['pi']].ts}", "kind": "liquidity_pool", "tf": tf.value,
                "type": "high" if high else "low", "side_liquidity": "buy-side (resting high)" if high else "sell-side (resting low)",
                "level": round(m["level"], 3), "pivot_ts": cs[m["pi"]].ts, "touches": m["touches"], "status": m["status"],
                "sweep_id": m["sweep_id"], "swept_ts": m["swept_ts"], "age_bars": n - 1 - m["pi"],
                "distance": round(m["level"] - last, 2), "role": "context", "counts": False, "creates_trade": False,
            })
    return out


def scan_pools(candles_by_tf: dict[TF, list[Candle]], atr_by_tf: dict[TF, float], sweeps: list[dict], now: int,
               p: SweepParams = DEFAULT_SWEEP) -> list[dict]:
    """Resting liquidity pools on EVERY timeframe M5..W1, each from its own candles. Context only."""
    ids = {s["id"] for s in sweeps if s.get("status", "active") == "active"}
    out: list[dict] = []
    for tf in POOL_TFS:
        out += detect_pools(candles_by_tf.get(tf) or [], tf, atr_by_tf.get(tf, 0.0), now, ids, p)
    return sorted(out, key=lambda r: (-TF(r["tf"]).seconds, abs(r["distance"])))


def sweep_matches(w: dict, s: dict) -> bool:
    """v5.25.4: a pin / rejection signal belongs to a sweep when it is the SAME timeframe and direction, its candle opened
    after the sweep bar and no later than the sweep's validity end (confirm_ts + expiry_bars x TF seconds: the sweep's whole
    active life, not just the 1-2 confirming bars), and the swept level sits in the signal's zone band (+ the sweep tolerance).
    Context only: it never creates, counts or scores anything."""
    ts = s.get("ts")
    if w.get("status", "active") != "active":                  # expired / invalidated sweeps attach nothing (a missing status = active)
        return False
    if ts is None or w["tf"] != s.get("tf") or w["bias"] != s.get("side"):
        return False
    if not (w["sweep_ts"] <= ts <= w.get("valid_until_ts", w["confirm_ts"])):
        return False
    top, bot = s.get("zone_top"), s.get("zone_bottom")
    if top is None or bot is None:
        return True
    tol = float(w.get("tolerance") or 0.0)
    return bot - tol <= w["level"] <= top + tol


def annotate_signals(signals: list[dict], sweeps: list[dict]) -> list[dict]:
    """Additive: a COPY of each zone-rejection signal that a sweep (same TF, direction, level; anywhere in the sweep's active
    life) led to gets `sweep_context`. Nothing else about the signal (class, counts, SL, RR, score) is touched, and no
    signal is ever created from a sweep."""
    if not sweeps:
        return signals
    out = []
    for s in signals:
        m = next((w for w in sweeps if sweep_matches(w, s)), None)
        out.append({**s, "sweep_context": {"id": m["id"], "level": m["level"], "type": m["type"]}} if m else s)
    return out
