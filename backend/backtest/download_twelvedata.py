"""Download XAU/USD M5 history from Twelve Data into a backtest CSV (t,o,h,l,c; t = unix seconds UTC).

    export TWELVEDATA_API_KEY=...       # read from the environment only, never passed as an argument
    python -m backtest.download_twelvedata --months 24 --out ../data/xau_m5.csv
    (re-run = resume: only missing older/newer bars are fetched)

Pages /time_series 5000 bars at a time, newest → oldest (end_date paging), timezone=UTC, closed bars only.
Requests are paced to the plan's per-minute credits (TWELVEDATA_PLAN, default grow), so even the free
Basic plan works: 24 months of M5 ≈ 30 requests ≈ 4 min on Basic, under 1 min on Grow.
"""
from __future__ import annotations

import argparse
import csv
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

PLAN_PER_MIN = {"basic": 8, "grow": 55, "pro": 610}
PAGE = 5000
STEP = 300                                           # M5


def _fmt(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())


def _load(path: Path) -> dict[int, tuple]:
    if not path.exists():
        return {}
    with path.open() as f:
        return {int(r["t"]): (float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]))
                for r in csv.DictReader(f)}


def fetch_page(client: httpx.Client, key: str, symbol: str, end_ts: int, retries: int = 5) -> list[tuple]:
    """Up to PAGE closed bars with open time < end_ts, oldest first. [] when Twelve Data has nothing older."""
    params = {"symbol": symbol, "interval": "5min", "outputsize": PAGE, "timezone": "UTC", "order": "asc",
              "end_date": _fmt(end_ts - 1), "apikey": key}
    for attempt in range(retries):
        try:
            r = client.get("https://api.twelvedata.com/time_series", params=params, timeout=30)
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        code = int(body.get("code") or r.status_code) if isinstance(body, dict) and body.get("status") == "error" \
            else r.status_code
        if code in (401, 403):
            raise SystemExit(f"Twelve Data refused the key ({code}): {body.get('message', '')}")
        if code == 400 and "no data" in str(body.get("message", "")).lower():
            return []
        if code == 429 or code >= 500:
            time.sleep(min(60, 5 * 2 ** attempt))
            continue
        if code >= 400:
            raise SystemExit(f"Twelve Data error {code}: {body.get('message', '')}")
        return [(_parse(v["datetime"]), float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"]))
                for v in body.get("values", [])]
    raise SystemExit("Twelve Data: too many retries")


def download(out: Path, months: float, key: str, symbol: str = "XAU/USD", plan: str = "grow",
             client: httpx.Client | None = None, now: float | None = None, pace: bool = True) -> int:
    now = int(now or time.time())
    start = now - int(months * 30.44 * 86400)
    bars = _load(out)
    gap = 60.0 / max(1, PLAN_PER_MIN[plan] - 1) if pace else 0.0
    client = client or httpx.Client()
    added = 0

    def walk(end: int, stop: int) -> None:                     # page backwards from end down to stop
        nonlocal added
        while end > stop:
            page = [b for b in fetch_page(client, key, symbol, end) if b[0] + STEP <= now]
            if not page:
                return
            for b in page:
                if b[0] not in bars and b[0] >= start:
                    bars[b[0]] = b[1:]
                    added += 1
            print(f"  {_fmt(page[0][0])} → {_fmt(page[-1][0])}  ({len(bars):,} bars)", flush=True)
            if page[0][0] >= end:                              # provider ignored end_date: stop, don't loop
                return
            end = page[0][0]
            time.sleep(gap)

    if bars:
        walk(now, max(bars))                                   # newer bars since the last run
        walk(min(bars), start)                                 # then older ones, if any are missing
    else:
        walk(now, start)

    tmp = out.with_suffix(".tmp")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tmp.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "o", "h", "l", "c"])
        w.writerows([t, *bars[t]] for t in sorted(bars))
    tmp.replace(out)                                           # atomic: an interrupted run leaves the old file
    if bars:
        first = min(bars)
        print(f"{out}: {len(bars):,} bars, {_fmt(first)} → {_fmt(max(bars))} UTC (+{added:,} new)")
        if first > start + 7 * 86400:
            print(f"note: Twelve Data history on this plan starts {_fmt(first)}, later than the "
                  f"{months:g} months requested")
    return added


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--months", type=float, default=24)
    ap.add_argument("--out", default="../data/xau_m5.csv")
    ap.add_argument("--symbol", default="XAU/USD")
    ap.add_argument("--plan", choices=list(PLAN_PER_MIN), default=os.environ.get("TWELVEDATA_PLAN", "grow"))
    a = ap.parse_args()
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        raise SystemExit("set TWELVEDATA_API_KEY in the environment (never pass keys as arguments)")
    download(Path(a.out), a.months, key, a.symbol, a.plan)


if __name__ == "__main__":
    main()
