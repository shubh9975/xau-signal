import { money } from "./channels";
import type { LevelSignal, Zone } from "./types";

/** v5.25.7 (A5-F4 step 2, approved): the EMPTY live card says WHY there is no live signal. Display only: it reads the
 *  price, the zone list and the recent confirmed signals; it never changes a signal, the COUNTS slot or a rule. */
export type LiveEmptyKind = "NO_AREA" | "WAITING" | "RESOLVED";
export interface LiveEmpty { kind: LiveEmptyKind; title: string; detail: string }

/** A confirmed signal stays live up to 4 h (backend CONFIRMED_HOLD_S) unless SL / TP1 was hit; past that it is history. */
export const RESOLVED_WINDOW_S = 4 * 3600;

export interface Band { tf?: string; top: number; bottom: number }

const inside = (price: number, b: Band) => price >= b.bottom && price <= b.top;

/** Nearest band above and below the price (distance in $ to the near edge). */
export const nearestBands = (price: number, bands: Band[]) => {
  let up: { d: number; b: Band } | null = null;
  let dn: { d: number; b: Band } | null = null;
  for (const b of bands) {
    if (b.bottom > price && (!up || b.bottom - price < up.d)) up = { d: b.bottom - price, b };
    if (b.top < price && (!dn || price - b.top < dn.d)) dn = { d: price - b.top, b };
  }
  return { up, dn };
};

export const liveEmptyReason = (price: number | null | undefined, zones: Pick<Zone, "top" | "bottom" | "tf">[] | undefined,
  marked: Band[] | undefined, signals: LevelSignal[] | undefined, nowS: number): LiveEmpty => {
  // 1) a confirmed signal from the last 4 h that is no longer live: it resolved (SL / TP1 hit) or went stale
  const recent = (signals ?? []).filter((s) => nowS >= s.close_ts && nowS - s.close_ts <= RESOLVED_WINDOW_S)
    .sort((a, b) => b.close_ts - a.close_ts)[0];
  if (recent) {
    const mins = Math.round((nowS - recent.close_ts) / 60);
    return { kind: "RESOLVED", title: "Resolved / stale",
      detail: `The last confirmed ${recent.side} (${recent.tf}, ${mins} min ago) has resolved (SL / TP1 hit) or gone stale, so it left this card. It stays in History.` };
  }
  const bands: Band[] = [...(zones ?? []), ...(marked ?? [])];
  if (price == null || !bands.length) return { kind: "NO_AREA", title: "No area", detail: "No zone or marked level to read yet." };
  // 2) price is at an area but nothing has confirmed there yet
  const at = bands.find((b) => inside(price, b));
  if (at) return { kind: "WAITING", title: "Waiting",
    detail: `Price is at ${at.bottom === at.top ? "a marked level" : `a ${at.bottom.toFixed(2)}–${at.top.toFixed(2)} zone`}: no confirming closed candle yet (5m → 15m → 30m → 1h).` };
  // 3) price is between areas
  const { up, dn } = nearestBands(price, bands);
  const parts = [up ? `next above ${money(up.b.bottom)} ($${money(up.d)} away)` : "", dn ? `next below ${money(dn.b.top)} ($${money(dn.d)} away)` : ""].filter(Boolean);
  return { kind: "NO_AREA", title: "No area", detail: `Price is not at a zone${parts.length ? `: ${parts.join(" · ")}` : ""}.` };
};
