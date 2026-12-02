import { money } from "./channels";
import { TF_NAME } from "./levelSignals";
import type { RadarEarly, RadarRow, RadarSignalState, TfRadar } from "./types";

/** v5.25.8 text for the per-timeframe radar (display only; every fact comes from the backend's snapshot.tf_radar). */
export const tfLabel = (tf: string | null | undefined): string => (tf ? TF_NAME[tf] ?? tf : "");
export const clock = (ts: number | null | undefined): string => {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

export const STATE_TEXT: Record<RadarSignalState, string> = {
  NOT_RUN: "not run", NO_READ: "no read", WAITING: "waiting", NOT_CONFIRMED: "not confirmed", AGREES: "agrees", OPPOSES: "opposes",
  ACTIVE: "ACTIVE", EXTRA: "EXTRA", DISAGREE: "NO TRADE", NO_TRADE: "NO TRADE", ENDED: "ended",
};
export const stateTone = (s: RadarSignalState, side: string | null): string =>
  s === "ACTIVE" ? (side === "SELL" ? "text-bear" : "text-bull")
    : s === "NO_TRADE" || s === "DISAGREE" || s === "EXTRA" ? "text-gold"
      : s === "NOT_RUN" || s === "NO_READ" ? "text-dim" : "text-sub";

export const arrow = (d: string | null | undefined): string => (d === "UP" || d === "BULLISH" ? "↑" : d === "DOWN" || d === "BEARISH" ? "↓" : "");

export const channelSignalText = (c: RadarRow["channel"]): string =>
  c.signal ? `shadow ${c.signal.side} ${clock(c.signal.close_ts)}${c.signal.tradeable ? "" : ` · not tradeable${c.signal.reason ? `: ${c.signal.reason}` : ""}`} · never counts` : "";

export const patternText = (p: RadarRow["patterns"]["rows"][number]): string =>
  `${p.name} ${p.bias === "BEARISH" ? "▼" : "▲"} ${p.status === "CONFIRMED" ? "CONFIRMED" : "forming"} · neckline ${money(p.neckline)}`
  + (p.status === "CONFIRMED" && p.at_neckline ? " · price back at it" : "")
  + (p.status === "FORMING" && p.needs_close ? ` · needs ${p.needs_close}` : "")
  + (p.gating_active ? " · blocking a setup" : "");

export const zoneBreakText = (z: NonNullable<RadarRow["broken_zone"]>): string =>
  `zone ${money(z.bottom)}–${money(z.top)} broken ${arrow(z.direction)} · ${z.at_now ? "price retesting now" : `${z.retested ? "retested" : "not retested yet"} · $${money(z.distance)} away`}${z.context_only ? " · context only" : ""}`;

export const lastText = (l: NonNullable<RadarRow["signal"]["last"]>): string =>
  `last ${l.side} ${clock(l.close_ts)}: ${l.status}${l.reason ? ` · ${l.reason}` : ""}`;

/** One line for the header: why the live trade signal is or is not firing. */
export function tradeText(r: TfRadar | undefined): string {
  const t = r?.trade;
  if (!t) return "";
  if (t.state === "WAITING") return `Waiting for a rejection candle${t.waiting_for ? ` · ${tfLabel(t.waiting_for)} close${t.waiting_until ? ` ${clock(t.waiting_until)}` : ""}` : ""}`;
  if (t.state === "NO_READ") return t.reason;
  return `${tfLabel(t.tf)} ${t.side} · ${t.reason}${t.detail ? ` · ${t.detail}` : ""}`;
}

export const earlyText = (e: RadarEarly): string => `${tfLabel(e.tf)} ${e.what} ${arrow(e.direction)}`.trim();

export const radarBadge = (r: TfRadar | undefined): string => {
  const n = r?.early?.length ?? 0;
  return n ? `${n} early` : "quiet";
};
