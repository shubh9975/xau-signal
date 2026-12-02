# XAUUSD Signal Terminal — Phase 1: Strategy Extraction & Architecture Blueprint

Source material: *Forex Trading Notes — Khan Trading*, Days 1–3 (31 pp.) and "Days 4–5" (9 pp.).
Every page, chart and annotation was reviewed, with high-resolution inspection of the zone charts (D1–3 pp. 15, 16, 21, 23, 24, 31; D4 pp. 3–9).

> **Status:** awaiting your confirmation of the rules and the open questions in §6 before Phase 2 starts.

---

## 0. What the material does and does not contain

| Area | In the PDFs? | Notes |
|---|---|---|
| Candle wick/body percentage scoring | ✅ Core of Day 1–2 | Many worked numeric examples |
| Market structure (HH/HL, LH/LL) | ✅ Day 2 §6 | |
| Support/resistance zone marking | ✅ Day 2 §7–12, Day 3 §1–7, Day 4 §1–5 | **The central concept** |
| Multi-timeframe zone refinement | ✅ Day 3 §1, Day 4 §3 | "Shell" method |
| Reversal patterns (DT, DB, H&S, iH&S) | ✅ Day 3 §8–14 | |
| Entry triggers (rejection, engulfing, retest) | ✅ | Engulfing named but never defined |
| Stop-loss / target | ✅ partial | SL rules clear; TP only "next zone"; no TP2 rule |
| Technical indicators (EMA, RSI, etc.) | ❌ **None taught** | A hidden "4EMA 21 50" study is visible (eye-slashed) on several charts but is never used or explained |
| Session filter (Asian/London/NY) | ❌ Not in PDFs | Will be built as a *context/risk* layer you requested, clearly marked as not from the method |
| News filter (CPI/NFP/FOMC) | ❌ Not in PDFs | Same as above |
| Day 5 | ❌ **Missing** | The "Days 4–5" file contains only Day 4. If you have Day 5, please upload it before Phase 2 |

---

## 1. Master Rule Table

IDs are used throughout the engine code and tests so each rule traces back to the page it came from.

### 1A. Candle scoring (Day 1, Day 2 §1–3, Day 4 §2)

| ID | Rule | Source | Engine implementation |
|---|---|---|---|
| C1 | Candle = upper wick + body + lower wick, each measured as % of total range (high−low) | D1 §1–2 | `upper = H − max(O,C)`, `lower = min(O,C) − L`, `body = abs(C−O)`, all ÷ `(H−L)` |
| C2 | Upper wick = seller pressure; lower wick = buyer pressure, **regardless of candle colour** | D1 §2, D4 §2 | |
| C3 | **Body counts for the side of its colour**: green body → buyers, red body → sellers | Reconciled from D1 pp. 5–9, D2 p. 10 examples (see note ↓) | `buy% = lower + (body if C>O)`, `sell% = upper + (body if C<O)`; always sums to 100 |
| C4 | Side > 50% is in control; exactly ~50/50 = neutral, next candle could go either way | D1 candle C, D2 §2 | `control = BUY if buy%>50, SELL if sell%>50, else NEUTRAL` |
| C5 | ~100% candle (no opposing wick) = that side fully in control → expect continuation until a genuine rejection appears | D2 §3 (candle E) | `strength ≥ 90` → `FULL_CONTROL` |
| C6 | A rejection candle must score **> 50%** for its side before a reversal is trusted; a 45% rejection after a strong candle → continuation | D2 §2 | Rejection valid only if own-side score > 50 (default threshold 60, tunable) |
| C7 | Never judge a rejection candle in isolation — read the previous candle / trend first | D2 §2 takeaway | Trigger evaluator always receives `prev_candle` + `trend` |
| C8 | **Never act on an unfinished candle** ("candle closing ka wait karna") | D1 pp. 6, D2 §10 | Engine only evaluates **closed** candles; live ticks update price/proximity only |

**Note on C3 (an ambiguity the examples resolve).** Day 2 §1's shortcut reads "Selling = upper wick + body, Buying = lower wick + body" without mentioning colour. Taken literally, one candle could score 80% for both sides. Every worked example settles the rule the same way: the body counts only for the side of its colour.

| Example (page) | Candle | PDF verdict | C3 result |
|---|---|---|---|
| D1 p.5 "Shubham" | 50 lower / 30 green body / 20 upper | 80% buyers, bullish | buy 80 ✓ |
| D1 p.6 "Vivek" | 50 upper / 30 red body / 20 lower | 80% sellers, bearish | sell 80 ✓ |
| D1 p.8 candle C | 50 lower / 50 red body | 50/50 neutral | 50/50 ✓ |
| D1 p.8 candle B | 80 lower / 20 red body | 80% bullish | buy 80 ✓ |
| D1 p.9 | 70 lower wick + 30 red body | "70% buying candle" | buy 70 ✓ |
| D1 p.9 | 70 lower wick + 30 green body | "100% buying candle" | buy 100 ✓ |
| D1 p.10 live | 75 upper + 20 red body + 5 lower | "95% selling, bearish" | sell 95 ✓ |
| D4 p.4 | 20 / 60 green / 20 | — | buy 80 |

These become golden unit tests: the engine must reproduce every PDF verdict exactly.

### 1B. Market structure (Day 2 §6)

| ID | Rule | Source | Implementation |
|---|---|---|---|
| S1 | Uptrend = Higher Highs followed by Higher Lows | D2 §6 | Swing pivots via ATR-zigzag; last 2 highs & 2 lows compared |
| S2 | Downtrend = Lower Highs followed by Lower Lows | D2 §6 | |
| S3 | Pullbacks in an uptrend are buying opportunities; the moment an LH + LL prints, bias flips | D2 §6 | Structure state machine: `UP / DOWN / RANGE`, flip on confirmed LH+LL (or HH+HL) |
| S4 | Identify structure **before** applying any candle formula | D2 §6, §12 | Engine order: structure → zones → trigger |
| S5 | Range (alternating touches of two zones) is tradable at both edges | D2 §7 chart, D3 §5 stacked zones | `RANGE` state → buy support / sell resistance |

### 1C. Zone marking (the core). See §2 for the full algorithm.

| ID | Rule | Source |
|---|---|---|
| Z1 | A level becomes a genuine S/R zone only after **≥ 3 touches** | D2 §7 |
| Z2 | **Golden Rule:** mark the zone from the **WICK of the first touch**, then use the **BODY of the later touches** to set its width | D2 §12 (p. 21) |
| Z3 | Zones are horizontal **rectangles (areas), not lines** | All charts |
| Z4 | More touches = more confidence (7-touch zone is "textbook") | D3 §5 |
| Z5 | A strong trend leaves several zones, one at each successive higher low (uptrend) / lower high (downtrend); older zones stay valid after price moves away | D2 §11 |
| Z6 | **Multi-TF shells:** mark on Daily (widest) → 4H → 1H → 30m (tightest); each nested inside the previous | D3 §1, D4 §3 |
| Z7 | **Role reversal:** the same zone is touched from above *and* below (p. 16 middle zone, p. 24 7-touch zone, D3 §6 retests), so touches from both sides count | Observed on charts (inferred, not stated in text) |
| Z8 | A **brief poke** through a zone is *not* a break; a break needs **conviction** | D3 §3 |
| Z9 | A convincing break confirms a trend shift, and the broken zone flips role | D3 §3, §6 |
| Z10 | **Never chase a breakout:** wait for the pullback/retest of the broken zone, which is the highest-probability entry | D3 §6 |
| Z11 | Zones hold until they don't. A zone is a probability, never a guarantee, so a stop-loss is mandatory | D2 §8, D4 §9 |
| Z12 | Build/confirm zones on the lowest TF candle-by-candle; commit only after price actually reacts | D4 §4 |
| Z13 | Pre-plan: draw the zone box, mark its **50% midpoint** (dashed) as the limit-order level, sketch the expected reaction candle | D4 §5 |
| Z14 | 2-touch zones appear in the material (D2 §9 "fresh resistance from two touches", D4 §1 "zone respected twice") | ⚠ conflicts with Z1, see Q3 |

### 1D. Reversal patterns (Day 3 §8–14)

| ID | Pattern | Rule | Entry |
|---|---|---|---|
| P1 | Double Top ("M") | Two roughly equal highs at/near resistance; **one clear bearish candle at the 2nd top** = confirmation | Sell the **neckline retest** after breakdown (D3 §10) |
| P2 | Double Bottom ("W") | Two roughly equal lows at/near support; **one clear bullish candle at the 2nd bottom** | Buy; breakout through the zone above = extra confirmation (D3 §12) |
| P3 | Head & Shoulders | Head highest, shoulders lower and roughly equal, neckline joins the lows; bearish | Short at neckline after right shoulder + break (D3 §11, §14) |
| P4 | Inverse H&S | Mirror of P3; bullish | Long at neckline |
| P5 | Pattern **at a marked zone** is far more reliable (two independent signals agreeing) | D3 §8 | Pattern only scores fully when its key pivots sit inside a valid zone |

### 1E. Entry triggers

| ID | Trigger | Source |
|---|---|---|
| E1 | **Golden Rule (master strategy):** mark the zone as bullish/bearish on **4H or 1H**; inside that zone drop to **15m or 5m** and wait for a **bullish/bearish engulfing** candle = entry | D4 §10 (typed on chart) |
| E2 | Rejection at zone: long lower wick + green body at support (buyers defending); long upper wick at resistance, repeated each visit | D3 §2, §7 |
| E3 | Bullish engulfing at zone = stronger than a plain rejection | D3 §2 |
| E4 | Buy **only** at support in an uptrend; don't chase mid-rally (mirror: sell only at resistance in a downtrend) | D2 §8 |
| E5 | Rejection at a zone tells you direction | D2 §9 |
| E6 | Breakout-retest entry (Z10) and neckline-retest entry (P1) | D3 §6, §10 |

### 1F. Risk management

| ID | Rule | Source |
|---|---|---|
| R1 | SL just beyond the **wick** of the rejection candle, never inside the body | D2 §4 |
| R2 | On a buy at support, SL goes **below the zone** | D2 §8, §10 |
| R3 | Target = **next support/resistance zone** in the trade direction | D2 §5 |
| R4 | Favourable R:R; the worked example is "better than 2:1" | D2 §5 |
| R5 | **"Stop loss 10–15 dollar"** on Gold | D4 §10 (chart text) ⚠ see Q2 |
| R6 | Judge trades by setup + R:R, not by outcome (H&S example: 11:1 R:R, stopped for −$2.50) | D3 §14 |

**Note on p. 31 (H&S trade).** At high resolution: a 15m zone about $5 wide (≈4,395–4,400), short entered at the zone's bottom edge (≈4,394.7), stop only $2.50 away, placed *inside* the zone. A wick tagged the stop, then price dropped about $25 as planned. In other words, the stop sat inside the zone, which goes against R1/R2. The engine will place stops **beyond the zone's far edge**, which would have survived this trade.

---

## 2. Zone-Marking Algorithm (deterministic spec)

This is the part you asked me to get exactly right. Every step traces to a rule above. Parameters are ATR-relative so they work on every timeframe and at any gold price. Defaults come from measuring the PDF's own charts (p. 21: 4H zone ≈ $20 wide; p. 24: 15m zone ≈ $15; p. 31: 15m zone ≈ $5) and will be calibrated by backtest in Phase 2.

```
INPUT: closed OHLC candles for timeframe TF, ATR14(TF)

1. SWING PIVOTS (S1, Z1)
   ATR-zigzag: a new swing is confirmed when price reverses ≥ k_swing × ATR
   from the last extreme (default k_swing = 1.0). Each pivot keeps its candle
   (wick extreme + body edge).

2. CANDIDATE LEVELS (Z7: highs AND lows both count)
   Cluster all pivot extremes whose prices lie within tol = 0.25 × ATR.
   Pivots must be ≥ 3 bars apart and price must leave the cluster by
   ≥ 1.0 × ATR between touches (otherwise it is one touch, not two).

3. TOUCH VALIDATION (Z1, Z8)
   A touch = wick enters the band AND the candle does not close beyond it
   with conviction. Touches are counted in time order.
   - touches ≥ 3  → VALID zone
   - touches = 2  → FORMING zone (displayed, not tradable alone; see Q3)

4. ZONE BOUNDARIES (Z2, the Golden Rule)
   Support:    bottom = wick low of FIRST touch
               top    = median of body-bottoms min(O,C) of later touches
   Resistance: top    = wick high of FIRST touch
               bottom = median of body-tops max(O,C) of later touches
   If top ≤ bottom (later bodies sit beyond the first wick) → swap and use
   the body edge as the inner bound.
   Width clamp: 0.2 × ATR ≤ width ≤ 0.8 × ATR (matches PDF charts); if the
   raw width exceeds the clamp, keep the edge nearest the first-touch wick
   and trim the inner edge.
   Midline = (top + bottom) / 2 → limit-order level (Z13).

5. ROLE (Z7, Z9)
   role = SUPPORT if current price > zone.top, RESISTANCE if < zone.bottom,
   IN_ZONE otherwise. Polarity flips automatically after a confirmed break.

6. BREAK vs POKE (Z8, Z9, Z10)
   BREAK  = candle CLOSES beyond far edge by ≥ 0.25 × ATR
            AND that candle's own-side score (C3) ≥ 70%
   POKE   = wick beyond, close back inside/at edge → counts as a touch
   After BREAK: zone.state = BROKEN_AWAITING_RETEST; flips role;
   a later touch from the other side + confirmation = retest entry.
   Zone retires after 2 confirmed breaks or N_max bars without a touch.

7. MULTI-TIMEFRAME SHELLS (Z6)
   Run steps 1–6 on D1, H4, H1, M30 independently.
   Nest: a child zone belongs to a parent if it overlaps ≥ 50% inside it.
   refined_zone = innermost nested zone; nest_depth = number of shells (1–4).
   A lower-TF zone with no higher-TF parent is still drawn but scores less.

8. ZONE STRENGTH SCORE (Z4, Z5, Z6), 0–100
   touches (3 → 40 pts, +8 per extra touch, cap 7 touches)
   + nest_depth (×10)  + clean reactions (avg move-away in ATR)
   − age decay (bars since last touch)  − pokes (each −5)
```

Golden test fixtures for Phase 2 are synthetic candle series that reproduce the PDF drawings: p. 16 (3-zone range with role reversal), p. 20 (three stacked higher-low zones), p. 24 (7-touch zone then break), p. 25 (break → retest → continuation) and p. 17 (support failure → downtrend). The engine must draw the same zones the instructor drew.

---

## 3. Signal Pipeline & Confidence Score

### 3.1 Timeframe mapping for the three app modes

| App mode | Trend + zones from | Refined zone | Entry trigger TF | Source basis |
|---|---|---|---|---|
| **Scalping** | H1 | M30 → M15 | **M5** | E1 (5m engulfing) |
| **Intraday** | H4 | H1 → M30 | **M15** | E1 (4H/1H zone, 15m entry) |
| **Swing** | D1 | H4 → H1 | **H1** | Z6 (daily outer shell) |

All three modes are computed continuously server-side, so switching between them is instant with no reload.

### 3.2 Setup state machine (encodes the course's "wait" discipline)

```
NO_SETUP → APPROACHING_ZONE → AT_ZONE_AWAITING_CONFIRMATION → ACTIVE → TP1_HIT → TP2_HIT / STOPPED / INVALIDATED
                                    ↑ (C8: closed candles only)
```

### 3.3 Trade construction

- **Direction:** structure (S1–S5) + zone role (E4). Counter-trend only when a reversal pattern P1–P4 completes at a valid zone.
- **Entry:** trigger candle close (E1–E3), or the zone midline as a limit (Z13), or the neckline/breakout retest (E6).
- **SL:** beyond max(rejection-candle wick, zone far edge) + spread + 0.1×ATR buffer (R1, R2). If SL distance > cap (R5) → setup is **rejected, not resized**.
- **TP1** = near edge of the next opposing zone (R3); **TP2** = the zone after that (my addition; the PDF has no TP2 rule). Require TP1 R:R ≥ 2.0 (R4).

### 3.4 Confidence % (weights are my design; the PDF has no aggregate score)

| Component | Weight | Basis |
|---|---|---|
| Structure alignment (trend agrees with trade) | 25 | S1–S4, E4 |
| Zone strength (§2 step 8) | 25 | Z1–Z6 |
| Trigger quality (engulfing > rejection; own-side score) | 20 | C3–C6, E1–E3 |
| Pattern confluence at zone | 15 | P1–P5 |
| R:R quality | 15 | R3–R4 |
| Context penalties (high-impact news window, market-close proximity) | − up to 30 | Your spec, not the PDF |

The PDF speaks of candles being "100% likely" to continue. I won't show raw rule scores as probabilities. Phase 2 includes a backtest harness on historical XAUUSD, and the displayed **Confidence %** is calibrated (isotonic mapping) to the hit rate actually observed. That keeps the number honest for paying subscribers and defensible from a compliance standpoint.

### 3.5 "Why This Setup": deterministic templates, no LLM

Generated from rule IDs that fired, e.g.:
> *"H4 uptrend (HH/HL intact). Price is at a 4-touch support zone (4,012–4,019) nested inside the Daily shell. 15m bullish engulfing closed with 82% buyer control. Double bottom at the zone. SL below the zone wick; TP1 at next resistance (4,061), R:R 2.6."*

---

## 4. Architecture

### 4.1 Performance model (how < 50 ms engine / < 100 ms responses are met)

- The rule engine is pure NumPy/Python with no I/O. It runs **once per candle close per TF** in a background worker, not per request. Expected runtime: 2–10 ms per TF on 500 candles.
- Results are written to Redis as a versioned `SignalSnapshot` per mode. REST reads are a single Redis GET (≈1 ms), so the page-load path never computes anything.
- Ticks fan out over WebSocket via Redis pub/sub; candles are built server-side from ticks (one consistent source of truth for all users).

### 4.2 Folder structure

```
xau-signal/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, lifespan, middleware
│   │   ├── config.py               # pydantic-settings, env vars
│   │   ├── api/
│   │   │   ├── v1_snapshot.py      # GET /api/v1/snapshot
│   │   │   ├── v1_market.py        # candles, zones, sessions, news
│   │   │   ├── health.py           # /healthz, /readyz
│   │   │   └── ws.py               # /ws/v1/stream
│   │   ├── core/                   # errors, logging (JSON), cache, rate limit
│   │   ├── data/
│   │   │   ├── adapters/           # base.py, oanda.py, twelvedata.py, mock.py
│   │   │   ├── feed_manager.py     # failover, backoff, heartbeat, circuit breaker
│   │   │   ├── tick_validator.py   # spike/out-of-order/bid>ask rejection
│   │   │   └── candle_builder.py   # tick → M1 → M5…D1
│   │   ├── engine/
│   │   │   ├── params.py           # every tunable from §2–3, one place
│   │   │   ├── candle_score.py     # C1–C8
│   │   │   ├── structure.py        # S1–S5, zigzag
│   │   │   ├── zones.py            # Z1–Z14 (§2 algorithm)
│   │   │   ├── mtf.py              # shell nesting
│   │   │   ├── patterns.py         # P1–P5
│   │   │   ├── triggers.py         # E1–E6, engulfing
│   │   │   ├── risk.py             # R1–R6, SL/TP/RR
│   │   │   ├── confluence.py       # confidence score + calibration map
│   │   │   ├── explain.py          # "Why This Setup" templates
│   │   │   └── strategy_engine.py  # orchestrator → SignalSnapshot
│   │   ├── context/                # sessions.py, news.py
│   │   ├── models/schemas.py       # all Pydantic models (single source → TS types)
│   │   └── workers/engine_runner.py
│   ├── backtest/                   # runner.py, calibrate.py, reports/
│   └── tests/                      # golden PDF examples, zone fixtures, property tests
├── frontend/                       # Next.js 15 (App Router) + TS + Tailwind
│   ├── app/(dashboard)/page.tsx
│   ├── components/                 # PriceTicker, BiasCard, SetupCard, ConfidenceGauge,
│   │                               # ZoneChart, TimeframeToggle, SessionBadge, NewsBanner,
│   │                               # FeedStatusBanner, Disclaimer, ErrorBoundary
│   └── lib/                        # ws-client.ts, api.ts, types.gen.ts, store.ts (zustand)
├── infra/                          # docker-compose.yml, render.yaml, vercel.json
└── docs/
```

### 4.3 API & WebSocket schema

**REST**

| Endpoint | Returns | Cache |
|---|---|---|
| `GET /api/v1/snapshot?mode=scalp\|intraday\|swing` | `SignalSnapshot` | Redis, updated on candle close |
| `GET /api/v1/candles?tf=M15&limit=500` | `Candle[]` | Redis ring buffer |
| `GET /api/v1/zones?tf=H4` | `Zone[]` | Redis |
| `GET /api/v1/context` | sessions + upcoming news | 60 s |
| `GET /healthz`, `/readyz` | liveness / readiness incl. feed + Redis | none |

**Core models (Pydantic → generated TypeScript)**

```jsonc
// SignalSnapshot
{
  "v": 1, "seq": 18342, "mode": "intraday",
  "generated_at": "2026-11-18T15:00:00.012Z",
  "price": { "bid": 4012.35, "ask": 4012.65, "ts": "…", "source": "oanda" },
  "data_status": "LIVE",                 // LIVE | DEGRADED | STALE | MARKET_CLOSED
  "bias": { "direction": "BULLISH", "confidence": 72, "structure": "UP" },
  "setup": {
    "state": "AT_ZONE_AWAITING_CONFIRMATION",
    "side": "BUY",
    "entry": { "type": "TRIGGER_CLOSE", "price": 4013.0, "limit_alt": 4015.5 },
    "sl": 4004.8, "tp1": 4061.0, "tp2": 4088.0, "rr_tp1": 2.6,
    "trigger_tf": "M15", "rules_fired": ["S1","Z1","Z2","Z6","E1","P2","R3"],
    "why": "H4 uptrend (HH/HL intact). Price is at a 4-touch support…"
  },
  "zones": [ {
    "id": "H4-S-4012", "tf": "H4", "role": "SUPPORT", "state": "VALID",
    "top": 4019.0, "bottom": 4012.0, "mid": 4015.5,
    "touches": 4, "nest_depth": 3, "strength": 78, "first_touch_ts": "…"
  } ],
  "patterns": [ { "type": "DOUBLE_BOTTOM", "tf": "H1", "neckline": 4041.2, "at_zone": "H4-S-4012" } ],
  "candle_read": { "tf": "M15", "buy_pct": 82, "sell_pct": 18, "control": "BUY" },
  "context": { "session": ["LONDON","NEW_YORK"], "news_risk": { "level": "HIGH", "event": "US CPI", "in_minutes": 25 } }
}
```

**WebSocket `/ws/v1/stream`** (JSON envelope `{type, seq, ts, data}`)

| `type` | Frequency | Purpose |
|---|---|---|
| `tick` | throttled to ≤ 10/s per client | live price |
| `candle` | on bar update/close | chart |
| `snapshot` | on engine run | full `SignalSnapshot` (diff later if needed) |
| `feed_status` | on change | LIVE / DEGRADED / STALE / MARKET_CLOSED + active provider |
| `heartbeat` | every 5 s | client watchdog |

On connect/reconnect the server sends the latest snapshot immediately, and clients use `seq` to detect gaps and refetch via REST.

### 4.4 Error-handling & reliability strategy

| Failure | Handling |
|---|---|
| Primary feed drops | Heartbeat watchdog (no tick > 5 s in market hours) → `DEGRADED`; exponential backoff with jitter (0.5 s → 30 s); after 10 s switch to fallback adapter; circuit breaker stops hammering a dead provider |
| All feeds down | Serve last-good snapshot with `data_status: STALE` + age; UI greys setups and shows a banner. **Never present stale data as live** |
| Weekend / daily break | `MARKET_CLOSED` (distinct from STALE); no false alarms |
| Bad ticks | Reject spikes > 5×ATR(M1), out-of-order timestamps, bid ≥ ask, NaN |
| Provider price mismatch on failover | Candle builder marks the switch; engine waits for the next closed bar before re-signalling |
| Engine exception on one TF | Caught per TF, logged with rule context; other TFs/modes keep serving; last-good kept |
| Redis down | In-process LRU fallback cache; readiness probe reports degraded |
| Invalid input | Pydantic validation at every boundary; 422s are typed |
| Frontend | Error boundary per card (one failing widget never blanks the page); WS client auto-reconnect with backoff; offline/stale banners; chart keeps last data |
| Load | Stateless API pods; WS fan-out via Redis pub/sub; per-IP and per-user rate limits; tick throttling per client |

---

## 5. Context layer (requested by you, not from the PDF)

- **Sessions** (shown in your local time, DST-aware): Asian 00:00–09:00 UTC, London 07:00–16:00 UTC, New York 12:00–21:00 UTC (12:00–20:00 in US winter); overlaps highlighted.
- **News banner:** high-impact USD events (CPI, NFP, FOMC, PCE, GDP, retail sales, Fed speakers). Warn 60 min before; suppress new setups ±30 min around release (configurable). Needs a calendar data source (Q5).

---

## 6. Decisions needed from you before Phase 2

1. **Candle formula (C3).** OK to count the body only for the side of its colour? The PDF's own examples all work this way.
2. **"Stop-loss 10–15 dollar" (R5).** Which meaning?
   a) **$10–15 of gold price distance** (≈100–150 pips, e.g. buy 4,000 → SL 3,985–3,990). This is how it reads on the chart.
   b) **$10–15 of account risk** per trade (position size scales to fit).
   I recommend (a) as the max SL distance in the engine, plus an optional position-size calculator for (b).
3. **2-touch zones (Z14).** Show them as "Forming" (visible, lower strength, not tradable alone) as proposed, or hide them entirely?
4. **Live data provider.** Primary + fallback? Options: OANDA v20 streaming (closest to the instructor's charts; needs an account), Twelve Data, Finnhub, Polygon. I'll ship the mock generator regardless.
5. **News calendar source.** Finnhub, FMP, or Trading Economics (all need API keys). Scraping Forex Factory is fragile and against its terms.
6. **Day 5 material.** Does it exist? If yes, please upload it.
7. **Engulfing definition (E1).** The PDF never defines it. I'll use: opposite-colour prior candle, current body fully covers the prior body, and own-side score > 50% (C6). OK?
8. **Minimum R:R.** Use 2.0 for TP1 (from the "better than 2:1" example)?

---

# Phase 1b Addendum: Reference Chart & Updated Confirmation Rules (18 Nov 2026)

Source: your 1H OANDA XAUUSD screenshot with numbered touches, plus the re-sent PDF pages
(D1 p.9 buying/selling candles, D2 p.11 shortcut formula). The Phase 2 engine already exists,
so this addendum lists only **what the chart confirms, what it contradicts, and what changes**.

## A. Reference chart, read touch by touch

| Zone | Instructor's lines | Touches | What each edge is made of |
|---|---|---|---|
| **Resistance** | 4,127.24 – 4,147.28 (≈ $20, ≈ 1.5 × 1H ATR) | **6** (1st–6th) | **Top = 1st touch WICK** (spike high after the rally). **Bottom = BODY tops** of the 2nd, 3rd, 4th, 6th touches. The **5th wick pokes above** the top line and closes back below: a poke, not a break (Z8). |
| **Support** | 4,030.06 – 4,037.20 (≈ $7) | **3** (1st–3rd, arrows) | **Bottom = wick lows** (3rd touch's long lower wick tags ~4,030). **Top = body lows** of the touch candles (the shaded boxes). |
| After the 6th resistance touch | price falls through support with large red closes to ~4,020 | | **Break with conviction** (Z9) |
| Right edge | price returns to ~4,031 **from below** | | **Role reversal**: broken support retested as resistance (Z7/Z10) |

This confirms the Golden Rule (Z2) exactly: outer edge from the first touch's wick, inner edge from later touches' bodies.

## B. Current engine vs. the chart (diagnostic run on a reconstruction)

| | Instructor | Phase 2 engine today | Prototype fix |
|---|---|---|---|
| Support | 4,030–4,037, 3 touches, broken + retest | **4,031–4,038, 3 touches, BROKEN, retest in progress ✓** | (must stay ✓) |
| Resistance | 4,127–4,147, **one** zone, 6 touches | ✗ **Split into two zones**: 4,127–4,134 (4 touches) and 4,140–4,148 (2) | **4,127–4,148, 6 touches, 1 poke ✓** |
| Minor levels in between (4,055 / 4,080 / 4,108) | not marked | shown (each broken 2–3×) | must be hidden |

**Root cause:** touches are grouped by wick price within a tight tolerance, and width is capped at 0.8 ATR.
A zone whose top is a wick and whose bottom is bodies $20 lower (1.5 ATR) can't form.
**Fix (Phase 2b):** wick-anchored band clustering (the first touch's wick anchors the zone; later touches join while their
wick lands inside the band growing toward their bodies), width cap raised to ~2.0 ATR, and zones broken ≥ 2× without
a retest hidden from display. This chart becomes a **golden test**: both zones must match.

## C. New and changed rules

| ID | Rule | Status |
|---|---|---|
| **Z6′** | Shells now **Weekly → Daily → 4H → 1H → 30m** (adds W1). Lower-TF zones must sit inside a higher-TF zone | Changed (W1 added) |
| **Z2′** | Zone width up to ~2 ATR of its timeframe; wick-anchored clustering | Changed |
| **Z16** | Hide zones broken ≥ 2× unless retested | New |
| **E7** | **Two-candle confirmation (the main funda)**. *Support:* (1) a rejection candle at the zone with a **long lower wick** (e.g. 90%, "prominent") and a **green body**, then (2) a confirming candle that **closes cleanly above the zone top**. *Resistance:* mirror (long upper wick + red body, then a close cleanly below the zone bottom). The signal fires only when candle 2 **closes** (C8) | **New: becomes the primary trigger** |
| **E2′** | A rejection candle alone no longer fires a signal: it moves the setup to a new state, `REJECTION_SEEN — awaiting confirming close` | Changed |
| **E8** | **Cross-timeframe confirmation**: zones anchored on 1H / 4H / D1 / W1; closes and wicks checked on 5m / 15m / 30m / 1H before a live signal | New |
| C3 | Re-sent pages re-confirm the body-colour formula (70% wick + 30% red body = 70% buying; with a green body = 100%) | Unchanged ✓ |

**PDF note:** in the dark TradingView image (D2 p.11), the *selling* candle's upper wick is labelled "(Buyer pressure)". That
contradicts the text (upper wick = seller pressure). It's a typo in the image; the text rule C2 stays.

## D. Schema / structure deltas (all additive; response time unaffected)

- `engine/confirmation.py`: E7/E8 two-candle and cross-TF logic.
- `TF.W1` (Twelve Data `1week`, bars aligned to Monday 00:00 UTC) through candle builder, history and shells.
- `Setup.state` gains `REJECTION_SEEN`. `Setup.confirmation = {rejection_ts, rejection_wick_pct, confirm_ts, confirm_close, confirm_tf, cross_tf: [{tf, ok}]}`.
- `ZoneOut.touch_list = [{n, ts, price, from_side, poke}]`, so the chart can draw **1st / 2nd / 3rd…** labels exactly like your screenshot.

## E. Decisions needed

1. **"Closes cleanly"** above/below the zone = close beyond the edge by ≥ 0.1 ATR **and** the candle's body mostly outside the zone?
2. **Rejection wick threshold:** minimum lower/upper wick ≥ 50% of the candle, with ≥ 70% scored as "strong" (the PDF's 70% buyer-wick examples)? 90% would be very rare.
3. **Engulfing (Day 4 Golden Rule):** keep it as a second trigger only when the engulfing candle itself closes beyond the zone, or drop it?
4. **Stop-loss vs wide zones:** with a $20 zone, "SL beyond the zone" breaks the $15 cap. Use **SL beyond the rejection candle's wick** (outside the refined lower-TF zone), and skip the trade if that is still > $15?
5. **Cross-TF confirmation:** must the next-higher timeframe's candle also close beyond the zone (strict, fewer signals), or merely not close back inside it (lenient)?
6. **Nesting:** must every live signal's zone sit inside a higher-TF zone (strict), or is nesting a confidence boost (current)?
7. **OANDA:** your chart uses OANDA prices; Twelve Data can differ by a few cents. Add an OANDA adapter as fallback?

## F. Defaults chosen by an earlier build session (NOT confirmed by the user), implemented in Phase 2b

| # | Decision | Implementation |
|---|---|---|
| 1 | Clean close = most of the body outside the zone, plus a small pip buffer | close ≥ 5 pips ($0.50) beyond the edge **and** ≥ 60% of the body outside (`clean_close_*` params) |
| 2 | Long wick ≥ 50% of range; ≥ 70% strong | `rejection_min_wick_pct=50`, `rejection_strong_wick_pct=70`; green/red body required |
| 3 | Engulfing only with a clean close beyond the zone | `confirmation.find_confirmations` (E1′) |
| 4 | SL just beyond the rejection wick; skip if risk > $15–20 | wick − spread − 5 pips; $10 floor kept; $15–17 flagged "wide stop"; > $17 skipped (cap changed to $17 by the user) |
| 5 | Lenient cross-TF: execution candle closes beyond, nothing closes back inside | next-higher TF checked; a close back inside before TP1 → `INVALIDATED` |
| 6 | HTF nesting boosts confidence, never blocks | +10 strength per shell (W1 → … → M5) |
| 7 | OANDA live feed | `oanda_stream` + OANDA candles (UTC-aligned), primary in the production config |
