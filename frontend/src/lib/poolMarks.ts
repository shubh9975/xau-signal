import { logicalAt } from "./channelLines";
import { TF_NAME } from "./levelSignals";
import type { Candle, LiquidityPool } from "./types";

/** v5.25.7 resting liquidity pools on the price chart (display only: context, never a trade, an entry or a COUNTS slot).
 *  RESTING pools are drawn (a swept pool is normally drawn as its `SWP` marker). A pool swept after the sweep detector's own lookback has no SWP
 *  marker (`sweep_id` null), so it is drawn here tagged SWEPT. The selected timeframe shows all its pools (<= 3 per side);
 *  a HIGHER timeframe shows only its nearest pool per side, so the chart stays readable. Faint dotted slate: never violet (SWP), cyan / emerald / rose
 *  (channels), zone green / red, or marked gold. */
const TF_SEC: Record<string, number> = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
export const POOL_RGB: readonly [number, number, number] = [100, 116, 139];

export interface PoolMark {
  id: string; tf: string; type: "high" | "low"; level: number; pivotTs: number; touches: number; selected: boolean; swept: boolean; label: string;
}

/** `30m LIQ ↑` = resting high above price (buy-side liquidity), `30m LIQ ↓` = resting low below (sell-side). Equal highs / lows add `×N`. */
export const poolSide = (p: Pick<LiquidityPool, "liquidity">): string => (p.liquidity === "external" ? "EXT" : p.liquidity === "internal" ? "INT" : "");
export const poolLabel = (p: Pick<LiquidityPool, "tf" | "type" | "touches" | "liquidity">): string =>
  `${TF_NAME[p.tf] ?? p.tf} LIQ ${p.type === "high" ? "↑" : "↓"}${poolSide(p) ? ` ${poolSide(p)}` : ""}${p.touches > 1 ? ` ×${p.touches}` : ""}`;

export function chartPoolMarks(pools: LiquidityPool[] | undefined, tf: string, show = true): PoolMark[] {
  if (!show) return [];
  const sec = TF_SEC[tf] ?? 0;
  const resting = (pools ?? []).filter((p) => p.status === "RESTING" && (TF_SEC[p.tf] ?? 0) >= sec && p.tf !== "M1");
  const out: LiquidityPool[] = [];
  for (const side of ["high", "low"] as const) {
    const own = resting.filter((p) => p.tf === tf && p.type === side).sort((a, b) => Math.abs(a.distance) - Math.abs(b.distance));
    out.push(...own);
    const higherTfs = [...new Set(resting.filter((p) => p.tf !== tf).map((p) => p.tf))];
    for (const h of higherTfs) {
      const nearest = resting.filter((p) => p.tf === h && p.type === side).sort((a, b) => Math.abs(a.distance) - Math.abs(b.distance))[0];
      if (nearest) out.push(nearest);
    }
  }
  const swept = (pools ?? []).filter((p) => p.status === "SWEPT" && !p.sweep_id && (TF_SEC[p.tf] ?? 0) >= sec && p.tf !== "M1")
    .sort((a, b) => Math.abs(a.distance) - Math.abs(b.distance));
  const seen = new Set<string>();
  for (const p of swept) {
    const key = `${p.tf}-${p.type}`;
    if (p.tf === tf || !seen.has(key)) out.push(p);
    seen.add(key);
  }
  return out.map((p) => ({ swept: p.status === "SWEPT", id: p.id, tf: p.tf, type: p.type, level: p.level, pivotTs: p.pivot_ts, touches: p.touches, selected: p.tf === tf, label: p.status === "SWEPT" ? `${poolLabel(p)} SWEPT` : poolLabel(p) }));
}

/** Left end of the pool's line: the swing that made it, clipped to the first loaded bar. */
export const poolX0 = (m: PoolMark, candles: readonly Candle[]): number => Math.max(0, logicalAt(candles, m.pivotTs));
