"""Ground truth: compare the engine's zones with YOUR hand-marked zones, on real Twelve Data XAU/USD bars.

    make zone-truth          (reads TWELVEDATA_API_KEY from backend/.env; 4 API credits)
    make zone-truth-offline  (0 credits: re-uses the bars the last run saved in backend/zone_truth_bars/)

Each run saves the bars it downloaded as CSV (prices only, no key) in backend/zone_truth_bars/. You can attach
those 4 files in chat so the zone builder can be checked on exactly your data.

For every row it prints MATCH / CLOSE / MISMATCH / NOT FOUND, the zone the engine built, its 3 touches
(UTC date + candle high/low/body) so you can check them on TradingView, and every swing inside your
band so a mismatch can be explained, never hidden. Your levels are never moved to fit the code.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.data.adapters.base import RateLimited
from app.data.adapters.twelvedata import TwelveDataREST
from app.engine.entities import TF
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.structure import atr_series, read_structure
from statistics import median

from dataclasses import replace

from app.engine.entities import Candle
from app.engine.zones import cluster, mark_zones, zone_pivots, zone_swing_k

# (tf, kind, bottom, top, note)  — exactly as you marked them
TRUTH = [
    (TF.H1, "support", 3841.00, 3853.00, "1h support"),
    (TF.H1, "resistance", 3878.00, 3888.00, "1h resistance"),
    (TF.H4, "support", 3649.00, 3674.50, "4h support (you count 4 touches)"),
    (TF.D1, "resistance", 3960.00, 4020.90, "daily resistance (you count 4 touches)"),
    (TF.W1, "support", 3473.00, 3537.10, "weekly support, your 3,501.50 inside"),
]
MARKED = [(TF.W1, 3501.50), (TF.W1, 3254.34), (TF.W1, 3402.588), (TF.W1, 3201.507)]
BARS = {TF.H1: 5000, TF.H4: 3000, TF.D1: 1500, TF.W1: 600}


def d(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def verdict(zb: float, zt: float, b: float, t: float) -> str:
    db, dt = abs(zb - b), abs(zt - t)
    if db <= 1.0 and dt <= 1.0:
        return "MATCH"
    if db <= 3.0 and dt <= 3.0:
        return "CLOSE"
    return "MISMATCH"


CACHE = Path(__file__).resolve().parents[1] / "zone_truth_bars"


def save(tf, cs):
    CACHE.mkdir(exist_ok=True)
    with open(CACHE / f"{tf.value}.csv", "w") as fh:
        fh.write("ts,open,high,low,close\n")
        for c in cs:
            fh.write(f"{c.ts},{c.o},{c.h},{c.l},{c.c}\n")


def load(tf):
    rows = (CACHE / f"{tf.value}.csv").read_text().splitlines()[1:]
    return [Candle(int(r[0]), *map(float, r[1:5])) for r in (x.split(",") for x in rows)]


def evaluate(tf, cs, h1, kind, b, t, p):
    atrs = atr_series(cs, p.atr_period)
    st = read_structure(cs, p, atrs)
    piv = zone_pivots(cs, atrs, tf, p, st.pivots)
    zs = mark_zones(cs, tf, atrs, piv, p, h1 if h1[0].ts <= cs[0].ts else None)
    cands = [z for z in zs if z.top >= b - 5 and z.bottom <= t + 5]
    best = None
    if cands:
        def iou(z):
            inter = max(0.0, min(z.top, t) - max(z.bottom, b))
            return inter / max(max(z.top, t) - min(z.bottom, b), 1e-9)
        best = max(cands, key=iou)
    if best is None:
        v = "NOT FOUND"
    else:
        v = verdict(best.bottom, best.top, b, t)
        born = "support" if best.touches[0].from_side == "above" else "resistance"
        if born != kind:
            v = "MISMATCH"
    return v, best, piv, atrs


def fmt_zone(z):
    return "—" if z is None else f"{z.bottom:,.2f}–{z.top:,.2f} ({z.top - z.bottom:.0f} wide)"


def sweep_rows(tf):
    """Alternatives printed beside the current setting, so one run shows which value fits your chart."""
    if tf in (TF.H1, TF.M30):
        rows = [("v5.6 grouping (no merge)", replace(P, cluster_merge=False)),
                ("v5.7 grouping (merge same area)", replace(P, cluster_merge=True)),
                ("wick-only grouping", replace(P, cluster_by="wick")),
                ("tolerance 0.50 ATR", replace(P, cluster_tol_atr=0.50))]
        return [(f"{name} [current]" if p == P else name, p) for name, p in rows]
    out = []
    for k in (1.0, 0.75, 0.6, 0.5, 0.4, 0.3):
        zk = tuple((n, k if n == tf.value else v) for n, v in P.zone_swing_k)
        cur = " [current]" if k == zone_swing_k(tf, P) else ""
        out.append((f"swing size {k} ATR{cur}", replace(P, zone_swing_k=zk)))
        if tf is TF.W1:
            out.append((f"swing size {k} ATR, body-to-wick bounds", replace(P, zone_swing_k=zk, zone_build=())))
    return out


async def main() -> int:
    offline = "--offline" in sys.argv
    data = {}
    if offline:
        try:
            data = {tf: load(tf) for tf in BARS}
        except OSError:
            print(f"no saved bars in {CACHE}: run make zone-truth once first")
            return 2
        print(f"offline: bars from {CACHE} (0 credits)")
    else:
        key = os.environ.get("TWELVEDATA_API_KEY", "")
        if not key:
            print("TWELVEDATA_API_KEY missing (put it in backend/.env)")
            return 2
        rest = TwelveDataREST(key, "https://api.twelvedata.com", "XAU/USD", credits_per_min=8)
        for tf, n in BARS.items():
            for attempt in range(6):                     # free plan: 8 calls/min shared with the running app
                try:
                    data[tf] = await rest.fetch(tf, n)
                    break
                except RateLimited as e:
                    if "daily" in str(e) or attempt == 5:
                        print(f"Twelve Data limit: {e}. Try again later.")
                        return 3
                    print(f"  {tf.value}: per-minute limit reached (the running app shares it); waiting 65 s…")
                    await asyncio.sleep(65)
            save(tf, data[tf])
        print(f"saved the bars to {CACHE} (attach these CSVs in chat if asked; prices only, no key)")
    for tf in BARS:
        print(f"{len(data[tf])} {tf.value} bars  ({d(data[tf][0].ts)} → {d(data[tf][-1].ts)})")
    h1 = data[TF.H1]
    price = h1[-1].c
    print(f"\nlast price {price:,.2f}\nsettings: grouping {P.cluster_by}{' + merge' if P.cluster_merge else ''}, "
          f"tolerance {P.cluster_tol_atr} ATR, zone swing size {dict(P.zone_swing_k)}, bounds {dict(P.zone_build) or 'body-to-wick'}\n")
    rows = []
    for tf, kind, b, t, note in TRUTH:
        cs = data[tf]
        want_l = kind == "support"
        v, best, piv, atrs = evaluate(tf, cs, h1, kind, b, t, P)
        print("=" * 100)
        print(f"{note}: YOUR {tf.value} {kind} {b:,.2f}–{t:,.2f}")
        if best is None:
            print("  engine: no zone overlapping your band")
        else:
            born = "support" if best.touches[0].from_side == "above" else "resistance"
            print(f"  engine: {best.bottom:,.2f}–{best.top:,.2f}  ({born} touches, state {best.state.value},"
                  f" flipped {best.flipped}, now {best.role.value})  Δbottom {best.bottom - b:+.2f}  Δtop {best.top - t:+.2f}")
            for i, tch in enumerate(best.touches, 1):
                c = cs[tch.idx]
                print(f"    touch {i}: {d(c.ts)}  O {c.o:,.2f} H {c.h:,.2f} L {c.l:,.2f} C {c.c:,.2f}  "
                      f"body {c.body_bottom:,.2f}–{c.body_top:,.2f}")
            if born != kind:
                print(f"  ! built from {born} swings, you marked {kind} (see question A)")
        # every same-kind swing in or near your band, with its group, so the grouping is visible
        same_all = [pv for pv in piv if pv.kind == ("L" if want_l else "H")]
        pa = median(atrs[pv.idx] for pv in same_all if atrs[pv.idx] > 0) if same_all else 0.0
        tol = P.cluster_tol_atr * pa
        groups = cluster(same_all, tol, P.width_max_atr * pa, P.min_bars_between_touches, P.cluster_by, P.cluster_merge)
        gid = {pv.idx: gi for gi, g in enumerate(groups) for pv in g}
        used = {tch.idx for tch in best.touches} if best else set()
        near = [pv for pv in piv if b - 15 <= pv.price <= t + 15]
        print(f"  swing size {zone_swing_k(tf, P)} ATR, grouping tolerance {tol:.2f}; swings within $15 of your band "
              f"({len(near)}):" + (" none" if not near else ""))
        for pv in near:
            c = cs[pv.idx]
            inb = "in band" if b - 2 <= pv.price <= t + 2 else "OUTSIDE"
            g = f"group {gid[pv.idx]} ({len(groups[gid[pv.idx]])} swings)" if pv.idx in gid else "other side"
            print(f"    {'low ' if pv.kind == 'L' else 'high'} {d(c.ts)}  wick {pv.price:,.2f}  body edge {pv.body_edge:,.2f}"
                  f"  {inb:<8} {g}{'  ← used' if pv.idx in used else ''}")
        print("  alternatives (same bars):")
        for label, alt in sweep_rows(tf):
            av, az, apiv, _ = evaluate(tf, cs, h1, kind, b, t, alt)
            n_in = sum(1 for pv in apiv if pv.kind == ("L" if want_l else "H") and b - 2 <= pv.price <= t + 2)
            print(f"    {label:<46} {n_in:>2} swings in band  → {av:<9} {fmt_zone(az)}")
        print(f"  RESULT: {v}")
        rows.append((note, v))
    levels = json.loads((Path(__file__).resolve().parents[1] / "marked_levels.json").read_text())
    have = {round(float(x["price"]), 3) for x in levels if "price" in x}
    for tf, lv in MARKED:
        ok = round(lv, 3) in have
        rows.append((f"marked {tf.value} level {lv:,.2f}", "MATCH (drawn as your marked level)" if ok else "MISSING"))
    print("\n" + "=" * 100 + "\nSUMMARY")
    for note, v in rows:
        print(f"  {v:<36} {note}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
