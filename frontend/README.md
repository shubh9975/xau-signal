# XAUUSD Signal Terminal: Frontend (Phase 3)

Vite + React 19 + TypeScript (strict) + Tailwind 4 + TradingView Lightweight Charts 5.
A static site: build once, host anywhere (Vercel, Netlify, S3). All data comes from the Phase 2 backend.

## Run

```bash
cd frontend
npm install
cp .env.example .env              # VITE_API_URL=http://localhost:8000
npm run dev                       # http://localhost:3000 (backend must be running)
npm test                          # unit tests (alignment, candle score, live candles, backoff)
npm run build                     # typecheck + production build → dist/
```

Review without a backend: **`http://localhost:3000/?replay=reference`** loads a static replay of your
1H OANDA reference chart, produced by the real engine (`backend/scripts/make_reference_fixture.py`).
It's badged REFERENCE REPLAY and never connects to the live stream.

## What's on screen

| Area | Details |
|---|---|
| Header | Live price with up/down flash, daily change, spread; LIVE / DEGRADED / STALE / MARKET CLOSED / RECONNECTING / OFFLINE status; DEMO DATA badge for mock feeds; Asia / London / New York sessions |
| Banners | Stream reconnecting (with countdown), browser offline, stale price, degraded feed, market closed, high/medium-impact USD news (and "new entries paused") |
| Toolbar | Signal mode (Scalping M5 / Intraday M15 / Swing H1) and chart timeframe (5m 15m 30m 1h 4h D W). Keys `1`–`7` switch timeframe, `s` `i` `w` switch mode. All timeframes are prefetched, so switching is instant. Choosing a mode jumps to its execution timeframe |
| Chart | Candles with live forming bar; **zone boxes** with exact top/bottom prices (axis tags); **solid** = valid, **dashed** = forming (2 touches), **dotted grey** = broken; yellow **1st / 2nd / 3rd…** touch labels (↑/↓ = poke) with a zone-colour strip; **confirmation markers**: yellow dot = rejection candle (wick %), arrow = clean close (BUY ✓ / SELL ✓); Entry / SL / TP1 / TP2 lines; OHLC + buyers/sellers % (PDF rule C3) for the hovered candle |
| Signal card | Bias + confidence gauge (flagged "uncalibrated" until a real-data backtest), setup state, Entry (and zone-mid limit), SL with $ risk and note, TP1/TP2 with R:R, candle-confirmation checklist (rejection wick, clean close, cross-TF check), "Why this setup", rule IDs |
| Alerts | Toast the moment a 3rd-touch signal confirms (entry/SL/TP1, touch number, wick %); Signal alerts list (history via `/api/v1/signals`); opt-in browser notifications and sound; tab-title flash when in background |
| Live touch | Dashed "3rd · live" label while price is testing a zone (becomes a counted touch when price leaves) |
| Side panels | Last execution-TF candle split, zone list (range, TF, touches, pokes, state, shell depth, distance, strength), upcoming USD news |
| Footer | Educational-use disclaimer, TradingView attribution |

On phones the order is **signal card → chart → panels**, so the answer is visible in 3 seconds.

## Zone drawing rules

- A chart shows zones from its own timeframe and up (one timeframe below allowed), plus the active
  setup's shell chain on every timeframe. Lower-TF shells on a 4H chart would only stack into noise.
- Touch timestamps from any timeframe are mapped to the containing bar, so a 15m touch lands on the
  right 4H candle, and several touches on one bar merge ("2nd–4th").
- Labels and tags use collision avoidance: a label that can't find free space is skipped rather than
  drawn over another one.

## Reliability

- **WebSocket:** exponential backoff with jitter (0.5 s → 15 s), heartbeat watchdog (12 s of silence →
  reconnect), pauses while the browser is offline, reconnects when a backgrounded phone tab returns,
  re-subscribes to the current mode, and **refetches all REST state after every reconnect** to fill gaps.
- **REST:** 6 s timeout, retries 5xx/network errors with backoff (honours `Retry-After`), never retries 4xx.
- Snapshots never move backwards (seq/time check). Other modes refresh every 15 s, so toggling is instant.
- **Stale data is never shown as live:** STALE greys the chart and covers the signal card with "Signals paused".
- **Error boundaries** around every card, the chart and the whole app: one failure never blanks the terminal.
- Chart updates are incremental (`series.update`) on ticks; a full `setData` happens only on timeframe or history changes.

## Login readiness

`src/lib/auth.ts`: call `setTokenProvider(...)` once (Supabase or Clerk). REST then sends a Bearer token and the
WebSocket authenticates with its first message and refreshes every 45 s. See `docs/DEPLOYMENT.md` §6.

## Bundle

~143 KB gzipped (app 14 KB, React 68 KB, charts 55 KB), with long-cached vendor chunks.
