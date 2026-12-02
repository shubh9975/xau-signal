"""Fit raw confluence score → observed win-rate with isotonic regression (PAV).

    python -m backtest.calibrate backtest/report.json --out calibration.json
Then set CALIBRATION_PATH=calibration.json. Snapshots will report calibrated=true
and the displayed confidence becomes the historical TP1-or-better hit rate.
Only fit on REAL market data, never on the mock feed.
"""
from __future__ import annotations

import argparse
import json


def pav(xs: list[float], ys: list[float]) -> list[tuple[float, float]]:
    """Pool-adjacent-violators: monotone non-decreasing fit. Returns (x_mean, y_mean) blocks."""
    pts = sorted(zip(xs, ys))
    blocks: list[list[float]] = []          # [sum_x, sum_y, n]
    for x, y in pts:
        blocks.append([x, y, 1.0])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] > blocks[-1][1] / blocks[-1][2]:
            b = blocks.pop()
            blocks[-1] = [blocks[-1][0] + b[0], blocks[-1][1] + b[1], blocks[-1][2] + b[2]]
    return [(sx / n, sy / n) for sx, sy, n in blocks]


MIN_SAMPLES = 150          # below this an isotonic fit is mostly noise; don't show it to subscribers


def fit(trades: list[dict], min_samples: int = MIN_SAMPLES) -> dict:
    closed = [t for t in trades if t["outcome"] != "OPEN"]
    if len(closed) < min_samples:
        raise SystemExit(f"need >= {min_samples} closed trades, have {len(closed)}")
    xs = [float(t["raw_score"]) for t in closed]
    ys = [100.0 if t["r_multiple"] > 0 else 0.0 for t in closed]   # profitable outcome = hit
    pts = pav(xs, ys)
    pts = [(round(x, 2), round(min(95.0, max(5.0, y)), 1)) for x, y in pts]   # never show 0% / 100%
    return {"points": pts, "samples": len(closed)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--out", default="calibration.json")
    ap.add_argument("--min-samples", type=int, default=MIN_SAMPLES)
    ap.add_argument("--allow-mock", action="store_true", help="pipeline testing only; never ship the result")
    a = ap.parse_args()
    rep = json.load(open(a.report))
    src = str(rep.get("config", {}).get("data", ""))
    if src.startswith("MOCK") and not a.allow_mock:
        raise SystemExit("refusing to calibrate from MOCK data (use --allow-mock only to test the pipeline)")
    cal = fit(rep["trades"], a.min_samples)
    cal["source"] = src
    cal["early_exit"] = rep.get("config", {}).get("invalidate_on_close_inside")
    json.dump(cal, open(a.out, "w"), indent=1)
    print(f"wrote {a.out} from {cal['samples']} trades, {len(cal['points'])} points")


if __name__ == "__main__":
    main()
