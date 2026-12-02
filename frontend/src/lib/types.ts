// Mirrors backend/app/models/schemas.py exactly. Regenerate check:
//   cd backend && python -m scripts.export_openapi ../frontend/openapi.json
export type DataStatus = "STARTING" | "LIVE" | "DEGRADED" | "STALE" | "MARKET_CLOSED" | "NOT_CONFIGURED";
export type ModeName = "scalp" | "intraday" | "swing";
export type TF = "M1" | "M5" | "M15" | "M30" | "H1" | "H4" | "D1" | "W1";
export type ChartTF = Exclude<TF, "M1">;
export type Side = "BUY" | "SELL";

export interface Price {
  mid: number;
  bid: number | null;
  ask: number | null;
  ts: number | null;
  source: string | null;
}

export interface Bias {
  direction: "BULLISH" | "BEARISH" | "NEUTRAL";
  confidence: number;
  calibrated: boolean;
  structure: "UP" | "DOWN" | "RANGE";
  structure_tf: TF;
}

export interface Entry {
  type: "TRIGGER_CLOSE";
  price: number;
  limit_alt: number;
}

export interface CrossTFCheck {
  tf: TF;
  ok: boolean;
  checked: boolean;
  note: string;
}

export interface Confirmation {
  kind: "REJECTION_CLOSE" | "ENGULFING" | "NECKLINE_RETEST" | "FULL_CANDLE";
  rejection_ts: number | null;
  rejection_wick_pct: number;
  strong_wick: boolean;
  confirm_ts: number;
  confirm_close: number;
  confirm_tf: TF;
  cross_tf: CrossTFCheck[];
  /** ENGULFING only: engulfing candle body and its 50% level (limit entry) */
  engulf_top?: number | null;
  engulf_bottom?: number | null;
  engulf_mid?: number | null;
}

export type SetupState =
  | "NO_SETUP"
  | "APPROACHING_ZONE"
  | "AT_ZONE_AWAITING_CONFIRMATION"
  | "REJECTION_SEEN"
  | "ACTIVE"
  | "TP1_HIT"
  | "TP2_HIT"
  | "STOPPED"
  | "INVALIDATED";

export interface Setup {
  state: SetupState;
  side: Side | null;
  entry: Entry | null;
  sl: number | null;
  tp1: number | null;
  tp2: number | null;
  rr_tp1: number | null;
  rr_tp2: number | null;
  tp_projected: boolean;
  sl_note: string | null;
  size_oz?: number | null;
  trigger_tf: TF;
  trigger_kind: "REJECTION_CLOSE" | "ENGULFING" | "NECKLINE_RETEST" | "FULL_CANDLE" | null;
  trigger_ts: number | null;
  confirmation: Confirmation | null;
  zone_id: string | null;
  rules_fired: string[];
  why: string;
  reject_reason: string | null;
}

export interface TouchOut {
  n: number;
  ts: number;
  price: number;
  from_side: "above" | "below";
  poke: boolean;
}

export type ZoneState = "FORMING" | "VALID" | "BROKEN" | "RETESTED" | "RETIRED";
export type ZoneRole = "SUPPORT" | "RESISTANCE" | "IN_ZONE";

/** v5.25 liquidity sweep (context only: never creates a trade / COUNTS slot). Every active sweep of each type, newest first. */
export interface Sweep {
  id: string; kind: "liquidity_sweep"; type: "bearish" | "bullish"; tf: string; bias: "BUY" | "SELL"; side_liquidity: string;
  level: number; pivot_ts: number; sweep_ts: number; confirm_ts: number; confirm_close_ts: number; extreme: number;
  penetration: number; penetration_atr: number; tolerance: number; bars_to_confirm: number; age_bars: number;
  expires_in_bars: number; valid_until_ts?: number; status: "active" | "expired" | "invalidated"; role: "context"; counts: false; creates_trade: false;
  zone_id: string | null; zone_tf: string | null; zone_top: number | null; zone_bottom: number | null;
  marked_level: number | null; confluence: boolean; note: string;
}

/** v5.25.7 resting (un-swept) liquidity pool: a significant swing high (buy-side) / low (sell-side). Context only: never a trade / COUNTS slot. */
export interface LiquidityPool {
  id: string; kind: "liquidity_pool"; tf: string; type: "high" | "low"; side_liquidity: string; level: number; pivot_ts: number; touches: number;
  status: "RESTING" | "SWEPT"; sweep_id: string | null; swept_ts: number | null; age_bars: number; distance: number;
  liquidity?: "external" | "internal";   // v5.25.8: the recent range extreme, or inside the range
  role: "context"; counts: false; creates_trade: false;
}

export interface Fvg {
  id: string; kind: "fvg"; tf: string; direction: "bullish" | "bearish"; top: number; bottom: number; start_ts: number; mid_ts: number; confirm_ts: number;
  status: "open" | "filled"; filled_ts: number | null; filled_pct: number; distance: number; role: "context"; counts: false; creates_trade: false;
}
export interface Bos {
  id: string; kind: "bos" | "choch"; tf: string; direction: "bullish" | "bearish"; level: number; swing_ts: number; break_ts: number; break_close_ts: number;
  close: number; age_bars: number; role: "context"; counts: false; creates_trade: false;
}

export interface SrLevel { tf: string; kind: "SUPPORT" | "RESISTANCE"; price: number }

/** The confirmed opposing chart pattern behind a pattern-conflict demotion. */
export interface PatternRef { type: string; tf: string; neckline: number }

/** v5.19: a zone / marked level + a CLOSED confirming candle (paper). `counts` = the signal that uses the UTC day's one trade. */
export interface LevelSignal {
  id: string; side: "BUY" | "SELL"; source: "ZONE" | "MARKED";
  zone_top: number; zone_bottom: number; zone_tf: string;
  tf: string; ts: number; close_ts: number; h: number; l: number;
  kind: "REJECTION_CLOSE" | "FULL_CANDLE"; strength: number;
  zone_id?: string;
  pattern_ref?: PatternRef;   // set with pattern_conflict
  entry: number; sl: number; tp1: number; tp2: number; rr1: number; rr2: number; note: string; counts: boolean;
  sweep_context?: { id: string; level: number; type: "bearish" | "bullish" };   // v5.25 additive: a same-TF sweep led to this pin
  /** v5.20: false = the candle confirmed but the locked risk rules refuse the trade (`blocked` says why). */
  tradeable?: boolean; blocked?: string | null;
  o?: number; c?: number;
  /** v5.24 risk metadata: $ risk, the structural stop before clamping, RR badge for sub-2:1 (`extra`), trigger type. */
  trigger_type?: "Zone" | "Pin-Candle" | "MTF" | "sweep"; risk_usd?: number; sl_structural_usd?: number | null; rr_structural?: number | null; sl_clamped?: boolean;
  rr_warning?: string | null; extra?: boolean; class?: "counts" | "extra" | "no_trade"; daily_cap?: number;
  /** v5.25.6: set when a CONFIRMED opposing chart pattern demoted this signal (shadow / not a live BUY or SELL). */
  pattern_conflict?: string | null;
  /** v5.25.7: set when a stale confirmation never takes the day's slot (staleness reason, not the cap text). */
  gate?: string | null;
}

/** v5.22: one row of the live ladder: the latest closed candle of that timeframe at the area during this visit. */
export interface LadderRow {
  tf: string; status: "PIN" | "CLOSE" | "NONE" | "WAITING"; side: "BUY" | "SELL" | null; kind: string | null;
  ts: number | null; next_close: number | null;
  upper_pct?: number; body_pct?: number; lower_pct?: number; close?: number; green?: boolean;
}

/** v5.22: the ONE live signal at the area the market is visiting (5m -> 15m -> 30m -> 1h ladder). */
export interface LiveSignal {
  id: string; area_id: string; zone_top: number; zone_bottom: number; zone_tf: string; source: "ZONE" | "MARKED";
  members: { source: string; tf: string; top: number; bottom: number }[];
  first_touch_ts: number; last_touch_ts: number; at_zone_now: boolean; ladder: LadderRow[]; conflict: boolean;
  state: "CONFIRMED" | "CONFLICT" | "WAITING" | "SL_HIT" | "TP1_HIT"; side: "BUY" | "SELL" | null; confidence: number;
  conf_label: "HIGH" | "MEDIUM" | "LOW" | "NONE"; waiting_for?: string | null; waiting_until?: number | null;
  tf?: string; ts?: number; close_ts?: number; h?: number; l?: number; kind?: string;
  entry?: number; sl?: number; tp1?: number; tp2?: number; rr1?: number; rr2?: number;
  tradeable?: boolean; blocked?: string | null; counts?: boolean;
  pattern_ref?: PatternRef;
  /** v5.24 risk metadata: $ risk, the structural stop before clamping, RR badge for sub-2:1 (`extra`), trigger type. */
  trigger_type?: "Zone" | "Pin-Candle" | "MTF" | "sweep"; risk_usd?: number; sl_structural_usd?: number | null; rr_structural?: number | null; sl_clamped?: boolean;
  rr_warning?: string | null; extra?: boolean; class?: "counts" | "extra" | "no_trade"; daily_cap?: number;
  /** v5.25.6: set when a CONFIRMED opposing chart pattern demoted this signal (shadow / not a live BUY or SELL). */
  pattern_conflict?: string | null;
  /** v5.25.7: set when a stale confirmation never takes the day's slot (staleness reason, not the cap text). */
  gate?: string | null;
  /** v5.25.7 F7: a confirmed signal whose SL or TP1 has since been touched stays on the card as a terminal row (display only, never counts). */
  terminal?: boolean; hit?: "SL" | "TP1"; hit_ts?: number; hit_price?: number;
}

/** v5.25.6 one detected pattern for the PATTERNS BY TIMEFRAME panel (display only). distance_to_neckline = price - neckline. */
export interface TfPattern {
  atr?: number;                    // reference ATR of the pattern's timeframe (display)
  invalidation?: number | null;    // detector's invalidation level (display)
  tf: string; type: string; name: string; bias: "BEARISH" | "BULLISH"; status: "FORMING" | "CONFIRMED"; neckline: number;
  extremes: Record<string, number>; distance_to_neckline: number;
  near_zone: { id: string; tf: string; role: string; bottom: number; top: number; distance: number } | null;
  gating_active: boolean; gating_signals?: number; needs_close?: string; at_neckline?: boolean; break_ts?: number | null; note?: string;
  swing_ts?: number[];             // v5.25.9: bar times of the swings (display)
}
export type TfPatterns = Record<string, TfPattern[]>;

/** Early radar only: a pattern whose LAST leg is still in progress (detector stage POTENTIAL). Display only, never gates. */
export interface PotentialPattern {
  tf: string; type: string; name: string; bias: "BEARISH" | "BULLISH"; status: "POTENTIAL"; neckline: number; invalidation: number | null;
  atr: number; extremes: Record<string, number>; needs_close: string; swing_ts?: number[];
}
export type PotentialPatterns = Record<string, PotentialPattern[]>;

/** Early radar only: EVERY forming / potential / testing chart pattern, M5..W1 (CONFIRMED rows on W1 only). Display only, never gates. */
export interface EarlyPattern {
  tf: string; type: string; name: string; bias: "BEARISH" | "BULLISH"; stage: "TESTING" | "FORMING" | "POTENTIAL" | "CONFIRMED";
  neckline: number; invalidation: number | null; atr: number; extremes: Record<string, number>; swing_ts: number[]; break_ts?: number | null; needs_close: string;
  peak_zone?: number[];                                                  // TESTING only: [low, high] of peak 1 and the peak 2 so far
}
export type EarlyPatterns = Record<string, EarlyPattern[]>;

/** v5.25.7 channel (parallel trendlines) on M5 / M15 / M30 / H1 / H4 / D1 / W1. Display + SHADOW signals only: never COUNTS, never the 1/day slot. */
export type ChannelStatus = "INSIDE" | "UNCONFIRMED" | "BREAKOUT" | "PULLBACK_ENTRY" | "INVALIDATED" | "EXPIRED";
export interface ChannelLine {
  slope_per_bar: number; anchor_ts: number; intercept: number; value_last_bar: number; value_now: number;
  points?: { ts: number; price: number }[];   // display anchors: first bar, last bar, both sides of every time gap (straight in time)
  touches: { ts: number; price: number }[];
}
export interface ChannelBreakout {
  direction: "BULLISH" | "BEARISH"; side: "BUY" | "SELL"; trendline: "upper" | "lower"; close: number; line_value: number;
  ts: number; close_ts: number; invalidated_ts: number | null;
}
export interface Channel {
  id: string; tf: string; upper: ChannelLine; lower: ChannelLine; width: number; width_drift: number; touches: number;
  start_ts: number; end_ts: number; status: ChannelStatus; breakout: ChannelBreakout | null;
  last_bar_ts?: number; now_ts?: number;
  atr?: number; expiry_bars?: number; bars_since_breakout?: number | null; expiry_bars_left?: number | null; signal_id?: string;
  relaxed?: boolean;   // 5m fallback channel (2 touches per line allowed)
}
export interface ChannelSignal extends Omit<LevelSignal, "trigger_type" | "source" | "kind" | "class"> {
  source: "CHANNEL"; kind: string; trigger_type: "channel_breakout"; shadow_only: true; counts: false; class: "extra";
  /** v5.25.7: true when TP1 is the projected 2.0R target because no opposing zone exists (not a real zone target). */
  tp1_projected?: boolean;
  /** v5.25.7 (decision #15): a confirm that happened BEFORE the channel later closed back inside / ran out its 12 bars, backfilled into the shadow log. */
  backfill?: "pre_invalidation" | "pre_expiry" | null;
  channel: { tf: string; direction: "BULLISH" | "BEARISH"; trendline: "upper" | "lower"; line_at_entry: number; breakout_close: number;
    breakout_ts: number; breakout_line: number; width: number; measured_move: number; upper_touches: number; lower_touches: number;
    upper_slope?: number; lower_slope?: number; resolution?: ChannelStatus };
}

export interface Zone {
  id: string;
  tf: TF;
  role: ZoneRole;
  state: ZoneState;
  top: number;
  bottom: number;
  mid: number;
  touches: number;
  touch_ts: number[];
  touch_list: TouchOut[];
  live_touch?: TouchOut | null; // price is testing the zone now; n = the touch it will become
  pokes: number;
  breaks: number;
  flipped: boolean;
  born?: "SUPPORT" | "RESISTANCE";
  nest_depth: number;
  parent_id: string | null;
  strength: number;
  first_touch_ts: number;
  style: "solid" | "dashed";
}

export interface Pattern {
  type: "DOUBLE_TOP" | "DOUBLE_BOTTOM" | "HEAD_SHOULDERS" | "INV_HEAD_SHOULDERS";
  tf: TF;
  direction: Side;
  status: "POTENTIAL" | "FORMING" | "CONFIRMED" | "FALSE";   // CONFIRMED = a closed candle broke the neckline; FALSE = invalidated before confirming
  neckline: number;
  key_prices: Record<string, number>;
  pivot_ts: number[];
  at_zone: string | null;
  entry_state?: "FORMING" | "WAIT_PULLBACK" | "AT_NECKLINE" | "ENTRY_CONFIRMED";
  m5_ok?: boolean;
  m15_ok?: boolean;
  note?: string;
  break_ts?: number | null;   // open time of the candle that closed beyond the neckline
  needs_close?: string;       // FORMING/POTENTIAL only: exact closed-candle close still needed to confirm
}

export interface CandleRead {
  tf: TF;
  ts: number;
  buy_pct: number;
  sell_pct: number;
  upper_pct: number;
  body_pct: number;
  lower_pct: number;
  control: "BUY" | "SELL" | "NEUTRAL";
}

export interface NewsEvent {
  ts: number;
  title: string;
  impact: "HIGH" | "MEDIUM" | "LOW";
  currency: string;
  estimate: string | null;
  previous: string | null;
  actual: string | null;
}

export interface NewsRisk {
  level: "HIGH" | "MEDIUM" | "NONE";
  event: string | null;
  event_ts: number | null;
  in_minutes: number | null;
  entries_blocked: boolean;
}

export interface Context {
  sessions: ("ASIAN" | "LONDON" | "NEW_YORK")[];
  market_open: boolean;
  news_risk: NewsRisk;
  upcoming: NewsEvent[];
  news_source: string | null;
}

export interface PollInfo { forming: boolean; every_s: number; last_ms: number | null; last_kind: string | null; calls: number }
export interface FeedStatus {
  poll?: PollInfo | null; // basic plan: REST polling of the forming candle (never a WebSocket)
  status: DataStatus;
  source: string | null;
  last_tick_ts: number | null;
  age_s: number | null;
  is_mock: boolean;
  reconnects: number;
  rejected_ticks: number;
  message: string;
  streaming?: boolean;
  signals_blocked?: string | null;
  credits?: { used: number; budget: number } | null;   // Twelve Data calls today (UTC) vs daily budget
  bar_mode?: boolean;
  demo_reason?: string | null;
  app_version?: string;
  m1_backfill?: M1BackfillStats | null;                // on-demand M1 fetches (null = not on Twelve Data / switched off)
}
export interface M1BackfillStats {
  calls: number; bars_fetched: number; last_bars: number; errors: number; skipped_low_credits: number; skipped_not_at_zone: number;
  last_fetch_ts: number | null;
  newest_age_s?: number | null; atr?: number | null; credits_before?: number | null;
}

export interface SignalSnapshot {
  v: 1;
  seq: number;
  mode: ModeName;
  generated_at: number;
  price: Price;
  data_status: DataStatus;
  is_mock: boolean;
  bias: Bias;
  setup: Setup;
  zones: Zone[];
  level_signals?: LevelSignal[];   // zone/marked-level + closed-candle confirmations (history, testing)
  live_signals?: LiveSignal[];     // v5.22: the ONE live signal (ladder)
  liquidity_pools?: LiquidityPool[];   // v5.25.7 resting liquidity per timeframe (context only)
  fvgs?: Fvg[];   // v5.25.8 fair value gaps (context only)
  bos?: Bos[];    // v5.25.8 breaks of structure (context only)
  sweeps?: Sweep[];    // v5.25 liquidity sweeps on every timeframe (context only)
  channels?: Channel[];               // v5.25.7 parallel-trendline channels M5..W1 (display)
  channel_signals?: ChannelSignal[];  // v5.25.7 channel breakout-pullback signals: SHADOW ONLY, never COUNTS
  potential_patterns?: PotentialPatterns;   // early radar: last leg still forming, M5..D1 (display only)
  radar_patterns?: EarlyPatterns;   // early radar: every forming / testing pattern M5..W1 (display only)
  patterns_by_tf?: TfPatterns;   // v5.25.6: every FORMING / CONFIRMED pattern on D1..M5 (display only)
  tf_coverage?: { signals?: string[]; channels?: string[]; patterns?: string[] };   // v5.25.8 display only
  tf_radar?: TfRadar;   // v5.25.8 display only (backend engine/tf_radar.py)
  tf_sr?: SrLevel[];   // display-only swing SR fallback (never a zone)
  tf_zones?: Zone[];   // v5.18 ladder: per timeframe 5m..W nearest zone above/below/inside (display only)
  pending_levels?: { tf: string; kind: "SUPPORT" | "RESISTANCE"; bottom: number; top: number; touches: number; touch_ts?: number[] }[];
  refined_zone_id: string | null;
  patterns: Pattern[];
  candle_read: CandleRead | null;
  context: Context;
  engine_ms: Record<string, number>;
  disclaimer: string;
}

export interface Candle {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
  closed: boolean;
}

export interface Snapshots {
  snapshots: Partial<Record<ModeName, SignalSnapshot>>;
  feed: FeedStatus;
}

export interface SignalAlert {
  id: string;
  event: "NEW" | "UPDATE";
  status: "ACTIVE" | "TP1_HIT" | "TP2_HIT" | "STOPPED" | "INVALIDATED";
  mode: ModeName;
  side: Side;
  kind: "REJECTION_CLOSE" | "ENGULFING" | "NECKLINE_RETEST" | "FULL_CANDLE";
  tf: TF;
  entry: number;
  sl: number;
  tp1: number;
  tp2: number;
  rr_tp1: number;
  confidence: number;
  zone_tf: TF;
  zone_bottom: number;
  zone_top: number;
  zone_touch_n: number;
  label?: string;           // "Neckline pullback retest" | "3rd touch of H1 zone"
  rejection_ts: number | null;
  rejection_wick_pct: number;
  confirm_ts: number;
  why: string;
  created_at: number;
  latency_ms: number;
  test?: boolean; // dev test alert
}

// ---- WebSocket envelopes ------------------------------------------------
export interface TickMsg {
  mid: number;
  bid: number | null;
  ask: number | null;
  ts: number;
  rx?: number | null; // wall-clock time this poll was received (ts of a polled tick sits inside its bar)
  source: string;
}
export interface CandleMsg {
  tf: TF;
  closed: Candle | null;
  forming: Candle | null;
}
export type WsMessage =
  | { type: "tick"; seq: number; ts: number; data: TickMsg }
  | { type: "candle"; seq: number; ts: number; data: CandleMsg }
  | { type: "snapshot"; seq: number; ts: number; data: SignalSnapshot }
  | { type: "feed_status"; seq: number; ts: number; data: FeedStatus }
  | { type: "heartbeat"; seq: number; ts: number; data: { ready: boolean } }
  | { type: "signal"; seq: number; ts: number; data: SignalAlert }
  | { type: "auth_ok"; seq: number; ts: number; data: { sub: string; exp: number; plan: string | null } }
  | { type: "pong"; seq: number; ts: number; data: Record<string, never> };

export const CHART_TFS: ChartTF[] = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"];
export const MODES: ModeName[] = ["scalp", "intraday", "swing"];
export const MODE_LABEL: Record<ModeName, string> = { scalp: "Scalping", intraday: "Intraday", swing: "Swing" };
export const MODE_EXEC_TF: Record<ModeName, ChartTF> = { scalp: "M5", intraday: "M15", swing: "H1" };

/** v5.25.8 per-timeframe structure radar (display only). `early` rows are structure moves, never trade signals. */
export type RadarSignalState = "NOT_RUN" | "NO_READ" | "WAITING" | "NOT_CONFIRMED" | "AGREES" | "OPPOSES" | "ACTIVE" | "EXTRA" | "DISAGREE" | "NO_TRADE" | "ENDED";
export interface RadarPattern { name: string; bias: "BULLISH" | "BEARISH"; status: "FORMING" | "CONFIRMED"; neckline: number; at_neckline: boolean;
  break_ts: number | null; gating_active: boolean; gating_signals: number; needs_close: string | null }
export interface RadarRow {
  tf: string;
  signal: { run: boolean; state: RadarSignalState; side: "BUY" | "SELL" | null; reason: string; detail: string | null; next_close: number | null;
    last: { side: "BUY" | "SELL"; close_ts: number; status: string; reason: string | null } | null };
  patterns: { run: boolean; rows: RadarPattern[] };
  channel: { state: "NONE" | ChannelStatus; direction: "BULLISH" | "BEARISH" | null; line: number | null; distance: number | null; at_line: boolean;
    upper: number | null; lower: number | null; bars_since_breakout: number | null; expiry_bars_left: number | null;
    signal: { side: "BUY" | "SELL"; close_ts: number; tradeable: boolean; reason: string | null; backfill: string | null } | null };
  broken_zone: { direction: "UP" | "DOWN"; bottom: number; top: number; retested: boolean; at_now: boolean; distance: number; context_only: boolean } | null;
}
export interface RadarEarly { tf: string; kind: "breakout" | "pullback" | "retest" | "forming"; what: string; direction: "UP" | "DOWN" | null }
export interface TfRadar {
  trade?: { state: RadarSignalState; tf: string | null; side: "BUY" | "SELL" | null; reason: string; detail: string | null; waiting_for: string | null; waiting_until: number | null };
  early?: RadarEarly[];
  rows?: RadarRow[];
}
