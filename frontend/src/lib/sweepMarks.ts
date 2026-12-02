import { chartSweeps, SWEEP_COLOUR } from "./sweeps";
import { logicalAt } from "./channelLines";
import { TF_NAME } from "./levelSignals";
import type { Candle, Sweep } from "./types";

/** v5.25.7 liquidity sweeps on the price chart (display only: a sweep never creates a trade, an entry or a COUNTS slot).
 *  Drawn for the selected timeframe and every HIGHER one (a lower-timeframe sweep sits inside one bar of the chart and is only listed in
 *  the panel). Violet, dashed: never zone green/red, marked gold, or channel cyan/emerald/rose. */
const TF_SEC: Record<string, number> = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
export const SWEEP_RGB: readonly [number, number, number] = [167, 139, 250];   // == SWEEP_COLOUR #a78bfa
export { SWEEP_COLOUR };

export interface SweepMark {
  id: string; tf: string; type: "bearish" | "bullish"; level: number; extreme: number; pivotTs: number; sweepTs: number;
  selected: boolean; label: string;
}

/** `5m SWP ↑` (bullish: sell-side swept, price reclaimed) / `1h SWP ↓` (bearish), with the app's own timeframe labels. */
export const sweepMarkLabel = (s: Pick<Sweep, "tf" | "type">): string =>
  `${TF_NAME[s.tf] ?? s.tf} SWP ${s.type === "bullish" ? "↑" : "↓"}`;

export function chartSweepMarks(sweeps: Sweep[] | undefined, tf: string, show = true): SweepMark[] {
  if (!show) return [];
  return chartSweeps(sweeps, tf).filter((s) => s.tf !== "M1").map((s) => ({
    id: s.id, tf: s.tf, type: s.type, level: s.level, extreme: s.extreme, pivotTs: s.pivot_ts, sweepTs: s.sweep_ts,
    selected: s.tf === tf, label: sweepMarkLabel(s),
  }));
}

/** Where the marker sits horizontally on the CHART timeframe: the sweep bar itself on its own timeframe, the middle of the sweep bar
 *  when it is a higher timeframe (fractional logical index, so it is exact on M5 .. D1 charts). null when before the loaded history. */
export function markX(m: SweepMark, candles: readonly Candle[], chartTf: string): number | null {
  if (candles.length < 2) return null;
  const x = logicalAt(candles, m.sweepTs + (m.tf === chartTf ? 0 : (TF_SEC[m.tf] ?? 0) / 2));
  return x < 0 ? null : x;
}

/** Left end of the swept level's line: where the liquidity pool (the swing) was made, clipped to the first loaded bar. */
export function levelX0(m: SweepMark, candles: readonly Candle[]): number {
  return Math.max(0, logicalAt(candles, m.pivotTs));
}

/** Triangle (apex toward the wick tip) just outside the extreme: bullish below the low pointing up, bearish above the high pointing down. */
export function markerTriangle(m: SweepMark, x: number, y: number, size = 5): [number, number][] {
  return m.type === "bullish"
    ? [[x, y + 3], [x - size, y + 3 + size * 1.6], [x + size, y + 3 + size * 1.6]]
    : [[x, y - 3], [x - size, y - 3 - size * 1.6], [x + size, y - 3 - size * 1.6]];
}
