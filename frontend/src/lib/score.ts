import type { Candle } from "./types";

/** Rule C3 (mirrors backend candle_score.py): body counts for the side of its colour. */
export function scoreCandle(c: Pick<Candle, "o" | "h" | "l" | "c">): { buy: number; sell: number; upper: number; body: number; lower: number } {
  const rng = c.h - c.l;
  if (!(rng > 0)) return { buy: 50, sell: 50, upper: 0, body: 0, lower: 0 };
  const top = Math.max(c.o, c.c);
  const bot = Math.min(c.o, c.c);
  const upper = ((c.h - top) / rng) * 100;
  const lower = ((bot - c.l) / rng) * 100;
  const body = ((top - bot) / rng) * 100;
  let buy = lower + (c.c > c.o ? body : 0);
  let sell = upper + (c.c < c.o ? body : 0);
  const tot = buy + sell;
  if (tot > 0) {
    buy = (buy * 100) / tot;
    sell = (sell * 100) / tot;
  }
  return { buy, sell, upper, body, lower };
}
