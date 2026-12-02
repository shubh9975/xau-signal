"""Hack (E10) and X-setup (E11) evaluation per timeframe over the last 6 and 12 months of an M5 CSV.

    python -m backtest.pattern_stats --csv ../data/xau_m5.csv [--sweep] [--out backtest/pattern_report.json]

Hack: does price move k×ATR in the hack's direction before k×ATR against it within `horizon` bars
(cont %), compared with the same test from every bar (base %)?

X-setup: the trades are simulated with the rules in app/engine/xpattern.py:
- entry on the pullback to the X level;
- SL beyond R2/S2 with the $10 floor / $17 cap (risk above $17 → SKIPPED);
- TP1 at 2R; a same-bar SL/TP counts as SL; expiry after `max_hold` bars at the close;
  $0.30 spread charged per trade; one trade per breakout bar/side (overlapping triangles counted once).
Pivots count only from their zigzag confirmation bar (no look-ahead).

--sweep adds one-at-a-time parameter sensitivity around the defaults.
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace

from app.data.candle_builder import resample
from app.engine.entities import Candle, TF
from app.engine.params import DEFAULT_PARAMS, EngineParams
from app.engine.structure import atr_series, zigzag
from app.engine.xpattern import detect_x, simulate
from backtest.hack_stats import stats as hack_stats

TFS = (TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1)


SPREAD = 0.30                                              # $ per round trip, charged on every X trade


def x_stats(candles: list[Candle], tf: TF, p: EngineParams = DEFAULT_PARAMS, max_hold: int = 48,
            since_ts: int = 0, spread: float = SPREAD) -> dict:
    atrs = atr_series(candles, p.atr_period)
    pivots = zigzag(candles, atrs, p.swing_k_atr)
    seen, fired, rows = set(), set(), []
    for k in range(4, len(pivots) + 1):
        for x in detect_x(candles, tf, pivots[max(0, k - 8):k], atrs, p, None, max_pivots=8):
            key = (x.r1.idx, x.r2.idx, x.s1.idx, x.s2.idx)
            if key in seen or candles[x.breakout_idx].ts < since_ts:
                continue
            seen.add(key)
            if (x.breakout_idx, x.side) in fired:              # overlapping triangles, same breakout: one trade
                continue
            fired.add((x.breakout_idx, x.side))
            out, r = simulate(x, candles, max_hold)
            if x.state == "RETEST":
                r -= spread / abs(x.entry - x.sl)              # cost in R
            rows.append((x, out, r))
    trades = [(x, o, r) for x, o, r in rows if x.state == "RETEST"]
    wins = sum(1 for _, o, _ in trades if o == "TP1")
    losses = sum(1 for _, o, _ in trades if o == "SL")
    total_r = sum(r for _, _, r in trades)
    count = lambda s: sum(1 for x, _, _ in rows if x.state == s)
    return {"tf": tf.value, "breakouts": len(rows), "trades": len(trades), "missed": count("MISSED"),
            "failed": count("FAILED"), "skipped_risk": count("SKIPPED"), "wins": wins, "losses": losses,
            "win_pct": round(100 * wins / (wins + losses), 1) if wins + losses else None,
            "avg_r": round(total_r / len(trades), 2) if trades else None, "total_r": round(total_r, 1),
            "buy": sum(1 for x, _, _ in trades if x.side.value == "BUY"),
            "sell": sum(1 for x, _, _ in trades if x.side.value == "SELL")}


def _window(m5: list[Candle], months: float) -> tuple[list[Candle], int]:
    """Candles for the window plus a 30-day warm-up (ATR / pivots); stats count from `since`."""
    since = m5[-1].ts - int(months * 30.44 * 86400)
    return [c for c in m5 if c.ts >= since - 30 * 86400], since


def run(m5: list[Candle], months_list=(6, 12), p: EngineParams = DEFAULT_PARAMS, sweep: bool = False) -> dict:
    rep: dict = {"windows": {}}
    for months in months_list:
        cs, since = _window(m5, months)
        w = {"hack": [], "x": []}
        for tf in TFS:
            bars = cs if tf is TF.M5 else resample(cs, tf)
            hs = hack_stats([b for b in bars], tf, p)
            w["hack"] += hs
            w["x"].append(x_stats(bars, tf, p, since_ts=since))
        rep["windows"][f"{months}m"] = w
    if sweep:
        cs, since = _window(m5, max(months_list))
        grid = {
            "x_retest_tol_atr": (0.05, 0.10, 0.25), "x_sl_anchor": ("recent", "extreme"),
            "x_min_height_atr": (1.0, 1.5, 2.5), "x_retest_bars": (6, 12, 24),
        }
        hgrid = {"hack_impulse_atr": (0.8, 1.0, 1.2), "hack_follow_max_frac": (0.3, 0.4, 0.5)}
        tf_bars = {tf: (cs if tf is TF.M5 else resample(cs, tf)) for tf in TFS}
        rep["sweep_x"] = []
        for name, vals in grid.items():
            for v in vals:
                q = replace(p, **{name: v})
                rows = [x_stats(tf_bars[tf], tf, q, since_ts=since) for tf in TFS]
                t = sum(r["trades"] for r in rows)
                w_ = sum(r["wins"] for r in rows)
                l_ = sum(r["losses"] for r in rows)
                rep["sweep_x"].append({"param": name, "value": v, "trades": t,
                                       "win_pct": round(100 * w_ / (w_ + l_), 1) if w_ + l_ else None,
                                       "total_r": round(sum(r["total_r"] for r in rows), 1)})
        rep["sweep_hack"] = []
        for name, vals in hgrid.items():
            for v in vals:
                q = replace(p, **{name: v})
                for tf in (TF.M15, TF.H1, TF.H4):
                    for r in hack_stats(tf_bars[tf], tf, q):
                        rep["sweep_hack"].append({"param": name, "value": v, **r})
    return rep


def print_report(rep: dict) -> None:
    f = lambda v: "-" if v is None else str(v)
    for wname, w in rep["windows"].items():
        print(f"\n=== last {wname} ===")
        print("HACK (E10)   tf   side  hacks  cont%  base%")
        for r in w["hack"]:
            print(f"             {r['tf']:<4} {r['side']:<5}{r['hacks']:>6}{f(r['cont_pct']):>7}{f(r['base_pct']):>7}")
        print("X-SETUP (E11) tf  breakouts trades buy/sell missed failed skip>$20  win%   avgR  totalR")
        for r in w["x"]:
            print(f"             {r['tf']:<4}{r['breakouts']:>9}{r['trades']:>7}  {r['buy']:>3}/{r['sell']:<4}"
                  f"{r['missed']:>7}{r['failed']:>7}{r['skipped_risk']:>9}{f(r['win_pct']):>7}"
                  f"{f(r['avg_r']):>7}{r['total_r']:>8}")
    if "sweep_x" in rep:
        print("\nX sensitivity (all TFs, longest window): param value -> trades win% totalR")
        for r in rep["sweep_x"]:
            print(f"  {r['param']:<18}{str(r['value']):<8} {r['trades']:>5} {f(r['win_pct']):>6} {r['total_r']:>8}")
        print("\nHack sensitivity (M15/H1/H4, longest window): param value tf side -> hacks cont% base%")
        for r in rep["sweep_hack"]:
            print(f"  {r['param']:<22}{str(r['value']):<5}{r['tf']:<4}{r['side']:<5}{r['hacks']:>6}"
                  f"{f(r['cont_pct']):>7}{f(r['base_pct']):>7}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="M5 CSV t,o,h,l,c")
    ap.add_argument("--months", default="6,12")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--out", default="backtest/pattern_report.json")
    a = ap.parse_args()
    from backtest.runner import load_csv
    m5 = load_csv(a.csv)
    print(f"data: {a.csv}: {len(m5):,} M5 bars, {time.strftime('%Y-%m-%d', time.gmtime(m5[0].ts))} → "
          f"{time.strftime('%Y-%m-%d', time.gmtime(m5[-1].ts))}")
    rep = run(m5, tuple(float(m) for m in a.months.split(",")), DEFAULT_PARAMS, a.sweep)
    print_report(rep)
    with open(a.out, "w") as fh:
        json.dump(rep, fh, indent=1, default=str)
    print(f"\n→ {a.out}")


if __name__ == "__main__":
    main()
