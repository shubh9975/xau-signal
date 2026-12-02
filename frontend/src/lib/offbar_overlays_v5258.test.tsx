import { describe, expect, it } from "vitest";
import { ZonesPrimitive, type ZoneOverlayData } from "../chart/ZonesPrimitive";
import type { Candle } from "./types";

/** Marks whose time falls BETWEEN two chart bars, drawn by the real renderer. The stand-in time scale does what lightweight-charts 5
 *  does: a whole logical index maps linearly, anything else comes back as 0 (the left edge). */
const H = 3600, T0 = 1_000_000;
const candles: Candle[] = Array.from({ length: 100 }, (_, i) => ({ t: T0 + i * H, o: 3500, h: 3501, l: 3499, c: 3500, v: 1, closed: true }) as Candle);
const mid = (i: number) => T0 + i * H + H / 2;          // half way between bar i and bar i + 1
const at = (i: number) => T0 + i * H;
const x = (logical: number) => 100 + logical * 8;
const W = 1000, HEIGHT = 700;
const y = (price: number) => HEIGHT - (price - 3400) * 2;

interface Call { op: string; args: number[]; text?: string }
function draw(data: Partial<ZoneOverlayData>): Call[] {
  const calls: Call[] = [];
  const ctx = new Proxy({} as Record<string, unknown>, {
    get: (t, k: string) => k in t ? t[k] : k === "measureText" ? (s: string) => ({ width: s.length * 6 })
      : (...a: unknown[]) => { calls.push({ op: k, args: a.filter((v) => typeof v === "number") as number[], text: typeof a[0] === "string" ? a[0] : undefined }); },
    set: (t, k: string, v) => { t[k] = v; return true; },
  });
  const p = new ZonesPrimitive();
  p.attached({
    chart: { timeScale: () => ({ logicalToCoordinate: (i: number) => (Number.isInteger(i) ? x(i) : 0), getVisibleLogicalRange: () => null }) },
    series: { priceToCoordinate: y }, requestUpdate: () => undefined,
  } as never);
  p.setData({ zones: [], marked: [], candles, chartTf: "H1", ...data });
  for (const v of p.paneViews()) v.renderer()!.draw({ useMediaCoordinateSpace: (f: (s: unknown) => void) => f({ context: ctx, mediaSize: { width: W, height: HEIGHT } }) } as never);
  return calls;
}
/** [x from, x to] of every straight segment drawn at this price. */
function segments(calls: Call[], price: number): [number, number][] {
  const out: [number, number][] = [];
  calls.forEach((c, i) => {
    const n = calls[i + 1];
    if (c.op === "moveTo" && n?.op === "lineTo" && c.args[1] === y(price) + 0.5) out.push([c.args[0]!, n.args[0]!]);
  });
  return out;
}

describe("overlay marks that start or end between two bars", () => {
  it("FVG box starts between those bars, not at the left edge", () => {
    const calls = draw({ fvgs: [{ id: "g", tf: "H1", direction: "bullish", top: 3600, bottom: 3580, startTs: mid(40), selected: true, label: "1h FVG ↑" }] });
    const box = calls.find((c) => c.op === "fillRect" && c.args[1] === y(3600))!;
    expect(box.args[0]).toBeCloseTo(x(40.5), 6);
    expect(box.args[2]).toBeCloseTo(W - x(40.5), 6);
  });
  it.each([false, true])("BOS / CHoCH (choch=%s): a line with either end between bars runs from swing to break only", (choch) => {
    const B = (swingTs: number, breakTs: number) => draw({ bos: [{ id: "b", tf: "H1", direction: "bullish", level: 3550, swingTs, breakTs, selected: true, choch, label: "TAG" }] });
    for (const [swing, brk, from, to] of [[mid(30), at(60), 30.5, 60], [at(30), mid(60), 30, 60.5], [mid(30), mid(60), 30.5, 60.5]] as const) {
      const calls = B(swing, brk);
      expect(segments(calls, 3550)).toEqual([[x(from), x(to)]]);
      expect(calls.some((c) => c.op === "fillText" && c.text === "TAG")).toBe(true);     // the tag stays at the break
    }
  });
  it("liquidity pool line starts between those bars", () => {
    const calls = draw({ pools: [{ id: "p", tf: "H1", type: "low", level: 3450, pivotTs: mid(45), touches: 1, selected: true, label: "1h LIQ ↓", swept: false }] });
    expect(segments(calls, 3450)).toEqual([[x(45.5), W]]);
  });
  it("sweep line and marker sit between those bars", () => {
    const calls = draw({ sweeps: [{ id: "s", tf: "H1", type: "bullish", level: 3470, extreme: 3465, pivotTs: mid(40), sweepTs: mid(70), selected: true, label: "1h SWP ↑" }] });
    expect(segments(calls, 3470)).toEqual([[x(40.5), W]]);
    const apex = calls.find((c) => c.op === "moveTo" && c.args[1] === y(3465) + 3)!;
    expect(apex.args[0]).toBeCloseTo(x(70.5), 6);
  });
  it("marks on a whole bar are drawn exactly where they were", () => {
    expect(segments(draw({ pools: [{ id: "p", tf: "H1", type: "low", level: 3450, pivotTs: at(45), touches: 1, selected: true, label: "L", swept: false }] }), 3450))
      .toEqual([[x(45), W]]);
  });
});
