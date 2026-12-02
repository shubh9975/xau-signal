"""E10 hack-candle hit rate per timeframe (H1, H4, D1, W1) on an M5 CSV.

    python -m backtest.hack_stats --csv ../data/xau_m5.csv [--k 1.0 --horizon 10]

For every hack (bullish and bearish), from the follow-through candle's close: does price move k×ATR in the
hack's direction before it moves k×ATR against it, within `horizon` bars? Compared with the same test from
every candle's close in the same direction (base rate). A hack has an edge only if "cont %" clearly beats
"base %" with a decent count. Tune hack_* in EngineParams via --impulse-atr etc. and re-run.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace

from app.data.candle_builder import resample
from app.engine.entities import Candle, Side, TF
from app.engine.hack import find_hacks
from app.engine.params import DEFAULT_PARAMS, EngineParams
from app.engine.structure import atr_series


def _first_hit(candles: list[Candle], i: int, side: Side, dist: float, horizon: int) -> str:
    entry = candles[i].c
    up, dn = entry + dist, entry - dist
    for c in candles[i + 1:i + 1 + horizon]:
        hit_up, hit_dn = c.h >= up, c.l <= dn
        if hit_up and hit_dn:
            return "both"                                     # same bar: ambiguous, counted separately
        if hit_up:
            return "cont" if side is Side.BUY else "rev"
        if hit_dn:
            return "cont" if side is Side.SELL else "rev"
    return "none"


def stats(candles: list[Candle], tf: TF, p: EngineParams = DEFAULT_PARAMS, k: float = 1.0,
          horizon: int = 10) -> list[dict]:
    atrs = atr_series(candles)
    rows = []
    for side in (Side.BUY, Side.SELL):
        res = {"cont": 0, "rev": 0, "none": 0, "both": 0}
        base = {"cont": 0, "rev": 0, "none": 0, "both": 0}
        n = 0
        for i in range(20, len(candles) - 1):                 # walk forward: ATR known at bar i only
            base[_first_hit(candles, i, side, k * atrs[i], horizon)] += 1
        seen = set()
        for i in range(20, len(candles)):
            for h in find_hacks(candles[max(0, i - p.hack_window - 1):i + 1], tf, atrs[i], side, None, p):
                if h.follow_ts == candles[i].ts and h.follow_ts not in seen:
                    seen.add(h.follow_ts)
                    res[_first_hit(candles, i, side, k * atrs[i], horizon)] += 1
                    n += 1
        decided, bdec = res["cont"] + res["rev"], base["cont"] + base["rev"]
        rows.append({"tf": tf.value, "side": side.value, "hacks": n,
                     "cont_pct": round(100 * res["cont"] / decided, 1) if decided else None,
                     "base_pct": round(100 * base["cont"] / bdec, 1) if bdec else None,
                     "undecided": res["none"] + res["both"]})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", help="M5 CSV t,o,h,l,c (omit for mock data: pipeline check only)")
    ap.add_argument("--k", type=float, default=1.0, help="target/adverse distance in ATRs")
    ap.add_argument("--horizon", type=int, default=10, help="bars to wait for either side")
    ap.add_argument("--impulse-atr", type=float, default=DEFAULT_PARAMS.hack_impulse_atr)
    ap.add_argument("--impulse-frac", type=float, default=DEFAULT_PARAMS.hack_impulse_body_frac)
    ap.add_argument("--follow-frac", type=float, default=DEFAULT_PARAMS.hack_follow_max_frac)
    ap.add_argument("--window", type=int, default=DEFAULT_PARAMS.hack_window)
    a = ap.parse_args()
    p = replace(DEFAULT_PARAMS, hack_impulse_atr=a.impulse_atr, hack_impulse_body_frac=a.impulse_frac,
                hack_follow_max_frac=a.follow_frac, hack_window=a.window)
    if a.csv:
        from backtest.runner import load_csv
        m5, src = load_csv(a.csv), a.csv
    else:
        from app.data.adapters.mock import MockHistory, MockMarket
        from backtest.runner import MOCK_END_TS
        m5 = asyncio.run(MockHistory(MockMarket(seed=7), days=400, end_ts=MOCK_END_TS).fetch(TF.M5, 10**7))
        src = "MOCK (pipeline check only, says nothing about edge)"
    print(f"data: {src} | k={a.k} ATR, horizon={a.horizon} bars | impulse ≥{p.hack_impulse_atr} ATR & "
          f"≥{p.hack_impulse_body_frac:.0%} of range, follow ≤{p.hack_follow_max_frac:.0%} of impulse, "
          f"window {p.hack_window}")
    print(f"{'tf':<4}{'side':<6}{'hacks':>7}{'cont %':>9}{'base %':>9}{'undecided':>11}")
    for tf in (TF.H1, TF.H4, TF.D1, TF.W1):
        for r in stats(resample(m5, tf), tf, p, a.k, a.horizon):
            f = lambda v: "-" if v is None else f"{v:.1f}"
            print(f"{r['tf']:<4}{r['side']:<6}{r['hacks']:>7}{f(r['cont_pct']):>9}{f(r['base_pct']):>9}"
                  f"{r['undecided']:>11}")


if __name__ == "__main__":
    main()
