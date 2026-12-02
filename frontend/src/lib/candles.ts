import { barOpen } from "./time";
import type { Candle, CandleMsg, ChartTF } from "./types";

/** Apply a live tick to a TF's candle array (immutable). Starts a new forming bar when due. */
export function applyTick(cs: readonly Candle[], tf: ChartTF, ts: number, price: number): Candle[] {
  if (!isFinite(price) || price <= 0) return cs as Candle[];
  const b = barOpen(ts, tf);
  const last = cs[cs.length - 1];
  if (!last) return [{ t: b, o: price, h: price, l: price, c: price, closed: false }];
  if (b < last.t) return cs as Candle[]; // late tick for an old bar
  if (b === last.t) {
    const u: Candle = { ...last, h: Math.max(last.h, price), l: Math.min(last.l, price), c: price, closed: false };
    return [...cs.slice(0, -1), u];
  }
  // new bar: the previous one is closed (server truth will overwrite it via the "candle" event)
  const prev: Candle = { ...last, closed: true };
  return [...cs.slice(0, -1), prev, { t: b, o: price, h: price, l: price, c: price, closed: false }];
}

/** Merge a server "candle" event (authoritative closed bar + new forming bar). */
export function applyCandleEvent(cs: readonly Candle[], ev: CandleMsg, max = 1000): Candle[] {
  let out = cs.slice();
  for (const c of [ev.closed, ev.forming]) {
    if (!c) continue;
    const i = out.length - 1;
    if (i >= 0 && out[i]!.t === c.t) out[i] = c;
    else if (i < 0 || c.t > out[i]!.t) out.push(c);
    else {
      const j = out.findIndex((x) => x.t === c.t);
      if (j >= 0) out[j] = c;
    }
  }
  if (out.length > max) out = out.slice(out.length - max);
  return out;
}
