import type { Candle, TF } from "./types";

export const TF_SECONDS: Record<TF, number> = {
  M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800,
};
const MONDAY = 4 * 86400; // 1970-01-05 was a Monday: weekly bars open Monday 00:00 UTC (same as backend)

/** Bar open time (unix s, UTC) of the bar containing `ts` — identical to backend bar_open(). */
export function barOpen(ts: number, tf: TF): number {
  const s = TF_SECONDS[tf];
  if (tf === "W1") return Math.floor((ts - MONDAY) / s) * s + MONDAY;
  return Math.floor(ts / s) * s;
}

/** Index of the last candle whose open <= ts (binary search). -1 if ts is before the first bar. */
export function barIndexAt(candles: readonly Candle[], ts: number): number {
  let lo = 0;
  let hi = candles.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (candles[mid]!.t <= ts) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

export function ordinal(n: number): string {
  const v = n % 100;
  if (v >= 11 && v <= 13) return `${n}th`;
  return `${n}${({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th"}`;
}

const priceFmt = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const fmtPrice = (p: number | null | undefined): string => (p == null || !isFinite(p) ? "—" : priceFmt.format(p));

export function fmtTime(ts: number | null | undefined, withDate = false): string {
  if (ts == null) return "—";
  return new Date(ts * 1000).toLocaleString(undefined, {
    hour: "2-digit", minute: "2-digit", ...(withDate ? { month: "short", day: "numeric" } : {}),
  });
}

export function fmtAgo(ts: number | null | undefined, now = Date.now() / 1000): string {
  if (ts == null) return "never";
  const d = Math.max(0, Math.round(now - ts));
  if (d < 60) return `${d}s ago`;
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  return `${Math.floor(d / 3600)}h ago`;
}
