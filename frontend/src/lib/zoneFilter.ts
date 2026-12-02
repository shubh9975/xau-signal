import type { ChartTF, SrLevel, Zone } from "./types";

/** Multi-select timeframe filter (chart + ladder). "All" = every timeframe selected. Display only. */
export const ALL_TFS: ChartTF[] = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"];
export const isAllSel = (sel: ChartTF[]): boolean => ALL_TFS.every((t) => sel.includes(t));

/** Click on a timeframe button. From "All", the clicked timeframe is shown alone; otherwise it toggles.
 *  At least one timeframe always stays selected. Order is always the canonical M5…W1. */
export function toggleSel(sel: ChartTF[], t: ChartTF): ChartTF[] {
  if (isAllSel(sel)) return [t];
  if (sel.includes(t)) return sel.length === 1 ? sel : sel.filter((x) => x !== t);
  return ALL_TFS.filter((x) => x === t || sel.includes(x));
}

/** SR fallback (display only): for a selected timeframe with NO 3-touch zone above (or below) price, the nearest
 *  structural swing high (or low) on that timeframe. Never a zone, never "3x", never used for a signal. */
export function srFallback(zones: Zone[], sr: SrLevel[], sel: ChartTF[], price: number | undefined): SrLevel[] {
  if (price == null || !isFinite(price)) return [];
  const live = zones.filter((z) => z.state !== "RETIRED" && z.touches >= 3);
  return sel.flatMap((tf) => {
    const src = ZONE_SOURCE_TF[tf] ?? tf;                      // 5m/15m: only fall back when the 1h zones leave a gap
    const mine = live.filter((z) => z.tf === src);
    const hasAbove = mine.some((z) => z.bottom > price), hasBelow = mine.some((z) => z.top < price);
    return sr.filter((l) => l.tf === tf && ((l.kind === "RESISTANCE" && !hasAbove && l.price > price) ||
                                           (l.kind === "SUPPORT" && !hasBelow && l.price < price)));
  });
}

/** Locked rule: zones live on 30m/1h/4h/D/W; the 5m and 15m charts use the 1h zones. */
export const ZONE_SOURCE_TF: Partial<Record<ChartTF, ChartTF>> = { M5: "H1", M15: "H1" };
export const zoneTfsFor = (sel: ChartTF[]): ChartTF[] =>
  ALL_TFS.filter((t) => sel.some((s) => (ZONE_SOURCE_TF[s] ?? s) === t));

/** What the chart draws: the SELECTED timeframes' nearest zones (5m/15m -> the 1h zones) PLUS, across ALL timeframes,
 *  the zone price is inside and the nearest zone above (RED) and below (GREEN). The filter adds zones; it can never
 *  remove the zones the market is sitting between. */
export function chartZones(zones: Zone[], sel: ChartTF[], price: number | undefined): Zone[] {
  const out = nearestPerTf(zones, zoneTfsFor(sel), price);
  if (price == null || !isFinite(price)) return out;
  const { above, below } = nextZones(zones, ALL_TFS, price);
  const inside = zones.filter((z) => z.state !== "RETIRED" && z.touches >= 3 && z.bottom <= price && z.top >= price)
    .sort((a, b) => (b.top - b.bottom) - (a.top - a.bottom)).slice(-1);      // the tightest one (inner shell)
  for (const z of [below, ...inside, above]) if (z && !out.some((o) => o.id === z.id)) out.push(z);
  return out;
}

/** Nearest zone above and below price across the given timeframes. The right-panel "Next zone" passes ALL timeframes. */
export function nextZones(zones: Zone[], sel: ChartTF[], price: number): { above?: Zone; below?: Zone } {
  const live = zones.filter((z) => z.state !== "RETIRED" && z.touches >= 3 && sel.includes(z.tf as ChartTF));
  const above = live.filter((z) => z.bottom > price).sort((a, b) => a.bottom - b.bottom)[0];
  const below = live.filter((z) => z.top < price).sort((a, b) => b.top - a.top)[0];
  return { above, below };
}

/** For each selected timeframe: its nearest zone below price, the one price is inside, and the nearest above. */
export function nearestPerTf(zones: Zone[], sel: ChartTF[], price: number | undefined): Zone[] {
  const live = zones.filter((z) => z.state !== "RETIRED" && z.touches >= 3);
  if (price == null || !isFinite(price)) return live.filter((z) => sel.includes(z.tf as ChartTF));
  const out: Zone[] = [];
  for (const tf of sel) {
    const mine = live.filter((z) => z.tf === tf);
    const below = mine.filter((z) => z.top < price).sort((a, b) => b.top - a.top)[0];
    const above = mine.filter((z) => z.bottom > price).sort((a, b) => a.bottom - b.bottom)[0];
    const inside = mine.find((z) => z.bottom <= price && z.top >= price);
    for (const z of [below, inside, above]) if (z) out.push(z);
  }
  return out;
}
