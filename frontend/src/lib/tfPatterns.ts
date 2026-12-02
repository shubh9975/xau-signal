import { TF_NAME } from "./levelSignals";
import type { LiveSignal, TfPattern, TfPatterns } from "./types";

/** v5.25.6 PATTERNS BY TIMEFRAME (display only). Rows are D1 -> M5; a timeframe with no FORMING / CONFIRMED pattern shows "None". */
export const PATTERN_TF_ORDER = ["D1", "H4", "H1", "M30", "M15", "M5"] as const;
const HEADS_UP_TFS = new Set(["D1", "H4", "H1", "M30", "M15"]);   // the live card's heads-up is unchanged: M15 and higher
const TF_SEC: Record<string, number> = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400 };
export const NECK_BAND_USD = 30;   // same band as the backend conflict gate (level_signals.PATTERN_NECK_BAND_USD)

export const allPatterns = (by: TfPatterns | undefined): TfPattern[] => PATTERN_TF_ORDER.flatMap((tf) => by?.[tf] ?? []);

export const patternCounts = (by: TfPatterns | undefined) => {
  const all = allPatterns(by);
  return { confirmed: all.filter((p) => p.status === "CONFIRMED").length, forming: all.filter((p) => p.status === "FORMING").length,
    gating: all.filter((p) => p.gating_active).length };
};

/** Panel header badge, e.g. "1 confirmed · 2 forming" (empty string = nothing to show). */
export const patternBadge = (by: TfPatterns | undefined): string => {
  const c = patternCounts(by);
  return [c.confirmed ? `${c.confirmed} confirmed` : "", c.forming ? `${c.forming} forming` : ""].filter(Boolean).join(" · ");
};

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** "$1.70 above the neckline" / "$3.56 below the neckline" (price minus neckline). */
export const neckDistanceText = (p: TfPattern): string => {
  const d = p.distance_to_neckline;
  return d === 0 ? "at the neckline" : `$${money(Math.abs(d))} ${d > 0 ? "above" : "below"} the neckline`;
};

export const patternLine = (p: TfPattern): string =>
  `${TF_NAME[p.tf] ?? p.tf} ${p.name} ${p.status} (${p.bias.toLowerCase()}), neckline ${money(p.neckline)}`;

/** The non-blocking heads-up on the live card: a FORMING pattern that points the other way, on a timeframe >= the read's, with its
 *  neckline within $30 of the area. A CONFIRMED one is not shown here (that is the NO TRADE gate). */
export const headsUp = (by: TfPatterns | undefined, s: LiveSignal | null | undefined): TfPattern | null => {
  if (!s) return null;
  const sigSec = TF_SEC[s.tf ?? "M5"] ?? 300;
  const hits = allPatterns(by).filter((p) => {
    if (p.status !== "FORMING" || !HEADS_UP_TFS.has(p.tf) || (TF_SEC[p.tf] ?? 0) < sigSec) return false;
    if (s.side && p.bias === (s.side === "BUY" ? "BULLISH" : "BEARISH")) return false;   // only one that points the OTHER way
    const gap = s.zone_bottom <= p.neckline && p.neckline <= s.zone_top ? 0 : Math.min(Math.abs(p.neckline - s.zone_top), Math.abs(p.neckline - s.zone_bottom));
    return gap <= NECK_BAND_USD;
  });
  hits.sort((a, b) => (TF_SEC[b.tf] ?? 0) - (TF_SEC[a.tf] ?? 0) || Math.abs(a.distance_to_neckline) - Math.abs(b.distance_to_neckline));
  return hits[0] ?? null;
};

export const headsUpText = (p: TfPattern): string =>
  `Heads-up: ${TF_NAME[p.tf] ?? p.tf} ${p.name} FORMING, neckline ${money(p.neckline)}, not yet confirmed${p.needs_close ? ` (needs ${p.needs_close})` : ""}`;
