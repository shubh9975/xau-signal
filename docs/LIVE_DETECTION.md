# Live Zone Detection & Signal Broadcasting

How the engine applies the reference-chart rules to live XAUUSD prices, candle by candle.

## 0. Rules, not training

The engine was **not trained** on your chart images, and nothing in it is machine learning or image
recognition. Your PDF rules and reference charts were translated into fixed code (outer edge = first touch's
wick, inner edge = later touches' bodies, 3 touches = valid, rejection wick + clean close = entry). The
reference charts are **pass/fail tests**: `tests/test_zones.py::test_reference_chart_golden` rebuilds your 1H
OANDA chart and requires exactly your two zones (resistance ≈ 4,127–4,147 with 6 touches and the 5th as a poke,
support ≈ 4,030–4,037 with 3 touches). If a change to the engine breaks that, the build fails.

Consequences:
- **Deterministic:** the same closed candles always produce the same zones and signals (also tested).
- **Explainable:** every signal lists the rule IDs that fired.
- **Fast:** ~10 ms median, ~18 ms worst case for all 7 timeframes and 3 modes (target < 50 ms).
- **Restart-safe:** zones are re-derived from candle history, so a restart loses nothing.

## 1. Dynamic zone creation on live candles

```
OANDA stream / Twelve Data ─► TickValidator ─► CandleStore ─► bar closes? ─► StrategyEngine ─► Redis + bus ─► WebSocket hub ─► dashboard
   (bid/ask ticks)            (spikes, NaN,     M1…W1 bars,    (on the next      (only the TFs
                               crossed quotes)   UTC-aligned    tick, or by the    that closed are
                                                                1 s clock)         recomputed)
```

### When the engine runs
| Trigger | What happens |
|---|---|
| A bar closes on any timeframe (first tick of the next bar, or the 1-second clock if no tick arrives) | That timeframe's zones are recomputed; all three modes are re-evaluated |
| Every 5 s | Modes re-evaluated against the live price (zone roles, "approaching", distances). Cheap: per-TF results are cached |
| Feed switch (OANDA → Twelve Data, etc.) | Recent bars are re-fetched from the provider before trusting new signals |
| Hourly | Closed bars are reconciled with provider candles (fixes any drift from tick-built bars) |

Only **closed** candles feed zone and signal logic (rule C8, never act on an unfinished candle). The forming
candle is only used for the chart and the live price.

### How a zone is built (per timeframe: W1, D1, H4, H1, M30, M15, M5)
1. **Swings.** An ATR zigzag finds swing highs and lows (a swing is confirmed once price reverses ≥ 1 ATR).
2. **Grouping (wick-anchored).** Swings whose **wick** lands inside an existing band (± 0.35 ATR) join it. The band
   spans the first touch's wick and the later touches' bodies, up to 2.5 ATR wide. Highs and lows both count,
   which is how support becomes resistance (role reversal).
3. **Edges (your Golden Rule).** Outer edge = **wick of the 1st touch**; inner edge = median **body edge of later
   touches**.
4. **Touch counting.** Every candle since the 1st touch is replayed against the box:
   - a **touch** = price enters the zone and leaves again by ≥ 1 ATR on the same side;
   - a **poke** = a wick beyond the far edge that closes back (still a touch, flagged ↑/↓ on the chart);
   - a **break** = price leaves on the *other* side (the zone flips role; the next visit from that side is a **retest**).
5. **State.**

| Completed touches | State | Chart |
|---|---|---|
| 2 | `FORMING` | **dashed** box, labels 1st, 2nd |
| ≥ 3 | `VALID` | solid box, labels 1st, 2nd, 3rd… |
| broken, awaiting retest | `BROKEN` | dotted grey |
| broken then retested | `RETESTED` | solid, role flipped |

   Zones sliced through 3 times in a row are retired; zones broken twice without a retest are hidden.
6. **The touch in progress.** While price is inside a zone, the touch it is making is sent as `live_touch`.
   The chart draws a dashed **"3rd · live"** label. When price leaves, it becomes a counted touch and a
   2-touch FORMING zone turns VALID (dashed → solid) on the next engine run.
7. **Shells.** Zones on lower timeframes that sit inside higher-timeframe zones (W1 → D1 → H4 → H1 → M30) get
   +10 strength per level, which raises confidence. Nesting never blocks a trade.

## 2. Which zones can fire a signal: the 3-touch rule

A reaction fires a signal **only if it is the 3rd touch of the zone or later** (`min_touches_to_trade = 3`).

The count works across timeframes: completed touches whose zone-timeframe bar **closed before** the rejection
candle began, **plus this reaction**. For example, with a 4H zone that has 2 completed touches:
- a 15m rejection *inside the 2nd touch's 4H bar* is still the 2nd touch → **no signal**;
- a rejection after that 4H bar closed is the **3rd touch** → eligible.

The same rule covers retests: a broken zone retested from the other side counts its earlier touches.

## 3. Real-time signal triggering

Per mode: zones from H1 / H4 / D1; execution candle M5 / M15 / H1; lenient cross-check M15 / M30 / H4.

```
execution-TF candle closes
  └─ at the refined (innermost) zone, within the last 3 bars:
       rejection candle: wick reached the zone, rejecting wick ≥ 50% of range (≥ 70% = strong),
                         green body at support / red at resistance, did not close through the zone
       confirming candle: close ≥ 5 pips beyond the zone edge AND ≥ 60% of its body outside the zone
       (or a Day-4 engulfing candle that itself closes cleanly beyond the zone)
  └─ 3rd-touch rule ✓ (§2)        └─ not inside a high-impact USD news window
  └─ stop just beyond the rejection wick (+ spread + 5 pips); $10 floor; $15–17 flagged; > $17 → skipped
  └─ TP1 / TP2 at the next opposing zones; TP1 must be ≥ 2:1
  └─ cross-TF (lenient): the next-higher TF must not close back inside the zone
  ⇒ state ACTIVE
```

States the dashboard shows: `APPROACHING_ZONE` → `AT_ZONE_AWAITING_CONFIRMATION` → `REJECTION_SEEN`
(rejection printed, waiting for the clean close) → `ACTIVE` → `TP1_HIT` / `TP2_HIT` / `STOPPED`, or
`INVALIDATED` if the trade expires after 72 h without reaching TP1 (an expiry after TP1 stays `TP1_HIT`).

Early exit ("a candle closes back inside the zone before TP1 ends the trade") is **OFF by default**: the stop
manages the risk, so subscribers are not spammed with invalidation alerts. Turn it on with
`INVALIDATE_ON_CLOSE_INSIDE=true` (env) or `--invalidate on` in the backtest; `make backtest` runs both.

### Broadcast path and timing
| Step | Time |
|---|---|
| Execution candle closes → bar closed by the first next tick or the 1 s clock | ≤ 1 s |
| Engine run (all TFs and modes) | ~10–20 ms |
| Snapshot validated (Pydantic) → Redis + pub/sub | ~1–3 ms |
| WebSocket hub → browser | network RTT (~50–150 ms India ↔ Singapore) |

When a setup first becomes `ACTIVE`, the worker emits a dedicated **`signal`** event (`event: "NEW"`). It emits
`UPDATE` events on TP1 / TP2 / stop / invalidation. Alert IDs are de-duplicated (no repeats on engine re-runs or
restarts), stored (`GET /api/v1/signals`, last 50) and sent to **every** connected client whatever mode it is
viewing. Each alert carries `latency_ms` (candle close → broadcast), so you can monitor it in production.

The dashboard then:
- shows a toast with entry / SL / TP1, the touch number and the wick %;
- adds the alert to the Signal alerts list;
- draws the rejection dot and BUY ✓ / SELL ✓ arrow on the chart;
- flashes the tab title when the tab is in the background;
- optionally plays a sound and shows a browser notification (user opt-in).

A client that was disconnected refetches `/snapshots` and `/signals` on reconnect, so no alert is lost.

## 4. Tuning

All thresholds live in `backend/app/engine/params.py`, each tagged with its rule ID:
`min_touches_to_trade`, `cluster_tol_atr`, `width_min_atr` / `width_max_atr`, `leave_distance_atr`,
`rejection_min_wick_pct` / `rejection_strong_wick_pct`, `clean_close_buffer_usd`, `clean_close_body_frac`,
`rejection_max_gap`, `sl_min_usd` / `sl_warn_usd` / `sl_max_usd`, `min_rr_tp1`.
After changing any of them, run `pytest`: the reference-chart test will tell you if zone marking still
matches your chart.

## 5. Evidence (tests)

| Test | Proves |
|---|---|
| `test_reference_chart_golden` ×8 | Your chart → exactly your two zones, edges and touch counts |
| `test_zone_grows_candle_by_candle_forming_then_valid` | Candle-by-candle replay: FORMING (2) → VALID (3), never out of order |
| `test_touch_in_progress_is_exposed_live` / `…_live_sixth_touch` | The live "nth" touch is reported while price is in the zone |
| `test_third_touch_rule_across_timeframes` | A 15m reaction inside the 2nd 4H touch bar ≠ 3rd touch |
| `test_confirmation.py` (9 tests) | Wick 50/70%, colour, clean close + buffer + body 60%, engulfing only with clean close, cross-TF, invalidation |
| `test_alert_broadcast_new_then_update_without_duplicates` | NEW then UPDATE, no duplicate on re-runs, stored for reconnects |
| `test_hub_sends_alerts_to_every_mode…` | Alerts reach all clients; snapshots only their mode |
