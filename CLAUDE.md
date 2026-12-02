# CLAUDE.md — rules for every session

## Safety
- PAPER only. Never add code that places, simulates or prepares a real order or connects a broker.

## Locked risk rules (do not change without asking)
- SL $10 minimum, $15–$17 warning, $17 hard cap.
- RR >= 2 decides what COUNTS (see v5.24 below).
- 1 trade per UTC day (default; configurable, see v5.24).
- Early exit off.

### v5.24 changes (approved by the user)
Applies to level / pin-candle signals (`level_signals.py`). The old mode engine (scalp/intraday/swing) stays strict:
`rr_gate="strict"`, `sl_over_cap="skip"` in `params.py`.
- **Sub-2:1 = warn mode** (`level_rr_gate="warn"`, env `LEVEL_RR_GATE`): a confirmed signal whose TP1 is under 2R is NOT blocked.
  It is shown as class `extra` with `rr_warning` ("RR 1.2:1 (<2:1 target)"), always with TP1 and TP2. It never takes the COUNTS slot.
  `strict` restores the old hard block.
- **SL clamp** (`level_sl_over_cap="clamp"`, env `LEVEL_SL_OVER_CAP`): a structural (wick) stop above $17 is set to exactly $17.
  Metadata: `sl_structural_usd` (what the wick needed), `sl_clamped`, `risk_usd`. Stops under $10 are still widened to $10
  (`sl_clamped` true). `skip` restores the old no-trade. A clamped signal can COUNT only if its STRUCTURAL RR >= 2 (TP1 distance ÷ the stop the wick really needed, `rr_structural`),
  never because the $17 clamp made the executed RR look bigger. Clamped with structural RR < 2 = `extra` (warning names the $17 clamp vs the wick stop);
  the executed RR on the clamped stop is still shown as `rr1`.
- **Entry triggers**: `trigger_type` is `Pin-Candle` (wick rejection, `REJECTION_CLOSE`) or `Zone` (close / momentum at a zone or
  marked level). Both carry Entry, SL ($10–$17), TP1 and TP2. Zone/level rules above are unchanged.
- **Daily cap**: `MAX_TRADES_PER_DAY` (default 1, 0 = no cap) with `DAILY_CAP_MODE` = `strict` (always 1, default) or `override`
  (honours MAX_TRADES_PER_DAY). The UI shows "N trade/day". Never raise it without the user asking.

### Paper tracking (PAPER only: nothing places or prepares a real order)
- `app/engine/paper_tracker.py`: every `counts` signal becomes an ACTIVE paper trade immediately; `Performance -> Live paper`
  merges these with the journal (`paper_trades.csv`). Closed trades go to `data/paper_level_trades.csv`, active ones to
  `data/paper_level_active.json` (survive restarts). Never edit those files by hand.
- Resolution on 5m bars: stop first, TP1 kept if the stop hits later, TP2 completes, expiry after 24 h.
- Per trade: MFE and MAE ($), PnL ($, points, pips), R. Money is per 1 oz; 1 point = $1, 1 pip = $0.10.
  A bar that hits the stop is not credited as MFE (conservative).
- **Extra / shadow book** (`?book=shadow`): `extra` (sub-2:1) signals and COUNTS signals over the daily cap are tracked the same way
  but reported separately. They must never be mixed into the COUNTS / Live paper stats.

### v5.25 Liquidity sweeps (context only)
- `app/engine/sweeps.py`, scanned on EVERY timeframe M5-W1 from that TF's own closed candles (`snapshot.sweeps`, additive). Bearish =
  first bar above a prior swing high that closes back below within 1-2 closed bars; bullish mirrors it. Close beyond = acceptance = no sweep.
- A sweep NEVER creates a trade, an entry or a COUNTS slot and never changes a zone or a pin signal. It can only add `sweep_context` to a
  same-TF, same-side zone-rejection signal. COUNTS still needs zone + closed-candle pin + SL $10-$17 + structural RR >= 2 + 1/day.
- v5.25.3 quality gates (env `SWEEP_MIN_SWING_ATR` 0.5, `SWEEP_MIN_REJECT_ATR` 0.1; XAU ATR multiples only, never calibrated from other instruments): the swept pivot must be a clear swing and the confirming close must sit back inside the level.
- Defaults (env `SWEEP_*`): pivot 3 bars, lookback 60, max poke 0.9 x ATR(TF) (v5.25.7 #11, was 0.5), min poke max($0.50, 0.1 x ATR), confirm 2 bars, hold 2 bars, expiry in bars M5 36 / M15 24 /
  M30 16 / H1 12 / H4 8 / D1 5 / W1 3. UI: dashed violet lines (never green / red / gold).

### v5.25.4 hardening (approved by the user)
- **Clamped stops are strict (Option A):** a stop clamped to $17 because the wick needed more (`sl_structural_usd > 17`) is NEVER COUNTS, whatever its
  structural RR. It is filed as `extra` (shadow book) with the badge "Stop clamped to $17 (the wick needed $X): shadow only, never COUNTS (strict)".
  Stops widened up to the $10 floor are unaffected. (Supersedes the v5.24 "clamped can COUNT if structural RR >= 2" rule.)
- **Scan -> ingest gate** (`level_signals.gate_for_ingest`, called in `engine_runner`): a tradeable signal first seen stale (candle closed longer ago
  than `STALE_AFTER_S`: M5 1 h, M15 3 h, M30 6 h, H1 12 h = 12 closed bars each; confirmed by the user) or inside a HIGH-impact news window (+-30 min, only
  when a news provider is configured) goes to the SHADOW book, never COUNTS, never dropped. Fresh ones are offered as COUNTS; the ledger-aware 1/day cap decides.
- **/performance:** COUNTS stats come only from `paper_level_trades.csv`; the old `paper_trades.csv` journal is reported separately in `journal`.
- **Sweep attachment:** `sweep_context` attaches for the sweep's whole active life (`valid_until_ts` = confirm_ts + expiry bars x TF), same TF + direction,
  swept level inside the signal's zone band (+ tolerance). Still context only: no trade, no COUNTS, no score.

## Locked zone rules (do not change without asking)
- 3 touches; only the latest 3 count.
- Body-to-wick bounds:
  - support = lowest wick → median body bottom
  - resistance = median body top → highest wick
  - weekly = wick-to-wick
- Zones on 30m/1h/4h/D/W; 5m/15m use the 1h zone.
- A zone lives until a 1h close through it.
- Broken once → flipped level (SBR/RBS); dropped if closed back through.
- Only touches in the current role count (none before the last close through it).
- TP = next opposing zone, never skip one.
- Never change any of these, or the marked levels in `backend/marked_levels.json`, without asking the user.

## Secrets
- Never print, log, copy or show the contents of `backend/.env` or the API key.
- Never include `backend/.env` in a zip.

## Data
- Live data only: `FEEDS=["twelvedata_bars"]`, `TWELVEDATA_PLAN=basic`, `ALLOW_MOCK_FALLBACK=false`.
- Never fall back to mock data.

## Verification
- Keep the full backend test suite green: `cd backend && .venv/bin/python -m pytest -q`.
- Never claim something works or matches without running it and showing the output.

## Process
- Ask the user before any rule change.

### v5.25.4 M1 sweep signals (SHADOW ONLY, approved by the user)
- `app/data/m1_backfill.py`: M1 is NOT polled. ~120 closed 1-minute bars (1 credit) are fetched on demand only while the live ladder says price is at a zone
  (`at_zone_now`) AND the cached newest M1 bar is older than 5 min. Skipped (logged) unless credits left > the day's remaining M5 closes + reserve (20).
  Real provider bars only: the CandleStore's own M1 is synthetic. M1 is NOT in `ENGINE_TFS` / `SCAN_TFS`; no M1 pin signals. `M1_BACKFILL=false` disables.
- M1 sweep floor = `max($0.25, 0.1 x ATR_M1)` (M1 only; other TFs keep $0.50), expiry 60 bars. M1 ATR comes from the cached bars (logged at the first backfill).
- `app/engine/sweep_signals.py`: a confirmed M1 sweep at a 1h 3-touch zone / marked level (role agrees) -> `trigger_type="sweep"`, `counts=False`, `shadow_only`.
  Entry = confirm-bar close; SL = the zone's far edge via `build_plan` ($10-$17, Option A: clamped = shadow); TP = next opposing zone; structural RR >= 2 required.
  One per level + side + UTC hour. `gate_for_ingest` (M1 stale 720 s, news embargo) only annotates it; it never becomes COUNTS and never uses the 1/day slot.
- M5+ sweeps stay context only.

### v5.25.7 (approved by the user)
Verified: 651 pytest, 153 vitest, tsc clean (518 / 117 at the v5.25.7 bump; then the Signals & health summary, resting liquidity pools, the end-to-end review fixes, the Area 5 UI decisions and the channel / sweep decisions below). Nothing below changes the COUNTS cap (1/day), SL $10-$17, RR >= 2, the zone rules, the
close-outside gate, `REJECTION_ONLY`, or the pattern neckline rule.
- **Pattern-conflict gate (v5.25.6):** a CONFIRMED chart pattern pointing the other way, on a timeframe >= the signal's, with its neckline within
  `PATTERN_NECK_BAND_USD` ($30) of the signal's zone / broken line, demotes the signal to the SHADOW book (never COUNTS, never dropped) with the note
  "pattern conflict: ...". A FORMING pattern is only a non-blocking heads-up. Channel signals reuse the same `pattern_conflict_find` / `note` unchanged.
- **Patterns by timeframe panel (v5.25.6):** `snapshot.patterns_by_tf` (D1..M15, FORMING / CONFIRMED, neckline, distance, gating chip). Display only.
- **Channel breakout-pullback shadow engine** (`app/engine/channels.py`; `snapshot.channels`, `snapshot.channel_signals`): a channel = two parallel
  trendlines on H1 / H4 / D1 (>= 3 touches per line, touch tolerance 0.25 x ATR, **parallel tolerance 15%** of the mean width, min width max(1.5 x ATR, $20),
  min slope: EACH line >= 0.5 x ATR over the span (v5.25.7 decision #12, not the average of the two); the two lines' touch spans must overlap >= 3 bars (decision #13, was 1); lines live in bar-index space so weekend gaps do not bend them). Breakout = a CLOSED channel-TF candle closes >= $0.50
  beyond a line (a wick never counts). Entry = a CLOSED M5/M15 candle that wicks to the pad (0.15 x M5 ATR) of the broken line and closes back on the breakout side
  (never a forming candle). A close back inside beyond the buffer invalidates; no pullback within 12 closed channel-TF bars = expired.
  SL = beyond the line / pullback swing, $10-$17 clamp (Option A: clamped = shadow); TP1 = next opposing zone (RR >= 2 to be tradeable); TP2 = channel-width measured move.
  Routing: `trigger_type="channel_breakout"`, `counts=False`, `shadow_only=True`, `class="extra"`: SHADOW book only, never COUNTS, never the 1/day slot.
  Promoting channel signals to COUNTS is a separate future decision: ask first. Do not change the 15% tolerance without asking.
- **Channels panel + chart lines (display only):** the panel lists active setups (PULLBACK_ENTRY, BREAKOUT: direction, broken line, distance, expiry bars left of 12)
  and at most one INSIDE channel per TF within 1.5 x ATR (`INSIDE_NEAR_ATR`, shared by the panel and the chart); UNCONFIRMED / EXPIRED / INVALIDATED are hidden (footer count).
  Diagonal upper / lower lines are drawn on the price chart (bottom layer, behind candles) from display-only anchor `points` in the payload (exact across time gaps on any
  chart TF); INSIDE muted cyan dashed, broken line emerald / rose, tags like `1h CH BREAKOUT ↑`.
- **Per-timeframe sweep markers (display only):** the sweep detector is unchanged (context only, see v5.25). The chart draws, for the selected TF and every higher TF,
  a dashed violet level line from the swing that made the pool plus a triangle at the wick, tagged `5m SWP ↑` / `1h SWP ↓` (app TF labels; M1 and lower TFs are panel-only).
- **Chart toggles:** "Channels" and "Sweeps" checkboxes beside each other in the chart readout strip (default ON, remembered per browser; the Channels panel has the same
  switch for channels). Overlay colours stay distinct: zones green / red, marked gold, sweeps violet, channels cyan / emerald / rose.
- **Signals & health panel (display only):** `/api/v1/performance` (journal source) adds `summary` = `live` (COUNTS book), `shadow_channel` (SHADOW rows with
  `trigger_type="channel_breakout"`) and `shadow_other` (every other shadow row), each a normal bucket (signals, closed, win rate, avg R) over the same `days` filter.
  The three are never added together: shadow results never change the Live win rate, the COUNTS stats (`overall`) or the 1/day slot. The panel also shows APP_VERSION,
  data feed + browser WebSocket state, last engine pass (ms) and the number of pattern-conflict blocks in the current signal window.
- **Resting liquidity pools (display only, `snapshot.liquidity_pools`, `sweeps.detect_pools` / `scan_pools`):** per timeframe M5..W1 (never M1) from that TF's own CLOSED candles:
  a significant swing high (buy-side, above price) / low (sell-side, below) = a `pivot_k` fractal whose swing height >= `pool_min_swing_atr` (1.0) x ATR(TF), at most
  `pool_lookback` (200) bars old. `RESTING` until a later closed bar takes it (the sweep detector's own `taken` test); `SWEPT` when that is one of the active sweeps (id linked);
  taken without a sweep (acceptance beyond / failed breakout) = structurally broken = dropped. Equal highs / lows within 0.15 x ATR are one pool (`touches`). Kept: the 3 nearest per side
  per TF. Never a trade, a zone, a score or a COUNTS slot; the sweep detector itself is unchanged. Chart: faint dotted slate lines + `30m LIQ ↑` / `↓` tags (selected TF all pools, higher TFs
  nearest per side only), behind the candles, never autoscale; follows the "Sweeps" toggle.
- **Live cadence:** the provider forming-candle poll stays at 150 s (`LIVE_MID_POLLS` max 1: 552 of 800 Basic credits a day), so the header's "REST POLL ... 2m 13s ago" is by design: do not
  poll the provider faster. The dashboard re-reads the server's CACHED snapshots (no credits) every 8 s with the socket open and every 5 s without it; websocket reconnect backoff is 0.5 s -> 8 s (`frontend/src/lib/cadence.ts`).
- **Reference image:** `docs/reference/liquidity_sweep_m5_xauusd_2026-11-24.jpeg` (+ README) is a visual reference only; it is never shipped or loaded at runtime.
- **End-to-end review fixes (applied from `xau-signal-review-fixes.diff`, see REVIEW.pdf; APP_VERSION stays 5.25.7):** the live ladder now applies the scan's `REJECTION_ONLY` rule (a plain close is not a live signal)
  and gates on the member zone band the candle confirmed from (not the merged area); a stale live confirmation never takes the day's slot (`counts` needs `stale is None`);
  the pattern-conflict gate also runs in the mode engine and alert path; live pattern-conflict demotion is `extra` like the scan; D1 3-touch levels show as pending; malformed `marked_levels.json` / missing H1 now log warnings;
  `detect_sweeps` returns every active sweep newest first. Open proposals needing the user's decision (NOT applied): canonical pin definition (F4), D1 zone bounds (F5a), close exactly at band edge (F6),
  terminal SL/TP row for vanished live signals (F7), pin opening on the wrong side (F8), `min_bars_between_touches` (F11).
- **Three Area 5 UI / live-signal decisions (approved by the user, display only; no trading rule changed, `REJECTION_ONLY` untouched):**
  (1) **Panel defaults (A5-F11):** News, Candle read and Zones start CLOSED; every other right-column panel stays open (`frontend/src/lib/panelDefaults.ts`; a choice already saved in the browser still wins).
  (2) **Sort / cut to one (A5-F6):** in `live_signals` an active CONFIRMED / CONFLICT area now outranks a WAITING area, so a WAITING area at the current price never hides a still-live confirmation at a just-left zone.
  Within each group the old order holds (price inside the area, newest touch, higher confidence). It changes which signal the card shows, not what counts as a signal, the COUNTS slot or any risk number.
  (3) **Three-state empty live card (A5-F4 step 2):** the empty card gets price + zones + marked levels + recent signals and says why: `No area` (price between zones, nearest above / below), `Waiting` (price at an area, no confirming
  closed candle yet) or `Resolved / stale` (a confirmed signal from the last 4 h is no longer live: SL / TP1 hit or aged out; see History) (`frontend/src/lib/liveEmpty.ts`).
- **Three more review decisions (approved by the user; `REJECTION_ONLY`, 15% parallel tolerance, COUNTS cap and risk numbers untouched):**
  (#12, A4-LOW-1) every channel trendline must individually travel >= `min_slope_atr` (0.5) x ATR over the channel span (`channels.py`, `detect_channel`); the average of the two lines no longer counts, so a channel with one flat line is not drawn.
  (#13, A4-LOW-2) the two lines' touch spans must overlap by >= `min_overlap_bars` (3) bars (overlap = earlier of the last touches minus later of the first touches; was 1).
  (#10, A3-F3) **keep strict, no code change:** a sweep gets zone confluence, and an M1 sweep builds a shadow signal, only when the zone role is RESISTANCE (bearish) / SUPPORT (bullish); IN_ZONE never qualifies. Pinned by `tests/test_decisions_v5257.py`.
  Still open (not decided): F4 pin threshold, neckline anchoring, #11 and the other review proposals.
- **Three Area 4 decisions (approved by the user; `REJECTION_ONLY`, 15% parallel tolerance, COUNTS cap and risk numbers untouched; channel signals stay SHADOW only):**
  (#14, A4-LOW-7) the chart threads each channel line's `slope_per_bar` and the channel TF's seconds into `valueAt` (`ChartChannelLine.ext`), so a line runs on past its last anchor at the payload slope (a last segment that spans a weekend gap no longer
  flattens it); `projectLine` runs it on to the newest chart bar only when the payload is at most 2 chart bars behind. `logicalAt` median-gap handling is unchanged.
  (#15, A4-HIGH-2) a confirm that fired inside the window BEFORE the channel closed back inside (INVALIDATED) or ran out its 12 bars (EXPIRED) is backfilled into the shadow log (`scan_channels`), tagged `backfill: "pre_invalidation" | "pre_expiry"`
  (+ `channel.resolution`, note prefix), so shadow stats are not survivorship-biased (same idea as the level-signal stale -> shadow backfill). The channel keeps its INVALIDATED / EXPIRED status (never flips to PULLBACK_ENTRY), counts=False, dedupe by id.
  NOT decided / not implemented: a second breakout of the same lines after invalidation.
  (#16, A4-LOW-6) a channel row whose TP1 is the projected 2.0R target (no opposing zone beyond the entry) stays in the shadow log but is `tradeable: false` ("projected TP1 (2.0R, no opposing zone): not tradeable, shadow measurement only").
  `tp1_projected` now means exactly that (`tp1_is_projected`); it used to be `plan.tp_projected`, which is also set when only TP2 is projected (one zone), so a real zone TP1 was wrongly labelled projected.
- **Diff-size check (cumulative patch):** the 349,721-byte figure was taken BEFORE the long `diff -ruN -x <exclude> ...` option text was stripped from each file's header line (145 bytes x 61 files = 8,990 bytes; this also keeps every secrets-file name out of the patch).
  The patch is complete: applying it to a copy of backup17 reproduces the current tree exactly (0 differences).
- **M1 neckline decision (approved by the user; `REJECTION_ONLY`, peak tolerance, depth rule and the $0.50 close buffer unchanged):** the double top / double bottom neckline is the BODY edge of the single trough pivot candle,
  not the wick extreme and not a multi-candle median: `min(open, close)` of the lowest-low candle between the peaks for a Double Top, `max(open, close)` of the highest-high candle for a Double Bottom
  (`patterns.trough_neck`, used by `double()`; head & shoulders is NOT changed). Peak equality, depth and `_clear_low_between` are still judged on wicks. Confirmation is still a CLOSED candle beyond the neckline -/+ $0.50 (a wick never counts),
  so a close between the old wick neckline and the new body edge now confirms. Real data (Nov 24 1h pair 3689.08 / 3681.20): wick neckline 3620.565 -> body edge 3629.029 (candle 11-23 23:00 UTC, open 3634.614, close 3629.029); replayed on the app's H1 candles it
  confirms at the 11-24 06:00 UTC bar and is FALSE by 12:00 (closed back above the neckline), where the wick neckline stayed FORMING until the 13:00 break. Tests: `tests/test_neckline_body_edge_v5257.py`; nine older tests that pinned the wick neckline were updated with comments.
- **F6 exact band-edge close (approved by the user; `REJECTION_ONLY`, the pin / momentum thresholds, SL $10-$17, RR >= 2, 1/day and the zone rules unchanged):** in `level_signals.candle_direction` the close-outside gate is INCLUSIVE on a band zone:
  a candle closing exactly at the band top counts as at/above it (BUY, support) and exactly at the band bottom as at/below it (SELL, resistance); strictly inside the band is still no signal. Marked levels (zero-width lines) keep their strict comparison
  and pin-first rule. Scan, live ladder and `_confirming_member` all go through `candle_direction`, so they follow. Not changed: the mode engine's $0.50 clean-close buffer (`confirmation.py`) and zone lifetime (`zones._closed_through`, a locked zone rule).
  Tests: `tests/test_band_edge_close_v5257.py` (11 tests; 8 of them fail under the old strict comparison, the other 3 are controls: inside, far edge, marked line).
- **F4 canonical pin (approved by the user; `REJECTION_ONLY`, the momentum body >= 70% rule, SL $10-$17, RR >= 2, 1/day and the zone rules unchanged):** ONE pin definition, `app/engine/pin.py`, used by both engines:
  buying pin = lower wick >= 50% of the range, >= 2x the upper wick, body <= 35% (selling pin mirrors it). The level engine (`level_signals.candle_direction`) already used it; the mode engine
  (`confirmation.trigger_shape` / `rejection_wick`, which also feed the HTF-pin boost and the E13 neckline entry) asked for a 70% wick only, so it now goes through `pin_wick_pct` and `rejection_min_wick_pct` is 50.0 (was 70.0).
  The trigger kind string stays `WICK_70_30` (legacy name, stored rows). `triggers.py` (unused reference module) keeps its own 60/30 numbers and is not wired to any signal path.
  Updated tests: `test_confirmation.py::test_wick_is_70pct_any_body_colour` (66.7% BUY and 62.5% SELL are pins now, were None) and `test_p1_gates.py::test_neckline_breakout_candle_is_not_the_pullback` (its rejection candle had open 3992 below its low 3994 and a 43% body; replaced with a valid 79% upper-wick pin).
  New: `tests/test_pin_canonical_v5257.py` (11 tests; 6 fail when either engine goes back to the 70% rule).
- **F7 terminal SL_HIT / TP1_HIT row (approved by the user; display only: `REJECTION_ONLY`, the COUNTS cap, SL $10-$17, RR >= 2 and every zone rule unchanged):** in `level_signals.live_signals` a confirmed signal that has since touched its SL or TP1
  (5m bar, same test as before) no longer vanishes. It stays on the live card until its 4 h window ends as a TERMINAL row: `state` `SL_HIT` / `TP1_HIT`, `terminal: true`, `hit`, `hit_ts`, `hit_price`, with its own entry / SL / TP1 / TP2.
  It never counts (`counts: false`, class `no_trade`), so it can never take the day's slot; `live-` ids are never ingested into the ledger; no pattern / clamp demotion is applied to it. Sort order: active CONFIRMED / CONFLICT, then a terminal row, then WAITING.
  Frontend: verdict `ENDED`, headline "SELL · SL HIT 3,679.00 · 14:35" / "TP1 HIT", an "Ended, not live" block without a levels / counts line. The "Resolved / stale" empty card (#17) still covers a signal that left the card without a terminal row.
  Known behaviour (unchanged design): when the stopping candle itself re-touches the area, the ladder re-reads that newest candle as a fresh read (e.g. a new BUY), so no terminal row appears; `test_live_ladder_v522.py::test_stopped_signal_leaves_the_live_view` still passes unchanged (comment added).
  The paper tracker / History keep the real SL / TP1 result as before. Tests: `backend/tests/test_terminal_rows_v5257.py` (6), `frontend/src/lib/terminal_row_v5257.test.tsx` (4); against the pre-F7 behaviour 3 of the 6 and all 4 fail.
- **F8 open-side rule + momentum exception (approved by the user; `REJECTION_ONLY`, the F4 50% pin and 70% momentum rules, F6 inclusive edge, F7 terminal rows, SL $10-$17, RR >= 2, 1/day and the zone rules unchanged):** in `level_signals.candle_direction`, BAND zones only,
  a PIN or a PLAIN close must OPEN on the right side: BUY at/above the band top, SELL at/below the band bottom (inclusive, like F6). A candle that opens on the wrong side (opened inside or under the support and rallied through it) is a break, not a bounce: no signal even if its close is outside the band.
  EXCEPTION: a true momentum candle (`FULL_CANDLE` with body >= 70%, `_is_momentum`) is exempt from the open-side check and confirms on the close-outside rule alone (F6 inclusive at the edge), as before F8, even if it opened on the wrong side.
  Scan, live ladder and `_confirming_member` follow because they all call `candle_direction`. Not changed: zero-width marked levels (and the channel trendline zones built on them), the M1 sweep signals (they never call `candle_direction`), and the mode engine's own
  `from_right_side` rule in `confirmation.py` (a separate, looser rule: open >= zone bottom for BUY, <= zone top for SELL; pinned by `test_review_fixes.py`).
  Replay on the app's cached bars (500 per TF, 11-23 17:55 to 11-25 11:25 UTC; zones rebuilt from the same bars, scan every 6 h, union by id): plain F8 dropped 12 of 45 level signals (all `FULL_CANDLE`, 1 counts-class) and surfaced 4; with the momentum exception all 12 return (old 45, new 45, 0 dropped, 0 added), i.e. every one of them was a momentum candle. Ledger `paper_level_trades.csv` (older rule versions): 110 band rows checkable in the cache, 38 would drop (1 COUNTS, 37 shadow; 29 plain closes, 9 pins), momentum rows excluded.
  Tests: `tests/test_open_side_f8_v5257.py` (14 test functions). `test_band_edge_close_v5257.py` has its two momentum parametrizations back; its pin and plain-close helper candles open on the right side. `test_live_ladder_v522.py::test_pin_off_the_h1_band_inside_a_wider_h4_band_confirms_from_the_h1_band` pin opens at 3612.5 (was 3611).
  Mutation checks: with the exemption removed 9 of the F8 + F6 tests fail; with the open-side rule removed entirely 11 fail.
- **Three review decisions from the 2026-11-25 read-only evidence (approved by the user; `REJECTION_ONLY`, F4 pin, 70% momentum, F6, F7, F8 + momentum exception, M1 neckline, 15% parallel tolerance, risk rules, 1/day cap unchanged):**
  (**F11, no change**) `min_bars_between_touches` stays 1 (`params.py:44`). Evidence (cached bars, `mark_zones` at gap 1 vs 3): H1 6 zones at gap 1 vs 5 at gap 3 (4 identical); gap 3 drops the H1 support 3503.977-3520.912 (touches 11-20 18:00, 11-20 20:00, 11-25 06:00) and the M30 resistance 3678.608-3689.084, and reshuffles clusters (H1 rolling ids: 7 only at gap 1, 3 only at gap 3; M30 5 / 1; H4 11 / 5). `test_v5232.py::test_touch_gap_is_1_and_rapid_retests_join_one_cluster` stays as is.
  (**M7, no change**) the widened pattern tolerance `min(1.20 x ATR, 0.45% of price)` stays with no extra shape guards. Evidence (every bar end, the engine's own detector): H1 over 20.8 days 13 patterns at the old 0.25 ATR / 0.10% tolerance vs 40 widened (27 widened-only, 0 old-only); H4 over 83 days 9 vs 43 (35 widened-only, 1 old-only); the 11-23 / 11-24 double top (neckline 3629.03) exists only under the widened tolerance. The tests pinning 1.20 / 0.45 stay.
  (**#11, implemented**) `SweepParams.sweep_tol_atr` is 0.9 (was 0.5; env `SWEEP_TOL_ATR` still overrides). ATR stays the engine's `reference_atr` median (not raw ATR14); the floor `SweepParams.floor` (max($0.50, 0.1 x ATR); M1 max($0.25, 0.1 x ATR)) is unchanged; a sweep is still context only. It applies to every timeframe including M1.
  The known M5 sweep (sweep-bullish-M5-1795501500: level 3619.647, poke 3.011, engine ATR 5.49-5.65 at 06:25-06:35 UTC 2026-11-24): refused at 0.5x (cap 2.74-2.82), accepted at 0.9x (cap 4.94-5.08). Replay on the cached bars (rolling, at-time ATR, inactive included): distinct sweeps 159 at 0.5x vs 185 at 0.9x (M5 27/30, M15 12/15, M30 21/34, H1 17/19, H4 27/28, D1 28/33, W1 27/26); 12 old sweeps vanish because the wider cap lets an earlier, deeper first poke at the same level become the sweep instead (11 of the 12 have a same-level sweep in the new set).
  Updated tests (they pinned 0.5): `test_sweep_quality_v5253.py::test_defaults_are_xau_atr_multiples`, `test_sweeps_v525.py::test_poke_deeper_than_tolerance_is_not_a_sweep` and `::test_default_tolerance_is_half_an_atr_...` (renamed `..._is_0_9_atr_...`), docstring of `::test_tolerance_scales_with_the_timeframe_atr`. New: `tests/test_sweep_tol_v5257.py` (17 tests; those that depend on the 0.9 value fail at 0.5).
- **Final two review decisions (approved by the user; documentation only, no code or behaviour change; APP_VERSION stays 5.25.7):**
  (**F5a, D1 zone bounds, no change**) `params.py:42` `zone_build = (("W1", "wick_wick"), ("D1", "wick_wick"))` (approved in v5.17) stays: D1 and W1 zones are wick-to-wick, while M30 / H1 / H4 keep the default body-to-wick bounds (support = lowest wick to median body bottom, resistance = median body top to highest wick), exactly as the locked zone rules say.
  (**M8, SBR / RBS, no change**) SBR / RBS stays a zone LIFECYCLE state, not a separate pattern: in the code that is `ZoneState.BROKEN` (broken with conviction, awaiting retest) and `ZoneState.RETESTED` (broken, then retested from the new side) in `entities.py`, plus the flipped-level role rule in the locked zone rules. There is no `FLIPPED` enum value. A separate SBR / RBS pattern would need an explicit retest definition from the user first: ask before adding one.
  **All 19 of 19 review proposals are now decided.** The sweep acceptance rule is unchanged (a close beyond the level within the confirm window = acceptance = no sweep; the 11-23 07:15 UTC M15 bearish example is excluded by that rule, not by the tolerance). `REJECTION_ONLY`, the risk rules, the COUNTS cap and the zone rules are untouched. Verified after this entry: 651 pytest, 153 vitest, tsc clean.

### v5.25.8 Channels on M5-W1 (approved by the user; channel timeframes only)
- Supersedes the "H1 / H4 / D1" scope of the v5.25.7 channel entries: `channels.CHANNEL_TFS` = M5, M15, M30, H1, H4, D1, W1 (never M1). Each timeframe uses its own CLOSED bars, swings and ATR.
- Rules unchanged and the same per timeframe: >= 3 touches per line, 15% parallel tolerance, min width max(1.5 x ATR, $20), min slope / overlap (decisions #12, #13), 150-bar lookback,
  breakout = closed channel-TF candle >= $0.50 beyond a line, pullback within 0.15 x M5 ATR, entry on a closed M5 / M15 candle, expiry 12 closed channel-TF bars (M5 = 1 h, W1 = 12 weeks).
- Still SHADOW only (`trigger_type="channel_breakout"`, `counts=False`, never the 1/day slot). Zone, sweep, chart-pattern and risk rules untouched. The `shadow_channel` summary bucket now covers all seven channel timeframes together.
- Signal ids: H1 / H4 / D1 keep `CH-<side>-<confirm TF>-<ts>` (already in the ledger); M5 / M15 / M30 / W1 add `-<channel TF>` so one confirm candle serving two channels is not deduped away.
  (Two of H1 / H4 / D1 confirmed by the same candle and side still share an id, as before.)
- UI: panel order W -> M5 with a timeframe chip per row; chart tags `5m CH` .. `W CH`, falling back to the bare timeframe when there is no room. Visibility rules and the "Channels" toggle unchanged
  (chart drawing by chart timeframe: see the next section).
- Tests: `backend/tests/test_channel_timeframes_v5258.py`, `frontend/src/lib/channel_timeframes_v5258.test.tsx`. Mutation check: with the lists restricted to H1 / H4 / D1, 14 of the new pytest and 9 of the new vitest cases fail.
- APP_VERSION 5.25.8. Verified: 676 pytest, 168 vitest, tsc clean.

### v5.25.8 Channel chart filter + per-timeframe channel performance (approved by the user; display only, APP_VERSION stays 5.25.8)
- **Chart:** only channels of the chart's candle timeframe and HIGHER are drawn (`channelLines.onChartTf`, same rule as sweep markers): a D chart draws D and W only. The Channels panel still lists every timeframe.
  Visibility rules, the "Channels" toggle and the chart tags are unchanged. Detection, snapshot payload and signals are untouched.
- **Performance:** `summary.shadow_channel_by_tf` splits the `shadow_channel` bucket by CHANNEL timeframe (ledger `zone_tf`, never the M5 / M15 confirm `tf`): M5 .. W1 always present,
  `other` only for a row without a known one, so the parts add up to the unchanged mixed total. Same `days` filter. The Signals & health panel shows the seven rows under the total. Never added to Live.
- Tests: `backend/tests/test_channel_perf_by_tf_v5258.py`, `frontend/src/lib/channel_chart_tf_v5258.test.tsx`. Mutation checks: filter removed = 7 vitest fail; breakdown removed on the server = 5 pytest fail.
  Verified: 681 pytest, 181 vitest, tsc clean.

### v5.25.8 Per-timeframe visibility (approved by the user; display / payload only, APP_VERSION stays 5.25.8)
- **What the engine evaluates (unchanged):** zone / marked-level candle signals + live ladder: M5, M15, M30, H1 (the mode engine triggers on M5 / M15 / H1). Channels: M5-W1. Chart patterns: M5, M15, M30, H1, H4, D1
  (no W1). No candle-signal evaluation on H4 / D1 / W1. Adding detection on any timeframe is a rule change: ask first.
- `snapshot.tf_coverage` (`strategy_engine.TF_COVERAGE`, from the engine constants) reports the above.
- The first "By timeframe" table was replaced the same day by the radar below.
- `patterns_by_tf` and the Patterns panel now include M5 (it was already detected and already gated; only the listing was missing). The live card's FORMING heads-up is unchanged (M15 and higher).
- Origin timeframe (`5m` .. `W`) on the live card, signal card, signal / pattern alerts and pattern lines.
- **Chart:** channels and sweeps stay `>= selected TF`. Signal rings KEEP the v5.21 filter (signal TF <= chart TF; the user's decision) and now carry one small timeframe tag per ringed candle (supersedes v5.22 "no text on candles" for this tag only).
  No pattern drawing was added to the chart.
- Tests: `backend/tests/test_tf_surfacing_v5258.py`, `frontend/src/lib/tf_overview_v5258.test.tsx`. Verified: 684 pytest, 202 vitest, tsc clean.

### v5.25.8 Live multi-timeframe structure radar (approved by the user; display only, APP_VERSION stays 5.25.8)
- `app/engine/tf_radar.py` -> `snapshot.tf_radar`: `trade` (the live read and why it is or is not a trade), `early` (channel breakout / pullback / retest, broken-zone retest, forming pattern, neckline retest: structure only, never a trade)
  and `rows` M5 .. W1 (signal state + reason, last candle signal + why it did not count, patterns, channel + shadow signal, nearest flipped zone). It only reads engine results: it never creates, promotes, demotes or filters a signal.
- No new threshold: "at the line / zone now" is the existing zone-touch pad (0.15 x M5 ATR). Rejected channel candidates are NOT in the payload (the detector does not keep them).
- `live_verdict` mirrors the live card's precedence (`levelSignals.liveVerdict`); both are pinned by `backend/tests/fixtures/live_verdict_cases.json`.
- UI: `StatusStrip` above the signal card ("Trade signal" kept apart from "Early watch") and `TfRadarCard` in the "By timeframe" panel. The chart is unchanged.
- Tests: `backend/tests/test_tf_radar_v5258.py`, `frontend/src/lib/tf_radar_v5258.test.tsx`. Verified: 703 pytest, 206 vitest, tsc clean.

### v5.25.8 M5-only channel fallback (approved by the user; M5 channel detection only, APP_VERSION stays 5.25.8)
- Supersedes "rules the same on every timeframe" for M5 only. `channels.detect_channel`: the strict rules run first; ONLY when they find no M5 channel a second pass uses `ChannelParams.m5_*`:
  **2 touches per line, 16 % width drift**, tightened to **swings of the last 36 M5 bars** and **line touch spans overlapping >= 10 bars**. Touch spacing (3 bars), tolerance, width, slope, breakout, invalidation, expiry, entry, plan and gates are unchanged.
  M15 / M30 / H1 / H4 / D1 / W1, zones, sweeps and risk rules unchanged. `m5_min_touches=0` turns the fallback off.
- Such channels carry `relaxed: true` (panel: "5m 2-touch rule"); their signals carry `channel.relaxed` and a "2-touch 5m channel:" note. Still SHADOW only (counts False). `shadow_channel_by_tf.M5` mixes strict and fallback rows.
- Fitted to ONE drawn example (11-25 15:20-16:40 UTC: drift 15.05 %, overlap exactly 10 bars), not validated for performance. Do not loosen further without asking.
- Replay on the cached M5 bars (every close): distinct channels 7 -> 9 and 6 -> 8 (two bar sets); without the two tightenings it was 7 -> 47..51. Strict results identical.
- Known limits: one channel per TF, so a strict channel (even an EXPIRED / INVALIDATED one, which is hidden) blocks the fallback; the example is displaced at 17:40 by a strict falling channel.
- Tests: `backend/tests/test_m5_relaxed_channel_v5258.py`, `frontend/src/lib/m5_relaxed_channel_v5258.test.tsx`. Verified: 715 pytest, 209 vitest, tsc clean.

### v5.25.8 M5 fallback also after a dead channel (approved by the user; M5 only, APP_VERSION stays 5.25.8)
- Supersedes "a strict channel, even a hidden one, blocks the fallback": the fallback also runs when the chosen strict M5 channel is **EXPIRED or INVALIDATED**, and replaces it only if the fallback result is live
  (INSIDE / BREAKOUT). A live strict channel (INSIDE / BREAKOUT, incl. PULLBACK_ENTRY) still blocks; so does an UNCONFIRMED one. Other timeframes unchanged.
- The replaced channel is not shown but its pre-expiry / pre-invalidation shadow row is still logged (decision #15, `Channel.superseded`). Channels stay SHADOW only.
- Replay on cached M5 bars (every close, three bar sets): distinct channels unchanged (9 -> 9, 8 -> 8, 9 -> 9), shadow signal ids unchanged, none lost.
- Tests: added to the two `m5_relaxed_channel_v5258` files. Verified: 728 pytest, 210 vitest, tsc clean.

### v5.25.8 ICT liquidity toolkit: FVG, BOS, External / Internal (approved by the user; context / display only, APP_VERSION stays 5.25.8)
- Never a signal (live / level / channel / sweep / shadow), a score, a COUNTS row or the 1/day slot; nothing reads these back into the engine. Zone, sweep, channel, pattern and risk rules unchanged. M5-W1, never M1.
- **FVG** (`app/engine/ict.py`, `snapshot.fvgs`): c1.high < c3.low (bullish) / c1.low > c3.high (bearish), gap >= max($0.50, 0.1 x ATR(TF)), closed candles, last 200 bars. Filled = a later bar trades through the whole gap; partial fill % shown while open.
  Kept per TF and direction: 3 nearest open + 2 latest filled. No extra displacement or time-gap filter.
- **BOS** (`snapshot.bos`): a CLOSED candle >= $0.50 (clean-close buffer) beyond the latest confirmed swing (3-bar fractal, swing height >= 0.5 x ATR); each swing once; latest 3 per TF; counter-trend breaks are labelled BOS too (no CHoCH).
- **Pools** carry `liquidity`: `external` = the extreme of the last 200 bars (within 0.15 x ATR; SWEPT pools judged on the range before the sweep), else `internal` (including a single swing inside the range). Tags `30m LIQ ↑ EXT` / `INT`.
- **UI:** "Liquidity" panel (pools, FVG, BOS per TF). Chart: selected TF and higher; open FVG boxes (selected TF all, higher TFs nearest per direction), BOS line + tag (higher TFs latest only), one colour per TF,
  own **"FVG · BOS"** toggle (default on); pools stay on the "Sweeps" toggle.
- **Audit:** sweeps (12-26 per TF in 500 cached bars) and pools work on M5-W1. The two pool limits found were fixed (next section).
- Tests: `backend/tests/test_ict_v5258.py`, `frontend/src/lib/ict_v5258.test.tsx`. Verified: 757 pytest, 221 vitest, tsc clean.

### v5.25.8 Pool fixes, BOS vs CHoCH, FVG clutter (approved by the user; context / display only, APP_VERSION stays 5.25.8)
- **Pools only (`sweeps.detect_pools`); `detect_sweeps` and every sweep rule unchanged** (identical results on replay, all TFs):
  (1) equal highs / lows within 0.15 ATR are ONE pool even when the later one is more than the sweep floor (0.1 ATR) beyond the earlier one (not joined if a bar between them took the combined level; a poke that is not yet a swing still takes it).
  (2) a pool older than the sweep lookback (60) that is taken with a sweep's shape shows `SWEPT` (`sweep_id` None) for the sweep expiry window instead of vanishing; acceptance beyond is still dropped. Never a sweep, a sweep context or a signal.
  Chart: such a pool is drawn tagged `... SWEPT` (other swept pools stay on their SWP marker).
- **BOS vs CHoCH:** break in the same direction as the previous break (or the first) = `bos`; against it = `choch` (dashed line, `1h CHoCH ↓`). Direction comes from the break sequence over the whole cached history. Latest 3 breaks per TF, both kinds together.
- **FVG boxes:** the selected timeframe and the NEXT one up only (W: itself); the panel still lists all. BOS / CHoCH, pools, channels, sweeps stay >= selected TF; rings <= selected TF.
- Verified: 772 pytest, 223 vitest, tsc clean.

### v5.25.8 External audit fixes (approved by the user; `REJECTION_ONLY`, risk, zone, channel-detection, pattern and COUNTS rules unchanged; APP_VERSION stays 5.25.8)
- **Report hygiene:** `backtest/runner.data_label` writes the CSV file NAME only into `report.json`.
- **Sweep / pool consistency (M5-W1 only; M1 has no pools, so M1 shadow signals are unaffected):** a later equal high / low that the pool logic merges with the swept pivot
  (`sweeps._equal_groups`, the one grouping rule for both) is not a sweep. The pivot needs 3 bars to confirm, so such a sweep can show until then and then disappear (as the pool's SWEPT does).
- **Mode daily cap across restarts:** the open book, the last 50 resolved trades and `closed_ids` are written to `data/mode_state.json` (env `MODE_STATE_PATH`, "" = off) and restored on start,
  so the daily cap and the daily loss guard survive a restart. Never written on mock data; an unreadable file is kept as `.corrupt`. Never edit it by hand.
- **Channel ids:** every channel timeframe is in the id, `CH-<side>-<confirm TF>-<ts>-<channel TF>` (supersedes "H1 / H4 / D1 keep the old id").
- **Live ladder:** a CONFLICT read has `counts=False`.
- **UI:** Signals & health shows an "M1 backfill" line, and a "Marked levels" line when `GET /api/v1/levels` returns `error` (missing / malformed file or skipped rows; file name only, never the path).
- **Marked-level loader:** rows without a finite numeric price are dropped with a warning (a non-numeric price used to raise inside every engine pass).
- The mode engine's open-side rule was NOT changed to match F8.
- Tests: `backend/tests/test_audit_fixes_v5258.py`, `frontend/src/lib/audit_fixes_v5258.test.tsx`. Verified: 789 pytest, 228 vitest, tsc clean.

### v5.25.8 External audit, second batch (approved by the user; `REJECTION_ONLY`, the mode engine's open-side rule (audit M2), risk, zone, channel, pattern, sweep and COUNTS rules unchanged; APP_VERSION stays 5.25.8)
- The audit report's own text was not available for this batch: each item was taken from its one-line title and matched to the code. M7 was left open here and done afterwards (next section).
- **Snapshot guard (M10):** `store.isOlderSnapshot`: engine time decides, `seq` only breaks a tie (it restarts with the server).
- **Snapshot route (M11):** `/api/v1/snapshot` sets the current feed status on the parsed JSON (same overlay as `/snapshots`), no regex on the text.
- **Types (M12):** the frontend declares the fields the backend already sent (`zone_id`, `pattern_ref`, channel slopes / resolution, pending `touch_ts`, M1 stats, level rows in performance).
- **Old swept pools (M6, `detect_pools` only):** a pool older than the sweep lookback stays `SWEPT` while its sweep is active even with one close back beyond the level, and an earlier non-qualifying poke no longer hides a later sweep of it.
- **Git / packaging (M14-M20):** `.gitignore` `data/` was also ignoring the SOURCE package `backend/app/data/`; now `/data/` and `/backend/data/`. All `.env*` ignored except `.env.example` (so `.env.production.example` is not tracked).
  `setup_env.sh` passes the key to awk through the environment, never argv, and writes with `umask 077`. Test secrets are built at runtime. `backend/.dockerignore` extended.
  `backend/.env.example` lists every setting COMMENTED OUT (an empty `KEY=` would override the default); `SWEEP_*` are read from the process environment only, not from the file.
- **Patches:** make future ones with `python3 backend/scripts/make_patch.py <old> <new> <out>` (headers are only `a/<path>` `b/<path>`; apply with `patch -p1`). Old patch files are left as they are.
- Tests: `backend/tests/test_audit_batch2_v5258.py`, `frontend/src/lib/audit_batch2_v5258.test.tsx`. Verified: 804 pytest, 232 vitest, tsc clean.

- **Fresh clone / CI:** `zone_truth_bars/` and `backtest/report.json` are git-ignored, so the 4 tests that need them SKIP there (they run locally).

### v5.25.8 Audit M7: radar reason for an earlier day (approved by the user; display wording only, APP_VERSION stays 5.25.8)
- `tf_radar._last_signal`: a "not counted" row whose candle closed on another UTC day now says "from a previous UTC day — not counted today" (`PREVIOUS_DAY_REASON`) instead of the daily-cap wording.
  Counted, pattern-conflict, extra and blocked rows keep their own status and reason on any day; today's rows still say stale or "1 trade per UTC day already used". No signal, count or gate changed.
- Note: in the scan an earlier day's tradeable row is only left uncounted when that day's cap was already used; the neutral wording was the user's choice and does not state that.
- Tests: `backend/tests/test_radar_previous_day_v5258.py`, `frontend/src/lib/radar_previous_day_v5258.test.tsx`. Verified: 809 pytest, 233 vitest, tsc clean.

### v5.25.8 INSIDE channels show at any distance (approved by the user; display only, APP_VERSION stays 5.25.8)
- Requirement: if a channel formation exists, it must draw. Supersedes the v5.25.7 "INSIDE only within 1.5 x ATR of a line" filter (`INSIDE_NEAR_ATR` removed) on the chart AND in the Channels panel.
- The chart still draws only the selected timeframe and higher. UNCONFIRMED / EXPIRED / INVALIDATED stay hidden; BREAKOUT / PULLBACK_ENTRY unchanged. Channel detection, channel signals (SHADOW only), sweeps, pools, patterns, zones, risk and counts unchanged.
- Panel: section "Price inside a channel", each row shows "nearest line N.NN ATR away"; badge "N inside"; the footer no longer counts INSIDE channels as hidden. One INSIDE row per timeframe (the engine sends one).
- Chart lines still never change the price scale: a line far from price can be above or below the visible area until the chart is scaled.
- Drawing fix found while checking this: lightweight-charts returns x = 0 for a non-whole bar index, so a channel line ending between bars doubled back to the left edge. Channel lines now interpolate (`channelLines.barX`).
  Sweep / pool / FVG / BOS positions had the same bug: fixed in the next section.
- Tests: `frontend/src/lib/audit_channel_visibility_v5258.test.tsx` (older tests in 6 files that pinned the distance filter updated). Verified: 809 pytest, 238 vitest, tsc clean.

### v5.25.8 Off-bar overlay positions (display only, APP_VERSION stays 5.25.8)
- Every overlay position that can fall between two chart bars goes through `channelLines.barX` (`barPos` in `ZonesPrimitive`): FVG box start, BOS / CHoCH line ends and tag, pool line start, sweep line start and sweep marker.
  Never call `timeScale().logicalToCoordinate` with a fractional index: lightweight-charts 5 returns 0 (the left edge). Detection, colours, filters and scaling unchanged.
- Confirmed in a headless browser with one controlled off-bar mark of each type (the live data had none at the time). W1 sweeps on a D chart and M15 sweeps on a 5m chart put the marker between bars by construction.
- Tests: `frontend/src/lib/offbar_overlays_v5258.test.tsx` (runs the real renderer). Verified: 809 pytest, 244 vitest, tsc clean.

### v5.25.8 Channels panel: status row per timeframe (approved by the user; display only, APP_VERSION stays 5.25.8)
- The Channels panel ends with "By timeframe · status": one row each for M5 .. W1 (`channels.channelSummary`) with state (all six statuses or "none"), direction (rising / falling = sign of both line slopes, else mixed),
  touches (upper+lower) and nearest-line distance in ATR. Shown whatever the chart timeframe; omitted until the snapshot has `channels`.
- Status rows only: chart drawing, timeframe filter, the panel's other sections, detection, signals and gating are unchanged (the chart still draws INSIDE, BREAKOUT and PULLBACK_ENTRY, never UNCONFIRMED / EXPIRED / INVALIDATED).
- The "By timeframe" radar panel's channel state line was removed afterwards (next section).
- Tests: `frontend/src/lib/channel_summary_v5258.test.tsx`. Verified: 809 pytest, 248 vitest, tsc clean.

### v5.25.8 Early radar + unconfirmed preview (approved by the user; display only, APP_VERSION stays 5.25.8)
- **"Early radar" panel** (`lib/earlyRadar.ts`, `components/EarlyRadar.tsx`, open by default): M5 .. W1 whatever the chart timeframe. Items = FORMING chart patterns ("neckline watch": neckline + the detector's invalidation level) and
  UNCONFIRMED channels (both lines), each with direction, touch count and ATR distance from price. No W1 chart-pattern detection exists. Never a trade. The "Early watch" strip is unchanged.
- **UNCONFIRMED is not a 2-touch channel:** it has the normal 3+ touches per line and broke out before they were confirmed. No 2-touch forming channel stage exists; adding one is new detection: ask first.
- `patterns_by_tf` rows gained display fields `atr` (that timeframe's) and `invalidation` (double: outer peak; H&S: head).
- **Chart:** "Unconfirmed" switch, OFF by default, remembered per browser: faint dotted-dash UNCONFIRMED lines, chart timeframe and higher, drawn underneath; needs "Channels" on. Other channel styles and scaling unchanged.
- **By timeframe panel:** the channel state line is removed (Channels panel owns it); the channel shadow-signal line stays, labelled "shadow".
- Detection, signals, gating, patterns, risk unchanged. Tests: `backend/tests/test_early_radar_fields_v5258.py`, `frontend/src/lib/early_radar_v5258.test.tsx`. Verified: 812 pytest, 255 vitest, tsc clean.

### v5.25.8 Early radar: forming patterns (POTENTIAL stage) on M5-D1 (approved by the user; display only, APP_VERSION stays 5.25.8)
- The detector's existing `patterns.potential` stage (last leg still in progress) now also runs on every `PATTERN_TFS` timeframe (M5 .. D1; no W1) for the "Early radar":
  `StrategyEngine._potential_by_tf` -> `snapshot.potential_patterns` (`pattern_view.build_potential_rows`). Detection logic unchanged; the mode engine's own use of `potential` unchanged.
- Kept apart from `tf_patterns` / `gate_patterns` / `patterns_by_tf`: never a gate, a heads-up, a signal, a score or a COUNTS slot. A kind already FORMING / CONFIRMED on that timeframe is not repeated.
- UI stage "neckline watch · last leg forming" (distinct from "neckline watch" = FORMING), with direction, touches, neckline, invalidation (outer peak / head) and ATR distance.
- Known difference: the potential stage's neckline is the trough SWING price (wick), not the body edge of decision M1 that FORMING / CONFIRMED double tops / bottoms use, so it can move when the pattern becomes FORMING.
- Option 1 (2-touch forming channels) was only MEASURED (read-only script, not in the repo). NOT implemented: no 2-touch channel stage exists; adding one needs the user's decision.
- Tests: `backend/tests/test_potential_radar_v5258.py`, `frontend/src/lib/potential_radar_v5258.test.tsx`. Verified: 818 pytest, 259 vitest, tsc clean, vite build ok.

### v5.25.8 Engine speed (approved by the user; performance only, no rule change, APP_VERSION stays 5.25.8)
- **Cause of the once-a-minute spike:** the equal-high / low check (`_is_equal_pivot`) re-reads the whole history, and swings too old to be active still reached it; the sweep cache key includes the minute.
- **`detect_sweeps`** skips such swings (`sweeps._too_old`: further back than `lookback + confirm_bars + expiry` bars) when `include_inactive` is False. `_one`, the equal-pivot check, pool grouping, `detect_pools`
  (it calls `_one` directly) and the minute in the sweep cache key are unchanged. Do NOT drop the minute from that key: zone confluence follows the live price.
- **Pending levels** are cached per timeframe (`StrategyEngine._pending_for`) until that timeframe's closed bars differ (new or corrected bar; an H1 bar alone does not recompute the others). The 8 x ATR live-price filter runs every pass.
- **Speed test** `tests/test_engine_speed_v5258.py` on server-depth bars (`tests/speed_data.py`, generated): ordinary < 25 ms, new minute < 100 ms, new M5 bar < 190 ms, plus mutation checks. These are test limits; the panel's 50 ms warning line is unchanged.
- Measured on one snapshot of real bars (M3 Pro, medians, before -> after): ordinary 20.6 -> 3.5 ms, paced 40.8 -> 11.6, new minute 184.8 -> 23.2, new M5 bar 220.5 -> 58.5 (still above 50). Parity: 0 sweep / pool differences at 427 real cut points M5-W1
  and on generated / re-stamped M1; 600 engine passes with identical outputs. No real M1 bars were available.
- Shell note: `grep` is slow on this machine (shell wrapper): use `rg` or Python.
- Verified: 840 pytest, 260 vitest, tsc clean, vite build ok.

### v5.25.8 Early radar: every forming pattern, testing peak 2 / bottom 2, W1 (approved by the user; display only, APP_VERSION stays 5.25.8)
- **User requirement:** the app must surface every pattern, signal and scenario on every timeframe upfront, without being asked. Do not rely on the user to spot what is missing; verify completeness by replay.
- **`app/engine/radar_patterns.py` -> `snapshot.radar_patterns`** (W1 .. M5), read by nothing but the Early radar panel. `patterns.detect` / `potential` / `_potential_by_tf`, the gate, `patterns_by_tf` and `potential_patterns` are unchanged.
- Listed: every FORMING combination from `patterns.candidates`; `potential()` on all swings AND on the last two (its double-top check, which it skips after a head & shoulders); no kind is hidden by another. This was why a qualifying 15m Double Top was missing on 11-27 10:30-11:15 UTC.
- **Testing peak 2 / bottom 2** (scenario watch, not a detector result): live price within 0.5 x ATR of the nearest-in-price confirmed swing high (low), at most 80 bars old, with an opposite swing >= 1.0 x ATR away in between, no close beyond the level by more than 0.5 x ATR since,
  and the second extreme not yet confirmed. "Peak 2 so far" includes the live price (the forming bar). One per direction per timeframe; it replaces the potential row of the same first peak and is dropped once those swings are a forming pattern.
- **W1** exists only in this list (forming, potential, testing, and broken = "neckline broken · display only"); `PATTERN_TFS` is unchanged, so W1 never gates anything.
- Tests: `backend/tests/test_radar_patterns_v5258.py`, `frontend/src/lib/radar_patterns_v5258.test.tsx`. Verified: 861 pytest, 265 vitest, tsc clean, vite build ok.
- Re-verified 2026-11-28 on real bars: engine outputs identical to backup48 over 800 passes (all outputs except `radar_patterns`); replay of 401 cut points per timeframe M5..W1 found no qualifying pattern missing from the radar.

### v5.25.8 Closed-market bars are dropped (approved by the user; changes engine INPUTS, no rule or threshold changed, APP_VERSION stays 5.25.8)
- The provider sends flat bars while gold is closed (weekend, daily break). A bar lying ENTIRELY outside `is_market_open` (`market_hours.bar_in_closed_market`) is never stored: `CandleStore` (history seed, forming bar, live ticks; M1 .. D1, W1 is never fully closed)
  and the M1 backfill rows. Partly open bars (most D1, some H4) are kept. The mock feed that runs on weekends (`mock_ignore_market_hours`) is exempt. Holidays are not handled. Engine files are unchanged.
- History requests ask for `min(5000, 2 x bars + 600)` and keep the newest `bars` open-market ones (same 1 credit per call), so 5m is not empty after a weekend restart. H1 loads about 3450 (not 4999): one call caps at 5000, same calendar span of real bars.
  M5 .. H4 now reach further back in calendar time.
- The ledger and its old rows are untouched (32 rows from closed-market candles, 22 Nov, one in the COUNTS book: `SELL-M15-1795306500`). Whether to exclude them from stats is NOT decided.
- Replay (`data/xau_m5.csv`, 1273 hourly cuts, 09-07 .. 11-23): closed-candle level signals 163 -> 0 (3 counted -> 0); M5 ATR in the first hour after an open / break 1.94 -> 3.72. Signals on open-market candles change a lot: of 88 counted before and 93 after only 41 are the same. Not a performance result.
- Tests: `backend/tests/test_closed_market_bars_v5258.py` (10 fail with the filter off). Verified: 884 pytest, 265 vitest, tsc clean, vite build ok.

### v5.25.8 Closed-market ledger rows left out of stats (approved by the user; reporting only, APP_VERSION stays 5.25.8)
- Supersedes "whether to exclude them from stats is NOT decided". `/api/v1/performance` (journal source) drops every level-ledger / active row whose signal candle (`tf` bar closing at `opened_ts`) lay entirely in closed market
  (`perf.from_closed_market`) from `overall`, `shadow`, `summary`, `active` and the shadow audit list, and returns them in `closed_market` (total, COUNTS and shadow buckets, rows; ALL TIME, ignores `days`).
- The ledger file is never edited; the tracker's daily-cap reading is unchanged; the old `paper_trades.csv` journal is not filtered (0 of its rows are from closed hours).
- UI: "Closed-market rows" block in the Performance panel and a one-line note in Signals & health.
- On 2026-11-28: 32 rows excluded (1 COUNTS -1R, 31 shadow -31R). COUNTS 6 -> 5 (-6R -> -5R, 0 wins either way); closed shadow total +47R -> +78R. Excluding losers raises the shadow figures: not evidence of an edge.
- Tests: `backend/tests/test_closed_market_stats_v5258.py`, `frontend/src/lib/closed_market_rows_v5258.test.tsx`; `test_pin_paper_v524` moved its open trade off a Saturday. Verified: 887 pytest, 268 vitest, tsc clean, vite build ok.

### v5.25.8 Session check 2026-12-02 (no code or rule change; APP_VERSION stays 5.25.8)
- The closed-market ledger rows (32 from 22 Nov, incl. `SELL-M15-1795306500`) stay out of `overall` / `shadow` / `summary` / `active` and are reported in `closed_market` (total 32, COUNTS 1, shadow 31; `trades` list). Raw ledger files untouched. Already implemented above; re-verified against the live `/api/v1/performance`.
- Verified: 887 pytest, 268 vitest, tsc clean, vite build ok. Server restarted (live feed, `/readyz` ready, `/api/v1/status` LIVE, 0 tracebacks, 0 ERROR lines in the new log). Zscaler's tray app is running and the feed works with it.

### v5.25.9 No daily cap + pattern timestamps (approved by the user, 2026-12-02; APP_VERSION 5.25.9)
- **SUPERSEDES the "1 trade per UTC day" locked rule and every "1/day" mention above, as the DEFAULT.** `config.py`: `MAX_TRADES_PER_DAY` 0 (no cap) and `DAILY_CAP_MODE` "override", so `engine_runner` hands the engine cap 0, and
  the scan, the live ladder, the mode engine and the paper tracker (all already honoured 0) count EVERY setup that passes the quality gates. Not weakened: `REJECTION_ONLY`, zone confluence, RR >= 2 (structural), SL $10-$17 / Option A clamp,
  pattern-conflict demotion, stale / news ingest gate, closed-market bar filter, and the mode engine's daily-loss guard.
- **Cooldown kept (unchanged code):** one signal per level + side + UTC hour in the scan, one level per candle, ledger / tracker dedupe by id (the same candle never fires twice). With the cap gone this is the only repeat guard.
- **Restoring a cap:** env `DAILY_CAP_MODE=strict` (always 1) or `MAX_TRADES_PER_DAY=N` with `DAILY_CAP_MODE=override`. Shadow-only engines (channels, M1 sweeps) still never take a COUNTS slot: promoting them is a separate decision.
- **Status text:** `lib/capText.ts` `capLabel`: 0 / unknown -> "multi-signal · quality-gated"; N -> "N trade/day" (strip, live card, Performance, Signals summary). `levelSignals` "NO TRADE · 1 trade/day used" only appears when a cap is configured and used. Statistics from the days under the old cap are unchanged.
- **Pattern times (display only):** `swing_ts` (+ `break_ts`) added to `patterns_by_tf`, `potential_patterns` and `radar_patterns` rows; `lib/patternTimes.ts` renders "Confirmed 08:15 IST (18m ago)" (CONFIRMED = CLOSE of the breaking candle = `break_ts` + TF),
  "Forming since" (last swing), "Leg forming since" (POTENTIAL / TESTING = last confirmed swing), "Invalidated · last swing" (FALSE: the detector keeps no invalidation time). Times come from bars, never the render clock; only "ago" uses now. Shown in the Structure panel (incl. Show invalid),
  the docked pattern lines, the Patterns-by-timeframe card and the Early radar. Local clock, "IST" for Asia/Kolkata.
- Tests: `backend/tests/test_multi_signal_and_times_v5259.py`, `frontend/src/lib/pattern_times_v5259.test.tsx`, `multi_signal_v5259.test.tsx`; three older vitest cases that pinned "1 trade/day" were updated. Verified: 893 pytest, 278 vitest, tsc clean, vite build ok; live `/api/v1/performance` `daily_cap` 0.

### v5.25.9 Version bump + repository (approved by the user, 2026-12-02; no rule or behaviour change)
- `APP_VERSION` is 5.25.9 (`schemas.py`; `test_api.py` pins it). Older "v5.25.x" labels in comments, tests and this file are history and stay as written.
- **Git:** repository initialised on `main`, remote `origin` = `https://github.com/shubh9975/xau-signal.git` (PRIVATE). `.gitignore` ignores only heavy / temporary files: `__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `node_modules/`, `dist/`, `.venv/`, `venv/`, `*.log`, `*.zip`, `*.patch`, `.DS_Store`, `*.tsbuildinfo`, `*.tmp`, `*.corrupt`.
  **SUPERSEDES the old ignore of `.env*`, `data/` and `zone_truth_bars/`:** the `.env` files (with the Twelve Data key), the data / ledger folders and `backtest/report.json` are now TRACKED by the user's decision. The secrets rule still applies to this assistant: never print, log or show `.env` contents.
  The repository must stay private; if it ever becomes public, rotate the API key first. `backend/.dockerignore` still keeps `.env` and `data` out of Docker images. Hygiene test updated: `test_audit_batch2_v5258.py::test_gitignore_keeps_source_and_drops_secrets_and_generated_files`.
- Nothing is committed or pushed by the assistant: the user runs `git add` / `git commit` / `git push` after reviewing `git status`.
