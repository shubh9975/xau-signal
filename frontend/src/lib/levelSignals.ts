import type { LadderRow, LevelSignal, LiveSignal } from "./types";

/** v5.22: the single live signal (or null). */
export const liveSignal = (s: LiveSignal[] | undefined): LiveSignal | null => s?.[0] ?? null;

const hhmm = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** One ladder row in words, with the candle's wick / body percentages. */
export const ladderText = (r: LadderRow): string => {
  const tf = TF_NAME[r.tf] ?? r.tf;
  if (r.status === "WAITING") return `${tf}: waiting${r.next_close ? ` for close ${hhmm(r.next_close)}` : ""}`;
  const pct = `wick↑${r.upper_pct ?? 0}% body ${r.body_pct ?? 0}% wick↓${r.lower_pct ?? 0}%`;
  if (r.status === "NONE") return `${tf}: no direction (closed inside) · ${pct}`;
  const what = r.status === "PIN" ? `${r.side === "BUY" ? "buying" : "selling"} PIN` : `close ${r.side === "BUY" ? "above" : "below"}`;
  return `${tf}: ${r.side} ${what} · ${pct}`;
};

/** v5.22 display verdict. Only ACTIVE is shown as a BUY/SELL card with entry numbers. A disagreement between the
 *  timeframes (e.g. 5m SELL, 1h BUY) or a setup the locked risk rules refuse is NO TRADE, never an active card. */
export type LiveVerdict = "ACTIVE" | "EXTRA" | "DISAGREE" | "NO_TRADE" | "WAITING" | "ENDED";
export const liveVerdict = (s: LiveSignal): LiveVerdict => {
  if (s.state === "WAITING" || !s.side) return "WAITING";
  if (s.terminal || s.state === "SL_HIT" || s.state === "TP1_HIT") return "ENDED";   // v5.25.7 F7: SL / TP1 already touched: not a live trade
  const sides = new Set(s.ladder.filter((r) => r.side).map((r) => r.side));
  if (s.state === "CONFLICT" || s.conflict || sides.size > 1) return "DISAGREE";
  // v5.25.6: a CONFIRMED opposing pattern gates the read — NO TRADE, never an EXTRA card with levels, even
  // though the demoted row now carries extra/class "extra" like a scan row (v5.25.7 alignment).
  if (s.pattern_conflict) return "NO_TRADE";
  if (s.extra && s.rr_warning) return "EXTRA";   // v5.24: sub-2:1 -> shown with an RR badge, shadow-tracked, never COUNTS
  if (s.tradeable === false) return "NO_TRADE";
  if (s.counts === false) return "NO_TRADE";               // v5.23: max 1 trade per UTC day -> no second active card
  return "ACTIVE";
};

/** v5.23: why a confirmed live signal is NO TRADE (risk rules, the 1 trade/day cap, or staleness). */
export const liveBlockReason = (s: LiveSignal): string =>
  s.gate ? s.gate
    : s.tradeable === false ? (s.blocked ?? "Refused by the risk rules")
    : s.counts === false ? "Today's 1 trade is already used (max 1 trade per UTC day)" : "";

/** "5m SELL · 1h BUY": which timeframe read which way (for the disagreement line). */
export const ladderSides = (s: LiveSignal): string =>
  s.ladder.filter((r) => r.side).map((r) => `${TF_NAME[r.tf] ?? r.tf} ${r.side}`).join(" · ");

/** v5.25.7 F7: "SELL · SL HIT 3,679.00 · 14:35" / "BUY · TP1 HIT 3,690.00 · 14:35" (the confirmed signal's own levels, the hit bar's time). */
export const endedText = (s: LiveSignal): string => {
  const px = s.hit_price != null ? ` ${s.hit_price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "";
  return `${s.side} · ${s.hit === "TP1" || s.state === "TP1_HIT" ? "TP1" : "SL"} HIT${px}${s.hit_ts ? ` · ${hhmm(s.hit_ts)}` : ""}`;
};

export const liveHeadline = (s: LiveSignal): string => {
  const v = liveVerdict(s);
  if (v === "WAITING") {
    const w = s.waiting_for ? `${TF_NAME[s.waiting_for] ?? s.waiting_for} close${s.waiting_until ? ` at ${hhmm(s.waiting_until)}` : ""}` : "a confirming close";
    return `At zone, waiting for ${w}`;
  }
  if (v === "ENDED") return endedText(s);
  if (v === "DISAGREE") return "NO TRADE · timeframes disagree";
  if (v === "EXTRA") return `${s.side} · EXTRA (not counted) · ${s.conf_label}`;
  if (v === "NO_TRADE" && s.pattern_conflict) return "NO TRADE · pattern conflict";   // v5.25.6: an opposing CONFIRMED pattern
  if (v === "NO_TRADE" && s.gate) return "NO TRADE · stale confirmation";   // v5.25.7: the read aged out, the slot is not used
  if (v === "NO_TRADE") return s.tradeable !== false && s.counts === false ? "NO TRADE · 1 trade/day used" : "NO TRADE · risk rules";
  return `${s.side} · ${s.confidence}% ${s.conf_label}`;
};

/** v5.25.1: a CONFIRMED, tradeable live read whose UTC-day slot is already taken. The ledger files it in the SHADOW book
 *  (tradeable && !counts), never in COUNTS: "shadow only" is literal. */
export const capUsedConfirmed = (live: LiveSignal[] | undefined): boolean => {
  const s = liveSignal(live);
  return !!s && liveVerdict(s) === "NO_TRADE" && s.tradeable !== false && s.counts === false;
};
export const CAP_USED_BANNER = "Confirmation seen, no trade: daily cap used (shadow only)";

/** ONE definition of "at zone" for every panel: price inside the zone band, or within the touch buffer of it
 *  (0.15 × ATR, `zone_touch_pad_atr`). Outside that buffer the zone is "left" / "approaching". */
export const AT_ZONE_DEF = "At zone = price inside the zone band or within 0.15 × ATR of it";

/** Same wording for the history rows: Entry / SL / TP1 plus the RR warning when present. */
export const historyDetail = (s: LevelSignal): string => {
  const px = (n: number) => n.toFixed(2);
  const parts = [`Entry ${px(s.entry)} SL ${px(s.sl)} TP1 ${px(s.tp1)}`];
  if (s.rr_warning) parts.push(s.rr_warning);
  return parts.join(" · ");
};

export const liveZoneText = (s: LiveSignal): string =>
  s.zone_top === s.zone_bottom ? `marked ${s.zone_top.toFixed(3)}` : `${s.zone_bottom.toFixed(2)}–${s.zone_top.toFixed(2)}`;

export const TF_NAME: Record<string, string> = { M5: "5m", M15: "15m", M30: "30m", H1: "1h", H4: "4h", D1: "D", W1: "W" };

/** Confirmed signals worth alerting on: the engine only sees CLOSED candles, and only the one that counts toward the
 *  UTC day's single trade is an alert. Others stay visible (dimmed) as extra confirmations. */
export const alertSignals = (s: LevelSignal[] | undefined): LevelSignal[] => (s ?? []).filter((x) => x.counts);

/** v5.20: EVERY confirmed signal, newest first. Nothing is hidden behind the 1 trade/day rule; `signalStatus` says
 *  which one is the counting trade and which are extra / no-trade. */
export const allSignals = (s: LevelSignal[] | undefined): LevelSignal[] =>
  [...(s ?? [])].sort((a, b) => b.close_ts - a.close_ts || b.strength - a.strength);

export type SignalStatus = "COUNTING" | "EXTRA" | "NO_TRADE";
export const signalStatus = (s: LevelSignal): SignalStatus =>
  s.extra && s.rr_warning ? "EXTRA" : s.tradeable === false ? "NO_TRADE" : s.counts ? "COUNTING" : "EXTRA";

/** Long status sentence (not shown in the UI today, kept + tested). Sub-2:1 extras name their RR warning; a tradeable
 *  signal that is only `extra` because the daily slot is taken says so. */
export const statusText = (s: LevelSignal): string => {
  const st = signalStatus(s);
  if (st === "COUNTING") return "COUNTING TRADE";
  if (st === "EXTRA") return s.rr_warning ? `EXTRA (not counted, shadow-tracked): ${s.rr_warning}` : "EXTRA (1 trade/day already used, shadow-tracked)";
  return `NO TRADE: ${s.blocked ?? "risk rules"}`;
};

export const statusShort = (s: LevelSignal): string =>
  ({ COUNTING: "COUNTS", EXTRA: "extra", NO_TRADE: "no trade" })[signalStatus(s)];

export const zoneText = (s: LevelSignal): string =>
  s.zone_top === s.zone_bottom ? `marked ${s.zone_top.toFixed(3)}` : `${s.zone_bottom.toFixed(2)}–${s.zone_top.toFixed(2)} ${TF_NAME[s.zone_tf] ?? s.zone_tf}`;

export const strengthText = (s: LevelSignal): string =>
  s.strength >= 4 ? "strongest (1h)" : s.strength === 3 ? "strong (30m)" : "faster signal";

export const kindText = (s: LevelSignal): string => (s.kind === "REJECTION_CLOSE" ? "pin (wick ≥50%)" : "body / close");

export const candleTime = (s: LevelSignal): string => {
  const d = new Date(s.ts * 1000);
  return `${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")} ${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")} UTC`;
};

/** Same candle in the viewer's own clock (e.g. IST), as TradingView shows it. */
export const candleLocal = (s: LevelSignal): string =>
  new Date(s.ts * 1000).toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
