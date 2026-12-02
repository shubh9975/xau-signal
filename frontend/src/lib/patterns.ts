import type { Pattern } from "./types";

export const PATTERN_NAME: Record<Pattern["type"], string> = {
  DOUBLE_TOP: "Double top", DOUBLE_BOTTOM: "Double bottom", HEAD_SHOULDERS: "Head & shoulders",
  INV_HEAD_SHOULDERS: "Inverse head & shoulders",
};

/** One canonical lifecycle label per pattern, never two at once.
 *  FORMING = no closed candle beyond the neckline yet (POTENTIAL = last leg still in progress).
 *  CONFIRMED = a closed candle broke and closed beyond the neckline. FALSE = price broke the
 *  structure / invalidation level before confirming. A pattern is never "confirmed" while forming. */
export type PatternLifecycle = "FORMING" | "CONFIRMED" | "FALSE";
export const lifecycleLabel = (p: Pattern): PatternLifecycle =>
  p.status === "CONFIRMED" ? "CONFIRMED" : p.status === "FALSE" ? "FALSE" : "FORMING";

/** Confirmed = a candle CLOSED beyond the neckline and the break is not stale (the backend drops stale ones).
 *  Only confirmed patterns are alerts; forming ones live in the Structure & Patterns panel only.
 *  FALSE patterns are never alerts either — they are shown as invalidated. */
export const isConfirmed = (p: Pattern) => p.status === "CONFIRMED";

/** One state per pattern, never two at once. */
export function patternState(p: Pattern): string {
  if (p.status === "FALSE") return `invalidated: ${p.note || "price broke the structure before confirming"}`;
  if (!isConfirmed(p)) return p.needs_close ? `forming — needs ${p.needs_close}` : "forming";
  switch (p.entry_state) {
    case "ENTRY_CONFIRMED": return "neckline pullback: entry confirmed (5m + 15m closed beyond)";
    case "AT_NECKLINE": return "neckline broken: price back at the neckline";
    default: return "neckline broken: waiting for the pullback";
  }
}

/** Pop-up state wording (top-right of the chart). Entry is only "ready" after the neckline pullback is confirmed. */
export function popupState(p: Pattern): string {
  if (p.status === "FALSE") return "Invalidated";
  if (!isConfirmed(p)) return "Forming";
  switch (p.entry_state) {
    case "ENTRY_CONFIRMED": return "Pullback at Neckline — Entry Ready";
    case "AT_NECKLINE": return "Pullback at Neckline — Awaiting 5m + 15m closes";
    default: return "Neckline Broken — Awaiting Pullback";
  }
}
export const popupBias = (p: Pattern) => (p.direction === "BUY" ? "Bullish (BUY)" : "Bearish (SELL)");

/** v5.25: FALSE / invalidated patterns are hidden from the live view by default (never deleted): only FORMING and
 *  CONFIRMED (and the ACTIVE entry states of a confirmed one) show. `showInvalid` brings them back. */
export const visiblePatterns = (patterns: Pattern[] | undefined, showInvalid = false): Pattern[] =>
  (patterns ?? []).filter((p) => showInvalid || p.status !== "FALSE");
export const invalidCount = (patterns: Pattern[] | undefined): number => (patterns ?? []).filter((p) => p.status === "FALSE").length;
