# Local Testing, Mock Feed Verification & Real-Data Backtest

Everything here was run end to end on a fresh copy of the repo (18 Nov). No API keys are needed until §5.

**Requirements:** Python 3.11+ (tested on 3.13), Node 20+, `make`, `curl`. No Redis or Docker is needed locally;
an empty `REDIS_URL` uses the in-memory store.

---

## 1. Setup and tests (≈ 1 min)

```bash
make setup        # backend venv + deps, frontend deps, copies .env.example → .env (≈ 20 s)
make test         # 113 backend tests + 13 frontend tests + typecheck + production build (≈ 40 s)
make help         # every command with a one-line description
```

Expected: `113 passed` and `13 passed`, and `vite build` finishing without errors.

## 2. Run it on the mock feed

```bash
make dev          # backend :8000 + dashboard :3000 (or run make dev-backend / make dev-frontend in two terminals)
```

| Check | How | Expected |
|---|---|---|
| API is up | `curl localhost:8000/healthz` | `{"status":"ok"}` |
| Feed is live | `curl localhost:8000/api/v1/status` | `"status": "LIVE"`, `"source": "mock"`, `"is_mock": true` |
| Engine output | `curl "localhost:8000/api/v1/snapshot?mode=intraday"` | zones, bias, setup, < 50 ms |
| Dashboard | open http://localhost:3000 | chart moving, **LIVE** + **DEMO DATA** badges |
| API docs | http://localhost:8000/docs | Swagger UI (development only) |

**How to tell the mock tick generator is healthy:**

- Price moves every ~0.5 s, with spread around $0.30.
- `rejected_ticks` stays at 0 in `/api/v1/status`. The tick validator rejects spikes and stale or crossed quotes, so a rising count means the generator is broken.
- `age_s` stays under 2.
- The M5 candle on the chart grows and closes on the 5-minute boundary.
- The mock respects market hours unless `MOCK_IGNORE_MARKET_HOURS=true`, which is the default in `.env.example`, so it also works on weekends.

## 3. Test the signal broadcaster without keys

You don't need to wait for a real setup. The dev endpoint publishes a **TEST** alert through the same pipeline that real alerts use: bus → WebSocket fan-out → dashboard toast and notification. It is not stored in history, and it only exists when `DEV_TOOLS=true` and `ENVIRONMENT=development`. Production refuses to start with it enabled.

```bash
# terminal 1
make dev
# terminal 2: live stream in the terminal (ticks, snapshots, feed status, alerts)
make watch                     # MODE=scalp|intraday|swing, runs 60 s
# terminal 3
make test-signal               # SIDE=SELL MODE=scalp make test-signal  for other variants
```

Expected in `make watch`:

```
SIGNAL [TEST]  NEW ACTIVE BUY intraday entry=3063.9 sl=3051.4 tp1=3093.9 touch#3 latency=0.0ms
```

Expected in the dashboard: a toast with a **TEST** badge (Entry / SL / TP1 / reason) and a row in **Signal Alerts**. If you clicked *Enable notifications*, you also get a desktop notification titled `[TEST] …`.

**Replay the reference chart** (no backend needed): http://localhost:3000/?replay=reference plays back the 1H OANDA chart you shared, with the zones the engine marks on it.

## 4. Disconnect drill (feed resilience)

```bash
make drill-disconnect          # backend whose mock feed drops every 20 s (instead of make dev-backend)
make watch                     # in a second terminal
```

Expected:

- Every ~20 s the backend log shows `mock error: mock: simulated disconnect`.
- `reconnects` in `curl localhost:8000/api/v1/status` goes up by one each time (verified: 0 → 1 → 2 over 40 s).
- `status` stays `LIVE`, or shows `DEGRADED` ("Price updates are delayed") for a moment if the backoff takes longer than the lateness threshold. The mock reconnects within about 1 s, so usually the badge doesn't change.
- The chart continues. Ticks during the drop are simply missed, and the candle builder carries on.

States you can see on a real outage: `DEGRADED` means the fallback feed is active or ticks are late; `STALE` means no valid tick for `stale_after_s`, and every setup greys out; `MARKET_CLOSED` covers the weekend and the daily break. To see the degraded path, make the mock drop every 2 s:

```bash
cd backend && DEV_TOOLS=true FEEDS='["mock"]' MOCK_FAIL_EVERY_S=2 .venv/bin/uvicorn app.main:app --port 8000
```

The backoff grows with each failure. Within about 10 s `/api/v1/status` shows `DEGRADED` with `age_s` rising (verified). It becomes `STALE` once 30 s pass with no valid tick (`STALE_AFTER_S`).

## 5. Real-data backtest (Twelve Data)

### 5.1 Check your key (1 credit)
Your key is read from the environment only. Never pass it as an argument, never commit it, never paste it into chats.

```bash
export TWELVEDATA_API_KEY=xxxxxxxx      # Windows PowerShell:  $env:TWELVEDATA_API_KEY="xxxxxxxx"
export TWELVEDATA_PLAN=basic            # basic (free) | grow | pro: sets the request pacing
make check-feed                         # → OK  XAU/USD = 4,0xx.xx
```

If this fails with a plan or symbol error, XAU/USD isn't included in your plan. Check the symbol on the Twelve Data dashboard.

### 5.2 Download history

```bash
make download                           # MONTHS=24 by default → data/xau_m5.csv
```

- The download uses Twelve Data `/time_series` at 5min, in UTC, closed bars only, 5000 bars per request, paging from newest to oldest.
- Requests are paced to your plan's per-minute credits. On the free plan, 24 months is about 30 requests, roughly 4 min and about 30 of your 800 daily credits.
- It is resumable: a re-run fetches only bars that are missing. It retries on 429 and 5xx, and stops with a clear message on a bad key.
- If Twelve Data's intraday history is shorter than requested, it prints the actual start date. In that case, use what it has; if the backtest then shows fewer than 150 trades, see 5.4.
- Optional: `make download-oanda` does the same from an OANDA practice account.

**Use 24 months, not 12.** Calibration needs at least 150 closed trades (see 5.4). On mock data the engine produced about 40 trades per 90 days, so 12 months may fall short.

### 5.3 Run the comparison (early exit OFF vs ON)

```bash
make backtest                           # CSV=data/xau_m5.csv by default
```

The run is walk-forward: a 35-day warm-up, then one engine step per M15 bar, with outcomes read from the **engine's own trade book**. Those are exactly the rules subscribers see live. Output:

```
== early exit OFF  →  backtest/report.invalidate_off.json
mode      trades   win%   avg R   TP1  TP2   SL  INV  EXP  open
intraday      17     41   +1.57     1    4   10    0    2     0
...
== early exit ON   →  backtest/report.invalidate_on.json
```

(The numbers above are from the mock pipeline test and mean nothing about edge.)

| Column | Meaning |
|---|---|
| TP1 | TP1 reached, then the stop or the 72 h limit closed the rest; counted at TP1 R |
| TP2 | full target |
| SL | stopped before TP1 (−1 R) |
| INV | early exit: a candle closed back inside the zone before TP1 (only when that rule is ON) |
| EXP | 72 h passed without TP1 or SL; closed at market |
| open | still running at the end of the data |

**Runtime:** about 50 s per variant per 90 days, so 24 months ≈ 7 min per variant, about 15 min for `--compare`.
The engine p50/p99 per step is printed on every run, so you can confirm it stays well under 50 ms.

**How to read OFF vs ON:** compare `avg R` (expectancy per trade) and trade count per mode. Also look at the INV count: under ON, each one is an "Invalidated" alert a subscriber receives. If ON doesn't clearly win on expectancy, keep the default (OFF). To switch live, set `INVALIDATE_ON_CLOSE_INSIDE=true`; no code change is needed.

Single variant: `cd backend && .venv/bin/python -m backtest.runner --csv ../data/xau_m5.csv --invalidate on`.

### 5.3b Hack-candle (E10) check

```bash
make hack-stats                                  # uses data/xau_m5.csv if present, else mock
cd backend && .venv/bin/python -m backtest.hack_stats --csv ../data/xau_m5.csv --k 1.5 --horizon 12 --impulse-atr 1.2
cd backend && .venv/bin/python -m backtest.runner --csv ../data/xau_m5.csv --hack off   # A/B against the default (on)
```

For each of H1/H4/D1/W1 and each side, `hack_stats` reports `cont %`: how often price went k×ATR in the hack's direction before k×ATR against it. It compares that with `base %`, the same test from every candle.

- Keep the boost only where `cont %` clearly beats `base %` with enough hacks. At about 50 hacks, ±7 points is noise.
- D1/W1 samples will be small even over 24 months.
- Sanity check: on a pure random walk both columns read about 50%, so the helper has no look-ahead.

### 5.4 Calibrate the confidence %

```bash
make calibrate                          # fits on report.invalidate_off.json
```

This writes `backend/app/calibration/calibration.json`, which is **loaded automatically** (and shipped in the Docker image). After that, the dashboard's confidence label changes from *uncalibrated* to calibrated. Commit the file.

Guards:

- It refuses reports built from mock data.
- It refuses fewer than 150 closed trades.
- Calibrated values are clamped to 5–95%.
- The file records its data source and the early-exit setting.

If you chose early exit ON, calibrate on the ON report instead, so the confidence matches the live rules:

```bash
cd backend && .venv/bin/python -m backtest.calibrate backtest/report.invalidate_on.json --out app/calibration/calibration.json
```

To disable calibration, set `CALIBRATION_PATH=off`.

## 6. Windows

`make` is optional. In PowerShell from the repo root:

```powershell
cd backend; python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt; copy .env.example .env
.venv\Scripts\python -m pytest -q
$env:DEV_TOOLS="true"; $env:FEEDS='["mock"]'; .venv\Scripts\uvicorn app.main:app --reload --port 8000
# new terminal
cd frontend; npm ci; copy .env.example .env; npm run dev
# watcher / test signal / backtest
cd backend; .venv\Scripts\python -m scripts.ws_watch --mode intraday --seconds 60
Invoke-RestMethod -Method Post "http://localhost:8000/api/v1/dev/test-signal?side=BUY&mode=intraday"
.venv\Scripts\python -m backtest.download_twelvedata --months 24 --out ..\data\xau_m5.csv
.venv\Scripts\python -m backtest.runner --csv ..\data\xau_m5.csv --compare --out backtest\report.json
.venv\Scripts\python -m backtest.calibrate backtest\report.invalidate_off.json --out app\calibration\calibration.json
```

For the drill, also set `$env:MOCK_FAIL_EVERY_S="20"` before starting uvicorn (without `--reload`). WSL works with the `make` commands unchanged.

## 7. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Dashboard shows **OFFLINE** | Backend isn't running on :8000, or `VITE_API_URL` in `frontend/.env` points elsewhere |
| WebSocket closes with 1008 | Origin not in `CORS_ORIGINS` (default `["http://localhost:3000"]`) |
| `make test-signal` → 404 | Backend not started with `DEV_TOOLS=true` (use `make dev` / `make dev-backend`) |
| `make download` / `make check-feed` fails | Key not exported in this terminal, wrong key, or XAU/USD not in your plan |
| `make calibrate` → "need >= 150" | Not enough trades: download more months |
| Port in use | `lsof -i :8000` / `:3000` and stop the old process |

## 8. Run the app on your Twelve Data key (local)

```bash
# backend/.env
FEEDS=["twelvedata_poll"]
TWELVEDATA_API_KEY=xxxxxxxx
TWELVEDATA_PLAN=basic
ALLOW_MOCK_FALLBACK=false
```

On **basic** the app polls every 180 s (to fit 800 credits/day), and bars are only corrected hourly, so wicks are approximate. This is fine for checking the pipeline, not for judging signals.

On **grow** the app polls every 6 s, and each bar is replaced with Twelve Data's true OHLC the moment it closes. That matters because the engine's wick % depends on real highs and lows. Every Twelve Data call is paced under the plan's per-minute limit, so the app waits rather than getting rate-limited.
