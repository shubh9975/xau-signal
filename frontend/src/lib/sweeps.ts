import type { LiveSignal, Sweep } from "./types";

/** v5.25 liquidity sweeps (CONTEXT ONLY: they never create a trade or a COUNTS slot). Display helpers. */
const TF_SEC: Record<string, number> = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
export const SWEEP_COLOUR = "#a78bfa";   // violet: never green / red (zones) or gold (marked levels)

export interface SweepGroups { selected: Sweep[]; higher: Sweep[]; lower: Sweep[] }

/** The selected timeframe's sweeps first (prominent), higher-TF sweeps as context, lower-TF ones last. */
export function groupSweeps(sweeps: Sweep[] | undefined, tf: string): SweepGroups {
  const sec = TF_SEC[tf] ?? 0;
  const all = (sweeps ?? []).filter((s) => s.status === "active");
  const byNew = (a: Sweep, b: Sweep) => b.confirm_close_ts - a.confirm_close_ts;
  return {
    selected: all.filter((s) => s.tf === tf).sort(byNew),
    higher: all.filter((s) => (TF_SEC[s.tf] ?? 0) > sec).sort((a, b) => (TF_SEC[b.tf] ?? 0) - (TF_SEC[a.tf] ?? 0) || byNew(a, b)),
    lower: all.filter((s) => (TF_SEC[s.tf] ?? 0) < sec).sort((a, b) => (TF_SEC[b.tf] ?? 0) - (TF_SEC[a.tf] ?? 0) || byNew(a, b)),
  };
}

/** Chart lines: the selected timeframe's sweeps and every HIGHER timeframe's (context). Lower TFs are not drawn. */
export const chartSweeps = (sweeps: Sweep[] | undefined, tf: string): Sweep[] => {
  const g = groupSweeps(sweeps, tf);
  return [...g.selected, ...g.higher];
};

export const sweepTitle = (s: Sweep): string =>
  `${s.tf} ${s.type === "bearish" ? "bearish sweep ▼" : "bullish sweep ▲"}`;

export const sweepDetail = (s: Sweep): string =>
  `${s.type === "bearish" ? "above" : "below"} ${s.level.toFixed(2)} (${s.side_liquidity}) · poked ${s.penetration.toFixed(2)} `
  + `(${s.penetration_atr.toFixed(2)} ATR) · closed back ${s.bars_to_confirm === 1 ? "on the sweep candle" : "on the next candle"} · `
  + `valid ${s.expires_in_bars} more ${s.tf} bar${s.expires_in_bars === 1 ? "" : "s"}`;

export const sweepContext = (s: Sweep): string =>
  s.confluence
    ? `at ${s.zone_id ? `${s.zone_tf} zone ${s.zone_bottom?.toFixed(2)}–${s.zone_top?.toFixed(2)}` : `marked level ${s.marked_level?.toFixed(2)}`}: confluence only, not a new signal`
    : "sweep alone: context only, never a COUNTS trade";

/** Badge text for a signal that a same-timeframe sweep led to (`sweep_context` on a level signal). */
export const sweepConfirmedText = (c: { level: number; type: string }, tf?: string): string =>
  `Sweep-confirmed · ${tf ? `${tf} ` : ""}${c.type} sweep ${c.type === "bearish" ? "above" : "below"} ${c.level.toFixed(2)} · context only`;

/** The sweep behind the LIVE signal (v5.25.4): same timeframe and side, the pin candle opened after the sweep bar and no later than
 *  the sweep's validity end (`valid_until_ts` = confirm_ts + expiry_bars x TF: its whole active life, not just the 1-2 confirming
 *  bars), and the swept level sits in the signal's zone band (+ the sweep tolerance). Mirrors backend `sweep_matches`
 *  (a missing status counts as active, like the backend). */
export const sweepBehind = (s: LiveSignal | null, sweeps: Sweep[] | undefined): Sweep | null =>
  !s || !s.side || s.ts == null ? null
    : (sweeps ?? []).find((w) => (w.status ?? "active") === "active" && w.tf === s.tf && w.bias === s.side && w.sweep_ts <= s.ts!
        && s.ts! <= (w.valid_until_ts ?? w.confirm_ts)
        && (s.zone_top == null || s.zone_bottom == null
            || (s.zone_bottom - (w.tolerance ?? 0) <= w.level && w.level <= s.zone_top + (w.tolerance ?? 0)))) ?? null;

/** Passive watch lines: an active sweep sitting at a zone / marked level = "waiting for a rejection / confirmation".
 *  Pure context: no trade, no entry, no COUNTS. Not shown for the sweep that already confirmed the live signal. */
export const sweepWatch = (sweeps: Sweep[] | undefined, live: LiveSignal | null, max = 2): string[] => {
  const behind = sweepBehind(live, sweeps);
  return (sweeps ?? []).filter((w) => (w.status ?? "active") === "active" && w.confluence && w.id !== behind?.id)
    .sort((a, b) => b.confirm_close_ts - a.confirm_close_ts).slice(0, max)
    .map((w) => {
      const where = w.zone_id ? `${w.zone_tf} ${w.type === "bearish" ? "resistance" : "support"} ${w.zone_bottom?.toFixed(2)}–${w.zone_top?.toFixed(2)}`
        : `marked level ${w.marked_level?.toFixed(2)}`;
      return `${w.tf} ${w.type} sweep ${w.type === "bearish" ? "above" : "below"} ${w.level.toFixed(2)} at ${where} · waiting for a rejection candle + confirmation (context only, no trade)`;
    });
};
