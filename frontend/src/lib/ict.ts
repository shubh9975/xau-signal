import { logicalAt } from "./channelLines";
import { TF_NAME } from "./levelSignals";
import type { Bos, Candle, Fvg } from "./types";

/** v5.25.8 Fair Value Gaps and Breaks of Structure (display only: context, never a trade, an entry or a COUNTS slot).
 *  FVG boxes = open gaps of the selected timeframe (all it has) and the NEXT timeframe up only (nearest per direction).
 *  BOS / CHoCH tags: the selected timeframe and every higher one (selected: all <= 3, higher: its latest). */
export const ICT_TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"] as const;
const TF_SEC: Record<string, number> = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
/** One colour per timeframe for FVG boxes and BOS tags. */
export const ICT_RGB: Record<string, readonly [number, number, number]> = {
  M5: [232, 121, 249], M15: [244, 114, 182], M30: [251, 146, 60], H1: [129, 140, 248], H4: [45, 212, 191], D1: [163, 230, 53], W1: [226, 232, 240],
};
export const ictColour = (tf: string): readonly [number, number, number] => ICT_RGB[tf] ?? [148, 163, 184];
const name = (tf: string) => TF_NAME[tf] ?? tf;
const arrow = (d: "bullish" | "bearish") => (d === "bullish" ? "↑" : "↓");

export interface FvgMark { id: string; tf: string; direction: "bullish" | "bearish"; top: number; bottom: number; startTs: number; selected: boolean; label: string }
export interface BosMark { id: string; tf: string; direction: "bullish" | "bearish"; level: number; swingTs: number; breakTs: number; selected: boolean; choch: boolean; label: string }

const atOrAbove = <T extends { tf: string }>(rows: T[] | undefined, tf: string): T[] =>
  (rows ?? []).filter((r) => r.tf in TF_SEC && TF_SEC[r.tf]! >= (TF_SEC[tf] ?? 0));

/** The selected timeframe and the one directly above it (W: itself only). */
export const fvgTfs = (tf: string): string[] => { const i = (ICT_TFS as readonly string[]).indexOf(tf); return i < 0 ? [] : ICT_TFS.slice(i, i + 2); };
export const breakName = (b: Pick<Bos, "kind">): "BOS" | "CHoCH" => (b.kind === "choch" ? "CHoCH" : "BOS");

export function chartFvgMarks(fvgs: Fvg[] | undefined, tf: string, show = true): FvgMark[] {
  if (!show) return [];
  const open = (fvgs ?? []).filter((g) => fvgTfs(tf).includes(g.tf) && g.status === "open").sort((a, b) => Math.abs(a.distance) - Math.abs(b.distance));
  const seen = new Set<string>();
  return open.filter((g) => {
    if (g.tf === tf) return true;
    const key = `${g.tf}-${g.direction}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).map((g) => ({ id: g.id, tf: g.tf, direction: g.direction, top: g.top, bottom: g.bottom, startTs: g.start_ts, selected: g.tf === tf,
    label: `${name(g.tf)} FVG ${arrow(g.direction)}` }));
}

export function chartBosMarks(bos: Bos[] | undefined, tf: string, show = true): BosMark[] {
  if (!show) return [];
  const rows = atOrAbove(bos, tf).sort((a, b) => b.break_ts - a.break_ts);
  const seen = new Set<string>();
  return rows.filter((b) => {
    if (b.tf === tf) return true;
    if (seen.has(b.tf)) return false;
    seen.add(b.tf);
    return true;
  }).map((b) => ({ id: b.id, tf: b.tf, direction: b.direction, level: b.level, swingTs: b.swing_ts, breakTs: b.break_ts, selected: b.tf === tf,
    choch: b.kind === "choch", label: `${name(b.tf)} ${breakName(b)} ${arrow(b.direction)}` }));
}

/** Logical x of a time on the chart's candles, clipped to the first loaded bar. */
export const ictX = (ts: number, candles: readonly Candle[]): number => Math.max(0, logicalAt(candles, ts));
/** A break that happened before the loaded history has no place on the chart. */
export const bosVisible = (m: BosMark, candles: readonly Candle[]): boolean => candles.length > 1 && logicalAt(candles, m.breakTs) >= 0;
