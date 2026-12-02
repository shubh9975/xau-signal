import type { PaperTradeView } from "./api";

/** Shadow-book audit helpers (display only). Shadow = `extra` (sub-2:1) signals + COUNTS-eligible signals over the
 *  daily cap. They are tracked like COUNTS trades but NEVER enter COUNTS stats or the 1/day slot. */
const TF_SEC: Record<string, number> = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };

export const outcomeLabel = (t: PaperTradeView): string =>
  t.open ? "still open" : t.status === "EXP" ? "expired" : t.status;

/** The confirming candle's OPEN time, UTC (paper trades open at the candle CLOSE = open + timeframe). */
export const shadowCandleTime = (t: PaperTradeView): string => {
  const d = new Date((t.opened_ts - (TF_SEC[t.tf] ?? 0)) * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())} UTC`;
};

export const shadowZoneText = (t: PaperTradeView): string => {
  if (t.zone_top == null || t.zone_bottom == null) return "zone n/a";           // rows logged before v5.24.2
  const tf = t.zone_tf ? ` ${t.zone_tf}` : "";
  return t.zone_top === t.zone_bottom ? `marked ${t.zone_top.toFixed(3)}` : `${t.zone_bottom.toFixed(2)}–${t.zone_top.toFixed(2)}${tf}`;
};

const sgn = (v: number, d = 2) => `${v > 0 ? "+" : ""}${v.toFixed(d)}`;
/** Result line: R, PnL ($ and pips), MFE / MAE ($ per oz). Open trades show the running (unrealised) figures. */
export const shadowResultText = (t: PaperTradeView): string =>
  `${t.open ? "running " : ""}${sgn(t.r)}R · ${sgn(t.pnl_usd)}$ (${sgn(t.pnl_pips, 1)} pips) · MFE $${t.mfe_usd.toFixed(2)} (${t.mfe_pips ?? Math.round(t.mfe_usd * 10)} pips) · MAE $${t.mae_usd.toFixed(2)} (${t.mae_pips ?? Math.round(t.mae_usd * 10)} pips)`;
