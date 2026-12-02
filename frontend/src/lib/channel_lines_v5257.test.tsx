import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { chartChannels, lineStyle, logicalAt, projectLine, statusTag, valueAt, CH_DOWN, CH_INSIDE, CH_UP } from "./channelLines";
import { CHANNEL_CHART_KEY, readShowChannels, writeShowChannels } from "./channelToggle";
import { ChannelsCard } from "../components/Channels";
import type { Candle, Channel } from "./types";

const H = 3600;
const T0 = 1_800_000_000;
/** A line rising $1 per H1 bar (bar-index space), anchors: first bar, both sides of a 3-bar gap after bar 10, last bar (bar 20). */
const gapTs = (i: number) => T0 + (i > 10 ? i + 3 : i) * H;
const mkLine = (base: number, now = base + 24) => ({
  slope_per_bar: 1, anchor_ts: gapTs(0), intercept: base, value_last_bar: base + 20, value_now: now,
  points: [0, 10, 11, 20].map((i) => ({ ts: gapTs(i), price: base + i })),
  touches: [{ ts: gapTs(0), price: base }, { ts: gapTs(5), price: base + 5 }, { ts: gapTs(9), price: base + 9 }],
});
const CH = (tf: string, status: Channel["status"], o: Partial<Channel> = {}): Channel => ({
  id: `${tf}-${status}`, tf, upper: mkLine(3740), lower: mkLine(3700), width: 40, width_drift: 0, touches: 6, start_ts: gapTs(0), end_ts: gapTs(18),
  last_bar_ts: gapTs(20), now_ts: gapTs(20) + 1800, status, breakout: null, atr: 10, expiry_bars: 12, bars_since_breakout: null,
  expiry_bars_left: null, ...o });
const BRK = (dir: "BULLISH" | "BEARISH"): Channel["breakout"] => ({ direction: dir, side: dir === "BULLISH" ? "BUY" : "SELL",
  trendline: dir === "BULLISH" ? "upper" : "lower", close: 3765, line_value: 3758, ts: gapTs(19), close_ts: gapTs(20), invalidated_ts: null });
const bars = (n: number, t0: number, sec: number): Candle[] => Array.from({ length: n }, (_, i) => ({ t: t0 + i * sec, o: 1, h: 2, l: 0, c: 1, closed: true }));

describe("v5.25.7 channel line projection", () => {
  it("valueAt: straight in time between anchors, exact across a gap, extended past the last anchor, null before the start", () => {
    const pts = mkLine(3700).points!.map((p) => ({ t: p.ts, v: p.price }));
    expect(valueAt(pts, gapTs(0))).toBe(3700);
    expect(valueAt(pts, gapTs(5))).toBeCloseTo(3705, 6);                          // mid-segment: 5 bars of $1
    expect(valueAt(pts, gapTs(10) + 2 * H)).toBeCloseTo(3710.5, 6);                // inside the 3-bar time gap: halfway (2 h of 4 h) between bars 10 and 11
    expect(valueAt(pts, gapTs(10) + 1800)).toBeCloseTo(3710.125, 6);
    expect(valueAt(pts, gapTs(11))).toBe(3711);
    expect(valueAt(pts, gapTs(20) + H)).toBeCloseTo(3721, 6);                       // one bar past the last anchor: slope continues
    expect(valueAt(pts, gapTs(0) - 1)).toBeNull();
    expect(valueAt([], 5)).toBeNull();
  });
  it("logicalAt: fractional bar index on ANY chart timeframe (M5 / M15 / H1 / D1)", () => {
    for (const sec of [300, 900, 3600, 86400]) {
      const c = bars(50, T0, sec);
      expect(logicalAt(c, T0)).toBe(0);
      expect(logicalAt(c, T0 + 10 * sec)).toBe(10);
      expect(logicalAt(c, T0 + 10.5 * sec)).toBeCloseTo(10.5, 6);
      expect(logicalAt(c, T0 - sec)).toBe(-1);                                      // before the first bar
      expect(logicalAt(c, T0 + 49 * sec + sec / 2)).toBeCloseTo(49.5, 6);            // past the newest bar: at most one bar of extension
      expect(logicalAt(c, T0 + 80 * sec)).toBeCloseTo(50, 6);
    }
  });
  it("the same line lands on the same price whichever chart timeframe it is drawn on", () => {
    const l = chartChannels([CH("H1", "INSIDE")], 3718)[0]!.lines[0]!;
    for (const sec of [300, 900, 1800, 3600]) {
      const c = bars(Math.round((30 * H) / sec), T0, sec);
      const proj = projectLine(l, c);
      expect(proj.length).toBeGreaterThanOrEqual(3);
      for (const q of proj) {                                                      // price at each projected point == the line at that chart time
        const t = c[0]!.t + q.x * sec;
        expect(valueAt(l.pts, t)).toBeCloseTo(q.v, 4);
      }
      expect(proj[proj.length - 1]!.v).toBeCloseTo(3764, 6);                        // runs out to now: the payload's value_now
    }
  });
  it("a channel that began before the loaded history is clipped at bar 0 with the right price; fewer than 2 points = nothing", () => {
    const l = chartChannels([CH("H1", "INSIDE")], 3718)[0]!.lines[1]!;
    const c = bars(40, gapTs(5), H);                                              // history starts at channel bar 5
    const p = projectLine(l, c);
    expect(p[0]).toEqual({ x: 0, v: expect.closeTo(3705, 6) });
    expect(projectLine(l, bars(1, T0, H))).toEqual([]);
    expect(projectLine(l, bars(5, gapTs(30), H))).toEqual([]);                      // everything is before the history
  });
});

describe("v5.25.7 which channels are drawn, and how", () => {
  it("only BREAKOUT / PULLBACK_ENTRY and the INSIDE channel of each timeframe at any distance; hidden statuses never", () => {
    const all = [CH("H1", "BREAKOUT", { breakout: BRK("BULLISH") }), CH("H4", "PULLBACK_ENTRY", { breakout: BRK("BEARISH") }),
      CH("D1", "INSIDE", { atr: 10 }), CH("H1", "EXPIRED"), CH("H4", "INVALIDATED"), CH("D1", "UNCONFIRMED")];
    const out = chartChannels(all, 3722);                                           // D1 lower line now 3724 -> $2 away
    expect(out.map((c) => c.status).sort()).toEqual(["BREAKOUT", "INSIDE", "PULLBACK_ENTRY"]);
    expect(out[0]!.status).toBe("INSIDE");                                          // INSIDE first, highlighted setups drawn last (on top)
    expect(chartChannels(all, 3600).map((c) => c.status).sort()).toEqual(["BREAKOUT", "INSIDE", "PULLBACK_ENTRY"]);   // price far: still drawn
    expect(chartChannels(all, 3722, false)).toEqual([]);                            // the "Show on chart" toggle
    expect(chartChannels(undefined, 3722)).toEqual([]);
  });
  it("two lines per channel; the broken one is flagged (bullish = upper, bearish = lower), the other is not", () => {
    const up = chartChannels([CH("H1", "BREAKOUT", { breakout: BRK("BULLISH") })], 3722)[0]!;
    expect(up.lines.map((l) => [l.kind, l.broken])).toEqual([["upper", true], ["lower", false]]);
    const dn = chartChannels([CH("H4", "PULLBACK_ENTRY", { breakout: BRK("BEARISH") })], 3722)[0]!;
    expect(dn.lines.map((l) => [l.kind, l.broken])).toEqual([["upper", false], ["lower", true]]);
    expect(chartChannels([CH("D1", "INSIDE", { atr: 10 })], 3722)[0]!.lines.every((l) => !l.broken)).toBe(true);
  });
  it("labels: '1h CH' for INSIDE, '1h CH BREAKOUT ↑', '4h CH PULLBACK ↓'", () => {
    expect(statusTag(CH("H1", "INSIDE"))).toBe("1h CH");
    expect(statusTag(CH("D1", "INSIDE"))).toBe("D CH");
    expect(statusTag(CH("H1", "BREAKOUT", { breakout: BRK("BULLISH") }))).toBe("1h CH BREAKOUT ↑");
    expect(statusTag(CH("H4", "PULLBACK_ENTRY", { breakout: BRK("BEARISH") }))).toBe("4h CH PULLBACK ↓");
  });
  it("styling: INSIDE muted dashed; broken line bright in the breakout colour; the intact side subtle; never zone green/red fills", () => {
    const ins = chartChannels([CH("D1", "INSIDE", { atr: 10 })], 3722)[0]!;
    for (const l of ins.lines) { const s = lineStyle(ins, l); expect(s.rgb).toBe(CH_INSIDE); expect(s.dash.length).toBeGreaterThan(0); expect(s.alpha).toBeLessThan(0.7); }
    const bu = chartChannels([CH("H1", "BREAKOUT", { breakout: BRK("BULLISH") })], 3722)[0]!;
    const [bu1, bu2] = [lineStyle(bu, bu.lines[0]!), lineStyle(bu, bu.lines[1]!)];
    expect(bu1.rgb).toBe(CH_UP); expect(bu1.width).toBe(2); expect(bu1.dash).toEqual([]); expect(bu1.alpha).toBeGreaterThan(0.9);
    expect(bu2.rgb).toBe(CH_INSIDE); expect(bu2.width).toBe(1); expect(bu2.alpha).toBeLessThan(0.5);
    const be = chartChannels([CH("H4", "PULLBACK_ENTRY", { breakout: BRK("BEARISH") })], 3722)[0]!;
    expect(lineStyle(be, be.lines[1]!).rgb).toBe(CH_DOWN);
    const zoneGreen = [34, 197, 94], zoneRed = [239, 68, 68], gold = [232, 184, 74], violet = [139, 92, 246];
    for (const c of [CH_INSIDE, CH_UP, CH_DOWN]) for (const z of [zoneGreen, zoneRed, gold]) expect(c).not.toEqual(z);
    expect(CH_INSIDE).not.toEqual(violet);
  });
});

describe("v5.25.7 'Show on chart' toggle", () => {
  it("defaults ON and persists the choice", () => {
    const store: Record<string, string> = {};
    (globalThis as unknown as { localStorage: Storage }).localStorage = {
      getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; }, removeItem: () => undefined,
      clear: () => undefined, key: () => null, length: 0 } as Storage;
    expect(readShowChannels()).toBe(true);
    writeShowChannels(false); expect(store[CHANNEL_CHART_KEY]).toBe("0"); expect(readShowChannels()).toBe(false);
    writeShowChannels(true); expect(readShowChannels()).toBe(true);
  });
  it("panel shows the checkbox (checked / unchecked) only when a handler is given", () => {
    const on = renderToStaticMarkup(<ChannelsCard channels={[]} signals={[]} price={3700} showOnChart onShowOnChart={() => undefined} />);
    expect(on).toContain("Show on chart"); expect(on).toMatch(/type="checkbox"[^>]*checked/);
    const off = renderToStaticMarkup(<ChannelsCard channels={[]} signals={[]} price={3700} showOnChart={false} onShowOnChart={() => undefined} />);
    expect(off).not.toMatch(/type="checkbox"[^>]*checked/);
    expect(renderToStaticMarkup(<ChannelsCard channels={[]} signals={[]} price={3700} />)).not.toContain("Show on chart");
  });
});
