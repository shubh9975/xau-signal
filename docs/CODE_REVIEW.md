# Step 1: Code Review & Logic Verification (18 Nov 2026)

Scope: every backend engine module, the data/feed layer, the worker and the WebSocket hub, plus the frontend
store and chart. Method: read the code line by line, then **measure** each suspicion with a test or a
walk-forward run before changing anything. Every fix has a regression test (`tests/test_review_fixes.py`).

## 1. Logic verification (what you asked to check)

### 3-touch validation: sound (after F1 below)
- A **touch** = price enters the box (± 0.35 ATR) and leaves again by ≥ 1 ATR **on the same side**; leaving on the
  other side is a **break**; a wick beyond the far edge that closes back is a **poke** (still a touch).
- States: 2 completed touches = `FORMING` (dashed), ≥ 3 = `VALID`; broken → `BROKEN`; retested from the other side → `RETESTED`.
- Signals need the reaction to be **touch ≥ 3**: `touch_number = #{touches whose zone-TF bar closed before the
  rejection began} + 1`. This is exact across timeframes (a 15m reaction inside the 2nd touch's 4H bar is still touch 2).

### Edge calculation (outer wick, inner body): sound for same-side zones; fixed for role-reversal zones (F4)
- Support-born zone: `bottom = first touch's wick low`; `top = median(inner edges of later touches)`, clamped to
  0.3–2.5 ATR. Resistance-born: mirror.
- Inner edge per later touch: same-side touch → its **body** edge; opposite-side touch → its **wick** (F4).
- Verified against your reference chart (8 variations): resistance 4,126.5–4,148.0 (yours 4,127.24–4,147.28, 6 touches,
  5th = poke) and support 4,031–4,039 (yours 4,030.06–4,037.20, 3 touches).

### Candle confirmation filters: sound, with one fix (F3)
Execution / cross-check timeframes: Scalp M5 / M15 · Intraday **M15 / M30** · Swing **H1** / H4.
| Check | Formula |
|---|---|
| Rejection wick | rejecting wick ÷ (high − low) ≥ 50% (≥ 70% = strong) |
| Body colour | green at support, red at resistance |
| Correct side (F3) | BUY: rejection candle opened ≥ zone bottom (tested from above). SELL: opened ≤ zone top |
| Clean close | BUY: `close ≥ top + $0.50` **and** `(body_top − max(body_bottom, top)) ÷ body ≥ 0.60` (SELL mirror) |
| Timing | confirming close within 3 bars of the rejection; nothing closed through the zone in between |
| Engulfing (Day 4) | only if the engulfing candle itself closes cleanly beyond the zone, coming from the correct side |
| Cross-TF (lenient) | next-higher-TF candles that closed after the execution candle must not close back inside the zone |

### Risk limits: sound
| Rule | Implementation | Verified by |
|---|---|---|
| SL just beyond the rejection wick | `SL = wick ∓ (spread + $0.50)` | `test_stop_just_beyond_rejection_wick_and_limits` |
| Minimum stop | risk < $10 → widened to $10 | same test (risk $7.80 → $10.00) |
| $15–$20 | allowed, flagged "wide stop" | same test (risk $17.80) |
| > $20 | **trade skipped**, never squeezed | same test (risk $22.80) |
| TP1 | next opposing zone's near edge ∓ spread; must give ≥ 2:1 or no trade | walk-forward invariant test |
Checked in that order: skip > $20 first, then the $10 floor, so a widened stop can never exceed $20.

### Feeds & fallback: sound live; history fallback fixed (F5)
- Live ticks: `oanda_stream` → `twelvedata_ws` → `twelvedata_poll`, with circuit breakers, exponential backoff and
  jitter, a 20 s stall watchdog, primary retried every 120 s, spike/NaN/crossed-quote rejection, and the market-closed
  state distinct from stale. Mock is refused in production.
- History (startup + hourly reconcile): now OANDA → Twelve Data → mock (dev only) (F5).

## 2. Findings & fixes

| # | Severity | Finding | Fix | Test |
|---|---|---|---|---|
| **F1** | **Critical** | The engine was stateless: an ACTIVE trade was only re-found while its trigger candle was within the last 6 execution bars. Measured over 60 days: setups shown for **max 90 min (median 30)**, then vanished or were replaced; **0** trades ever reported as reaching TP2 or the stop, so the TP/SL states and follow-up alerts never fired | **Open-trade book**: one trade per mode, advanced on every closed bar until TP2 / stop (stop after TP1 = "closed at TP1") / invalidation / 72 h expiry; resolved trades are never re-opened; book saved to Redis as JSON (restart-safe, no pickle) | `test_f1_*` (3 tests) |
| **F2** | High | Backtest scored trades with its own TP/SL walk, ignoring invalidation and expiry, so it disagreed with what users see | Backtest now reads outcomes **from the engine's own trade book**; R per trade reported (INVALID exits at the invalidating close) | walk-forward invariants |
| **F3** | Medium | A long-wick candle rallying **up into** a zone from below (i.e. resistance) was accepted as a BUY rejection (82% wick); same for engulfing; the SELL mirror too | Rejection/engulfing must come from the correct side (opened above the zone bottom for BUY, below the top for SELL) | `test_f3_*` |
| **F4** | Medium | Role-reversal zones: opposite-side touches fed their body edge (outside the box) into the inner edge; it was only right when the width clamp hid it | Opposite-side touches use their **wick** as the inner reference | `test_f4_*` |
| **F5** | Medium | Startup history used one provider and retried it forever: a revoked OANDA token meant the app never became ready, even with Twelve Data configured | Ordered history fallback across providers | `test_f5_*` |
| **F6** | Low–Med | A bar closing while the engine was mid-run waited for the next 5 s refresh (alerts up to ~5 s late) | Engine re-runs immediately (up to 3 passes) when a bar closed mid-run | `test_f6_*` |
| **F7** | Medium (found in Step 2) | The 72 h expiry overwrote `TP1_HIT` with `INVALIDATED`: a trade that had paid TP1 was shown as invalidated and scored at the expiry price | Expiry after TP1 keeps `TP1_HIT` ("TP1 kept"); expiry before TP1 is recorded with `exit_reason=expired` and reported as its own **EXP** column, separate from early-exit **INV** | `test_f7_*` |

### Decision D1: early invalidation → **OFF by default** (the user's stated rule)
Toggle: `INVALIDATE_ON_CLOSE_INSIDE=true|false` (env, live engine) or `--invalidate on|off` / `--compare`
(backtest). The table below is the original evidence; the real decision check is the OANDA backtest in
[LOCAL_TESTING.md](LOCAL_TESTING.md) §5.

Rule (approved in Phase 2b): before TP1, a candle **closing back inside the zone** ends the trade. Once F1 made
trades live to their end, its effect became visible. On 60 days of mock data:

| `invalidate_on_close_inside` | Trades | Outcomes | Avg R / trade |
|---|---|---|---|
| true | 57 | 53 invalidated (52 closed back inside, 1 expired), 4 TP2 | +0.18 |
| **false** (default: let the wick stop manage) | 25 | 19 stopped, 4 TP2, 2 invalidated (expiry) | +0.41 |

The mock market is a random walk, so **these numbers say nothing about the method's edge**: decide on a real
OANDA backtest (Step 2). What the table does show is behaviour: with the rule on, most trades end early as small
wins/losses ("scratches"), which subscribers will see as frequent "Invalidated" alerts. (Counts predate F7, which
re-labels some of the "invalidated (expiry)" rows as EXP or TP1.)

### Design notes (not defects)
- The confirming candle's **colour** isn't constrained (a red candle that still closes cleanly above support counts),
  matching your wording "closes cleanly above the zone".
- Entry = the confirming candle's **close**; a real fill happens at the next tick, so expect a little slippage on
  fast candles. The backtest does not model slippage or spread costs beyond the spread in the stop.
- REST/WebSocket rate limits are **per API instance**; move to Redis or Cloudflare when running several instances.
- Zone IDs include the rounded midpoint, so an ID can change when a new touch refines the inner edge. Alerts and
  the trade book key on the trigger candle, so nothing depends on zone-ID stability.

## 3. Health checklist

**Backend**
| Module | Status | Evidence |
|---|---|---|
| `engine/candle_score.py`: C3 body-colour formula | ✅ | 11 PDF golden examples |
| `engine/structure.py`: ATR, zigzag, HH/HL | ✅ | zone/trend scenario tests |
| `engine/zones.py`: wick-anchored zones, touches, pokes, breaks, live touch | ✅ (F4 fixed) | 14 zone tests incl. reference chart ×8 |
| `engine/mtf.py`: W1→M5 shells (confidence only) | ✅ | integration tests |
| `engine/confirmation.py`: E7 / engulfing / cross-TF | ✅ (F3 fixed) | 9 + 1 tests |
| `engine/risk.py`: $10 floor / $15 warn / $20 skip, TP ≥ 2:1 | ✅ | risk test + walk-forward invariants |
| `engine/strategy_engine.py`: modes, 3rd-touch rule, **trade book** | ✅ (F1 fixed) | 3 book tests, determinism test |
| `engine/persist.py`: trade book JSON | ✅ new | restart round-trip test |
| `data/feed_manager.py`: failover, backoff, watchdog | ✅ | 5 failover/stall tests |
| `data/adapters/*`: OANDA, Twelve Data, mock | ✅ (payload-level) | 10 adapter tests; **live keys not yet exercised** |
| `workers/engine_runner.py`: history fallback, rerun, alerts, book save | ✅ (F5, F6 fixed) | alert + fallback + rerun tests, live smoke run |
| `api/ws.py`: origin, caps, flood, auth, fan-out | ✅ | 6 security + hub tests |
| Split deploy (worker + 2 APIs via Redis) | ✅ | run locally against real Redis |
| Performance | ✅ | engine p99 17–18 ms (target < 50 ms) |

**Frontend**
| Module | Status | Evidence |
|---|---|---|
| `lib/ws.ts`: reconnect, watchdog, auth refresh | ✅ | backoff test, browser runs |
| `lib/store.ts`: snapshots, candles, alerts, replay | ✅ | browser runs, no console errors |
| `chart/ZonesPrimitive.ts`: boxes, dashed forming, labels, live touch | ✅ | reference replay screenshot |
| `chart/PriceChart.tsx`: markers, SL/TP lines, OHLC + C3 split | ✅ | screenshots |
| Cards, alerts, banners, error boundaries | ✅ | strict typecheck, 13 unit tests, build |

**Totals:** 83 backend tests, 13 frontend tests, strict TypeScript, production build. All passing.

**Not verifiable here:** live OANDA / Twelve Data / FMP connections (no keys in this environment) and real-market
win rates (need a real-data backtest).
