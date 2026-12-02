import type { Zone } from "./types";

/**
 * Zone ladder: for the live price, the nearest zone ABOVE and BELOW, per timeframe and overall, plus a one-line
 * "where price is running". Read-only: it only READS the engine's 3-touch zones and your marked levels; it never
 * changes a zone, a level or a risk rule. Two timeframes that mark the same area are shown once (TFs joined).
 */
export interface MarkedLike { tf: string; top: number; bottom: number; label: string }

export interface Rung {
  key: string;
  bottom: number;
  top: number;
  tfs: string[];            // timeframes that mark this area, highest first (one rung, however many TFs agree)
  touches: number | null;   // null for a hand-marked level
  marked: boolean;
  markedPrices: number[];   // your marked level(s) inside this area
  role: string;             // "support" | "resistance" | "SBR" | "RBS" | "marked level"
}

const TF_RANK: Record<string, number> = { M5: -1, M15: 0, M30: 1, H1: 2, H4: 3, D1: 4, W1: 5 };
export const TF_LABEL: Record<string, string> = { M5: "5m", M15: "15m", M30: "30m", H1: "1h", H4: "4h", D1: "D", W1: "W" };
const tfRank = (tf: string) => TF_RANK[tf] ?? 0;

function roleOf(z: Zone, price: number): string {
  if (z.flipped) return z.role === "SUPPORT" ? "RBS" : "SBR";
  return price < z.bottom ? "resistance" : price > z.top ? "support" : z.role === "SUPPORT" ? "support" : "resistance";
}

/** Same area = bands overlap by more than half of the narrower one, or both edges within $2. */
function sameArea(a: { bottom: number; top: number }, b: { bottom: number; top: number }): boolean {
  const inter = Math.min(a.top, b.top) - Math.max(a.bottom, b.bottom);
  const narrow = Math.max(Math.min(a.top - a.bottom, b.top - b.bottom), 0.01);
  if (inter > 0 && inter / narrow > 0.5) return true;
  return Math.abs(a.bottom - b.bottom) <= 2 && Math.abs(a.top - b.top) <= 2;
}

export function buildRungs(zones: Zone[], marked: MarkedLike[], price: number): Rung[] {
  const rungs: Rung[] = [];
  const live = zones.filter((z) => z.state !== "RETIRED" && z.touches >= 3)
    .sort((a, b) => tfRank(b.tf) - tfRank(a.tf) || b.touches - a.touches);      // highest TF first wins the band
  for (const z of live) {
    const hit = rungs.find((r) => !r.marked && sameArea(r, z));
    if (hit) {
      if (!hit.tfs.includes(z.tf)) hit.tfs.push(z.tf);
      continue;
    }
    rungs.push({ key: z.id, bottom: z.bottom, top: z.top, tfs: [z.tf], touches: z.touches, marked: false,
      markedPrices: [], role: roleOf(z, price) });
  }
  for (const m of marked) {
    const lo = Math.min(m.top, m.bottom), hi = Math.max(m.top, m.bottom);
    const inside = rungs.find((r) => !r.marked && lo >= r.bottom - 1.5 && hi <= r.top + 1.5);
    if (inside) {                                              // your level sits in a zone: show the zone once
      if (!inside.markedPrices.includes(hi)) inside.markedPrices.push(hi);
      continue;
    }
    rungs.push({ key: `marked-${lo}-${hi}`, bottom: lo, top: hi, tfs: [m.tf], touches: null, marked: true,
      markedPrices: [hi], role: "marked level" });
  }
  return rungs.sort((a, b) => a.bottom - b.bottom);
}

export interface Pair { above?: Rung; below?: Rung; inside?: Rung }

export function nearestPair(rungs: Rung[], price: number): Pair {
  let above: Rung | undefined, below: Rung | undefined, inside: Rung | undefined;
  for (const r of rungs) {
    if (r.top < price) { if (!below || r.top > below.top) below = r; }
    else if (r.bottom > price) { if (!above || r.bottom < above.bottom) above = r; }
    else inside = r;
  }
  return { above, below, inside };
}

export const distAbove = (r: Rung, price: number) => r.bottom - price;
export const distBelow = (r: Rung, price: number) => price - r.top;

export const rungName = (r: Rung): string =>
  r.marked ? `your marked ${fmt(r.top)}` : `${r.tfs.map((t) => TF_LABEL[t] ?? t).join("+")} ${r.role}`;

const fmt = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const usd = (n: number) => `$${Math.abs(n).toFixed(0)}`;

/** "$24 above your marked 3,501.50, $74 above W support, $265 below 30m resistance". */
export function runningSentence(rungs: Rung[], price: number): string {
  const below = rungs.filter((r) => r.top < price).sort((a, b) => b.top - a.top).slice(0, 2);
  const above = rungs.filter((r) => r.bottom > price).sort((a, b) => a.bottom - b.bottom).slice(0, 2);
  const inside = rungs.find((r) => r.bottom <= price && r.top >= price);
  const parts = [
    ...(inside ? [`inside ${rungName(inside)} ${fmt(inside.bottom)}–${fmt(inside.top)}`] : []),
    ...below.map((r) => `${usd(distBelow(r, price))} above ${rungName(r)}`),
    ...above.map((r) => `${usd(distAbove(r, price))} below ${rungName(r)}`),
  ];
  return parts.length ? parts.join(", ") : "no zone near price yet";
}

/** Rows for the ladder: overall + 1h / 4h / D / W (each row looks only at that timeframe's own rungs). */
export const LADDER_TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"] as const;

export interface LadderRow {
  label: string; pair: Pair; extras: MarkedLike[];
  srAbove?: number; srBelow?: number;      // display-only swing SR, only when the timeframe has no 3-touch zone that side
}

/** A timeframe row shows that timeframe's nearest ZONE above/below. Your marked levels of that timeframe never
 *  take the place of a zone there: they come back as `extras`, shown beside the row as extra information. */
export function ladderRows(zones: Zone[], marked: MarkedLike[], price: number, sel?: readonly string[],
                           sr: { tf: string; kind: string; price: number }[] = []) {
  const all = buildRungs(zones, marked, price);
  const rows: LadderRow[] = [{ label: "All", pair: nearestPair(all, price), extras: [] }];
  for (const tf of LADDER_TFS) {
    if (sel && !sel.includes(tf)) continue;                 // the ladder follows the timeframe selection
    const mine = buildRungs(zones.filter((z) => z.tf === tf), [], price);
    const extras = marked.filter((m) => m.tf === tf).sort((a, b) => b.top - a.top);
    const pair = nearestPair(mine, price);
    const srAbove = pair.above || pair.inside ? undefined
      : sr.filter((l) => l.tf === tf && l.kind === "RESISTANCE" && l.price > price).map((l) => l.price).sort((a, b) => a - b)[0];
    const srBelow = pair.below || pair.inside ? undefined
      : sr.filter((l) => l.tf === tf && l.kind === "SUPPORT" && l.price < price).map((l) => l.price).sort((a, b) => b - a)[0];
    rows.push({ label: TF_LABEL[tf]!, pair, extras, srAbove, srBelow });
  }
  return { rows, sentence: runningSentence(all, price) };
}
