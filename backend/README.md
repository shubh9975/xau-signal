# XAUUSD Signal Terminal: Backend

FastAPI service that turns live XAUUSD prices into zone-based trade setups using a
deterministic rule engine translated from the Khan Trading notes (Days 1–4).
No LLM is involved anywhere at runtime.

## Quick start (offline, no API keys)

```bash
cd backend
pip install -r requirements-dev.txt
cp .env.example .env            # FEEDS=["mock"]: synthetic gold market, clearly labelled is_mock=true
uvicorn app.main:app --reload --port 8000
# http://localhost:8000/docs          interactive API docs
# http://localhost:8000/readyz        readiness (feed, store, engine timing)
python -m pytest -q             # 76 tests
```

## Going live with OANDA + Twelve Data + FMP

```env
FEEDS=["oanda_stream","twelvedata_ws","twelvedata_poll"]   # OANDA primary (same prices as the reference charts)
OANDA_API_TOKEN=...
OANDA_ACCOUNT_ID=...
OANDA_ENV=practice                           # or live
TWELVEDATA_API_KEY=...
POLL_INTERVAL_S=10                           # free plan = 8 credits/min; lower it on paid plans
ALLOW_MOCK_FALLBACK=false
NEWS_PROVIDER=fmp
FMP_API_KEY=...
```

When OANDA is configured, history is loaded from OANDA candles requested with UTC alignment
(OANDA's default daily alignment is 17:00 New York), so its D1/H4/W1 bars line up with the
candle builder. Twelve Data's WebSocket is plan-dependent. Without it, the feed manager marks the
WebSocket circuit open and runs on REST polling automatically (status `DEGRADED`).
`ENVIRONMENT=production` refuses to start if mock data could reach users.

## How the engine maps to the PDF

| Module | Rules | What it does |
|---|---|---|
| `engine/candle_score.py` | C1–C8 | Wick/body %, body counts for its colour's side (reproduces all 11 PDF examples) |
| `engine/structure.py` | S1–S5 | ATR-zigzag swings, HH/HL vs LH/LL |
| `engine/zones.py` | Z1–Z14 | **Zone marking**: pivot clustering (highs + lows), Golden Rule bounds (first-touch wick → later-touch bodies), touch/poke/break scan, role reversal, retest |
| `engine/mtf.py` | Z6 | Daily → 4H → 1H → 30m → 15m → 5m shell nesting and refinement |
| `engine/patterns.py` | P1–P5 | Double top/bottom, H&S, inverse H&S, neckline break + retest |
| `engine/confirmation.py` | E7, E1', E2', E8 | **Two-candle confirmation**: rejection candle (wick ≥ 50% of range, ≥ 70% = strong, green body at support / red at resistance) then a candle that **closes cleanly** beyond the zone (close ≥ 5 pips past the edge and ≥ 60% of its body outside). Engulfing counts only with a clean close. Lenient cross-TF check; a close back inside before TP1 invalidates |
| `engine/triggers.py` | E1 | Engulfing definition (used by confirmation.py) |
| `engine/risk.py` | R1'–R6 | SL **just beyond the rejection candle's wick** (+ spread + 5 pips), $10 floor, $15–17 flagged as a wide stop, > $17 skipped; TP at next opposing zones, min 2:1 |
| `engine/confluence.py` | §3.4 | Weighted confluence score; optional backtest calibration |
| `engine/explain.py` | | Plain-English "Why This Setup" from the rules that fired |
| `engine/params.py` | | **Every tunable in one file**, each tagged with its rule ID |

Modes (zones → refine → execution candle → lenient cross-check):
**Scalp** H1 → M30/M15 → M5 → M15 · **Intraday** H4 → H1/M30 → M15 → M30 · **Swing** D1 → H4/H1 → H1 → H4.
Shells run **W1 → D1 → H4 → H1 → M30 → M15 → M5**; nesting raises zone strength and confidence (it never blocks
a trade). All three modes are computed continuously, so switching is instant.

Setup states: `NO_SETUP → APPROACHING_ZONE → AT_ZONE_AWAITING_CONFIRMATION → REJECTION_SEEN → ACTIVE →
TP1_HIT / TP2_HIT / STOPPED`, or `INVALIDATED` when a candle closes back inside the zone before TP1 or the
cross-TF candle closes back inside.

Zone states: `FORMING` (2 touches, sent with `style:"dashed"`) · `VALID` (≥3) ·
`BROKEN` (broken with conviction, awaiting retest) · `RETESTED` (flipped and retested, tradable per Z10).
A 2-touch zone is only traded when the confirmed reaction *is* its third touch.
Zone clustering is **wick-anchored**: the band spans the first touch's wick and the later touches' bodies, up to
2.5 ATR wide. Zones broken twice without a retest are hidden (Z16). Each zone carries a numbered `touch_list`
(`n`, `price`, `from_side`, `poke`) for the 1st / 2nd / 3rd… chart labels.

**Reference-chart golden test** (`tests/test_zones.py::test_reference_chart_golden`, 8 variations): the
user's 1H OANDA chart must yield exactly two zones: resistance ≈ 4,127–4,147 with 6 touches and the 5th
flagged as a poke, and support ≈ 4,030–4,037 with 3 touches, broken.

## API

| Endpoint | Notes |
|---|---|
| `GET /api/v1/snapshots` | All three modes + feed status (used on page load) |
| `GET /api/v1/snapshot?mode=` | One mode |
| `GET /api/v1/candles?tf=M15&limit=300` | Closed bars + the forming bar (`closed:false`) |
| `GET /api/v1/zones?mode=` · `/context` · `/status` | |
| `WS /ws/v1/stream?mode=intraday` | `tick` (≤10/s), `candle`, `snapshot`, `feed_status`, `heartbeat`; send `{"action":"subscribe","mode":"swing"}` |

Every read is a cache lookup. The engine runs in the worker on each bar close and every 5 s.
`data_status` is always the **current** feed state (`LIVE / DEGRADED / STALE / MARKET_CLOSED`),
spliced into the cached snapshot at read time, so stale data is never presented as live.

## Live detection, alerts, security

See `docs/LIVE_DETECTION.md` (how zones update candle by candle, the 3rd-touch rule, the `signal` broadcast)
and `docs/DEPLOYMENT.md` (Render/Vercel, secrets, WebSocket protection, Supabase/Clerk + Stripe).
Split deployment: `python -m app.worker_main` (ROLE=worker, exactly one) + `uvicorn app.main:app` (ROLE=api, ×N).

## Reliability

- Feed failover in priority order, exponential backoff with full jitter, per-source circuit breakers,
  stall watchdog (no tick for 20 s in market hours → reconnect), primary restore every 120 s.
- Tick validation: NaN, crossed quotes, out-of-order and future timestamps, spikes (a real gap
  is accepted once 3 ticks agree).
- Candles close on the clock even without ticks; periodic reconciliation with provider bars,
  and a resync after every feed switch.
- Redis optional. If it fails, reads and writes fall back to memory automatically.
- WebSocket: bounded per-client queues, slow clients dropped (1013), per-IP connection cap,
  latest snapshot sent immediately on (re)connect, no stale-mode snapshots after a mode switch.
- Typed JSON errors with request IDs; background tasks are guarded so the process never dies silently.

## Measured (2-core sandbox, mock feed)

| Metric | Result |
|---|---|
| Engine cold run, 6 TFs × 500 bars, 3 modes | ~20 ms |
| Engine warm run (cached TFs) | < 1 ms |
| Walk-forward engine p50 / p99 (7 timeframes incl. W1) | 9 ms / 18 ms |
| `/snapshot` server time | ~0.4 ms; ~1.5 ms round trip |
| Throughput at 10 concurrent | ~900 req/s, p50 7 ms (load generator on the same 2 cores) |

At 50 concurrent requests the single-process sandbox saturates (p99 ≈ 600 ms) because the
load generator shares the CPU. Production capacity should be measured on the deploy target
(Phase 4); scale with `ROLE=worker` ×1 plus `ROLE=api` ×N sharing `REDIS_URL`.

## Backtest & calibration

```bash
python -m backtest.runner --csv data/xau_m5.csv      # columns t,o,h,l,c (unix seconds, UTC)
python -m backtest.calibrate backtest/report.json --out calibration.json
# then set CALIBRATION_PATH=calibration.json  → snapshots report calibrated=true
```

The runner replays history with no look-ahead, one open trade per mode, and SL checked
before TP inside each bar. Mock runs use a fixed end time, so they are exactly reproducible. **Win rates from the mock feed are meaningless** (it is a random
walk); calibrate only on real XAUUSD M5 history, ideally 12+ months.

## Not from the PDF (marked as such in the UI)

Session labels, the news filter (warn 60 min before, block new entries ±30 min around
high-impact USD events), TP2, and the confidence weights. All are configurable.
