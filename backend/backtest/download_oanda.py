"""Download XAUUSD M5 history from OANDA into a backtest CSV (t,o,h,l,c; t = unix seconds UTC).

    export OANDA_API_TOKEN=...        # practice token is fine for history; never pass it as an argument
    python -m backtest.download_oanda --months 12 --out data/xau_m5.csv
    python -m backtest.download_oanda --months 12 --out data/xau_m5.csv   # re-run = resume where it stopped

Pages OANDA v20 /candles 5000 bars at a time (mid prices, complete bars only, UTC alignment),
retries 429/5xx with backoff, and appends atomically so an interrupted download can be resumed.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

import httpx

HOSTS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}
GRAN_S = {"M1": 60, "M5": 300, "M15": 900}


def _last_ts(path: Path) -> int | None:
    if not path.exists() or path.stat().st_size == 0:
        return None
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - 4096))
        lines = f.read().decode().strip().splitlines()
    for line in reversed(lines):
        head = line.split(",")[0]
        if head.isdigit():
            return int(head)
    return None


def fetch_page(client: httpx.Client, base: str, token: str, instrument: str, gran: str, from_ts: int,
               count: int = 5000, retries: int = 6) -> list[list]:
    params = {"granularity": gran, "price": "M", "from": str(from_ts), "count": count,
              "alignmentTimezone": "UTC", "dailyAlignment": 0}
    headers = {"Authorization": f"Bearer {token}", "Accept-Datetime-Format": "UNIX"}
    delay = 1.0
    for attempt in range(retries + 1):
        try:
            r = client.get(f"{base}/v3/instruments/{instrument}/candles", params=params, headers=headers)
        except httpx.HTTPError as e:
            if attempt == retries:
                raise SystemExit(f"network error: {e!r}")
            time.sleep(delay)
            delay = min(delay * 2, 30)
            continue
        if r.status_code in (401, 403):
            raise SystemExit(f"OANDA HTTP {r.status_code}: check OANDA_API_TOKEN and --env")
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == retries:
                raise SystemExit(f"OANDA HTTP {r.status_code} after {retries} retries")
            time.sleep(float(r.headers.get("Retry-After", delay)))
            delay = min(delay * 2, 30)
            continue
        if r.status_code >= 400:
            raise SystemExit(f"OANDA HTTP {r.status_code}: {r.text[:200]}")
        rows = []
        for c in r.json().get("candles", []):
            if not c.get("complete"):
                continue
            m = c["mid"]
            rows.append([int(float(c["time"])), float(m["o"]), float(m["h"]), float(m["l"]), float(m["c"])])
        return rows
    return []


def download(out: Path, months: float, token: str, env: str = "practice", instrument: str = "XAU_USD",
             gran: str = "M5", client: httpx.Client | None = None, now: float | None = None,
             pause_s: float = 0.2) -> int:
    now = now or time.time()
    step = GRAN_S[gran]
    out.parent.mkdir(parents=True, exist_ok=True)
    last = _last_ts(out)
    start = (last + step) if last else int(now - months * 30.44 * 86400) // step * step
    new = 0
    client = client or httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0))
    write_header = last is None
    with out.open("a", newline="") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(["t", "o", "h", "l", "c"])
        cursor = start
        while cursor < now - step:
            rows = [r for r in fetch_page(client, HOSTS[env], token, instrument, gran, cursor) if r[0] >= cursor]
            if not rows:
                break                                        # nothing newer yet
            w.writerows(rows)
            f.flush()
            new += len(rows)
            cursor = rows[-1][0] + step
            print(f"\r{new:>8} bars … up to {time.strftime('%Y-%m-%d %H:%M', time.gmtime(rows[-1][0]))} UTC",
                  end="", file=sys.stderr, flush=True)
            time.sleep(pause_s)
    print(file=sys.stderr)
    return new


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=float, default=12)
    ap.add_argument("--out", default="data/xau_m5.csv")
    ap.add_argument("--env", choices=["practice", "live"], default=os.environ.get("OANDA_ENV", "practice"))
    ap.add_argument("--instrument", default="XAU_USD")
    a = ap.parse_args()
    token = os.environ.get("OANDA_API_TOKEN", "")
    if not token:
        raise SystemExit("set OANDA_API_TOKEN in the environment first (not as a command-line argument)")
    n = download(Path(a.out), a.months, token, a.env, a.instrument)
    print(f"added {n} bars to {a.out}")


if __name__ == "__main__":
    main()
