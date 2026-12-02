import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { chartSweepMarks, levelX0, markerTriangle, markX, sweepMarkLabel, SWEEP_RGB } from "./sweepMarks";
import { CH_DOWN, CH_INSIDE, CH_UP } from "./channelLines";
import { channelView } from "./channels";
import { chartChannels } from "./channelLines";
import { readShowChannels, readShowSweeps, writeShowSweeps, writeShowChannels, SWEEP_CHART_KEY, CHANNEL_CHART_KEY } from "./channelToggle";
import { OverlayToggles } from "../components/OverlayToggles";
import { ZONE_COL } from "../chart/ZonesPrimitive";
import type { Candle, Channel, Sweep } from "./types";

const SW = (tf: string, o: Partial<Sweep> = {}): Sweep => ({
  id: `sweep-bullish-${tf}-1`, kind: "liquidity_sweep", type: "bullish", tf, bias: "BUY", side_liquidity: "sell-side (swing low)", level: 3621,
  pivot_ts: 1000, sweep_ts: 5000, confirm_ts: 5300, confirm_close_ts: 5600, extreme: 3619.8, penetration: 1.2, penetration_atr: 0.4, tolerance: 1.5,
  bars_to_confirm: 2, age_bars: 0, expires_in_bars: 30, valid_until_ts: 20000, status: "active", role: "context", counts: false, creates_trade: false,
  zone_id: null, zone_tf: null, zone_top: null, zone_bottom: null, marked_level: null, confluence: false, note: "", ...o });
const bars = (n: number, t0: number, sec: number): Candle[] => Array.from({ length: n }, (_, i) => ({ t: t0 + i * sec, o: 1, h: 2, l: 0, c: 1, closed: true }));

describe("v5.25.7 sweep chart marks: which sweeps, which labels", () => {
  it("labels use the app's own timeframe names and the direction arrow", () => {
    expect(sweepMarkLabel({ tf: "M5", type: "bullish" })).toBe("5m SWP ↑");
    expect(sweepMarkLabel({ tf: "M15", type: "bearish" })).toBe("15m SWP ↓");
    expect(sweepMarkLabel({ tf: "M30", type: "bullish" })).toBe("30m SWP ↑");
    expect(sweepMarkLabel({ tf: "H1", type: "bearish" })).toBe("1h SWP ↓");
    expect(sweepMarkLabel({ tf: "H4", type: "bullish" })).toBe("4h SWP ↑");
    expect(sweepMarkLabel({ tf: "D1", type: "bearish" })).toBe("D SWP ↓");
  });
  it("per timeframe: the selected timeframe and every HIGHER one are drawn; lower ones and M1 are not", () => {
    const all = ["M1", "M5", "M15", "H1", "H4", "D1"].map((t) => SW(t));
    const ids = (tf: string) => chartSweepMarks(all, tf).map((m) => m.tf).sort();
    expect(ids("M5")).toEqual(["D1", "H1", "H4", "M15", "M5"]);
    expect(ids("M15")).toEqual(["D1", "H1", "H4", "M15"]);
    expect(ids("H1")).toEqual(["D1", "H1", "H4"]);
    expect(ids("D1")).toEqual(["D1"]);
    expect(chartSweepMarks(all, "M5").find((m) => m.tf === "M5")!.selected).toBe(true);
    expect(chartSweepMarks(all, "M5").find((m) => m.tf === "H1")!.selected).toBe(false);
  });
  it("expired / invalidated sweeps are never drawn; the toggle off draws nothing", () => {
    const all = [SW("M5"), SW("M15", { status: "expired" }), SW("H1", { status: "invalidated" })];
    expect(chartSweepMarks(all, "M5").map((m) => m.tf)).toEqual(["M5"]);
    expect(chartSweepMarks(all, "M5", false)).toEqual([]);
    expect(chartSweepMarks(undefined, "M5")).toEqual([]);
  });
  it("a mark carries the level, the wick extreme and the swing time that made the pool", () => {
    const m = chartSweepMarks([SW("M5")], "M5")[0]!;
    expect(m).toMatchObject({ level: 3621, extreme: 3619.8, pivotTs: 1000, sweepTs: 5000, type: "bullish", label: "5m SWP ↑" });
  });
});

describe("v5.25.7 sweep marker geometry (any chart timeframe)", () => {
  it("own timeframe: exactly on the sweep bar; higher timeframe: the middle of that bar, exact on M5 / M15 / H1 charts", () => {
    const t0 = 1_800_000_000;
    for (const sec of [300, 900, 3600]) {
      const c = bars(200, t0, sec);
      const own = chartSweepMarks([SW("M5", { sweep_ts: t0 + 20 * 300 })], "M5")[0]!;
      if (sec === 300) expect(markX(own, c, "M5")).toBe(20);
      const h1 = chartSweepMarks([SW("H1", { sweep_ts: t0 + 3600 })], "M5")[0]!;       // H1 bar 1 on an M5 chart: bars 12..24, middle = 18
      if (sec === 300) expect(markX(h1, c, "M5")).toBeCloseTo(18, 6);
      const d1 = chartSweepMarks([SW("D1", { sweep_ts: t0 })], "H1")[0]!;               // D1 bar covering H1 bars 0..24: middle = 12
      if (sec === 3600) expect(markX(d1, c, "H1")).toBeCloseTo(12, 6);
    }
    expect(markX(chartSweepMarks([SW("M5", { sweep_ts: 5 })], "M5")[0]!, bars(10, 1000, 300), "M5")).toBeNull();   // before the loaded history
    expect(markX(chartSweepMarks([SW("M5")], "M5")[0]!, [], "M5")).toBeNull();
  });
  it("the level line starts at the swing that made the pool, clipped at the first loaded bar", () => {
    const c = bars(50, 2000, 300);
    expect(levelX0(chartSweepMarks([SW("M5", { pivot_ts: 2000 + 10 * 300 })], "M5")[0]!, c)).toBe(10);
    expect(levelX0(chartSweepMarks([SW("M5", { pivot_ts: 5 })], "M5")[0]!, c)).toBe(0);
  });
  it("marker triangle sits just outside the wick: bullish below the low pointing up, bearish above the high pointing down", () => {
    const bu = markerTriangle(chartSweepMarks([SW("M5")], "M5")[0]!, 100, 200);
    expect(bu[0]).toEqual([100, 203]); expect(bu[1]![1]).toBeGreaterThan(203); expect(bu[2]![1]).toBeGreaterThan(203);
    const be = markerTriangle(chartSweepMarks([SW("M5", { type: "bearish", bias: "SELL" })], "M5")[0]!, 100, 200);
    expect(be[0]).toEqual([100, 197]); expect(be[1]![1]).toBeLessThan(197); expect(be[2]![1]).toBeLessThan(197);
  });
});

describe("v5.25.7 styling is distinct from zones, channels, marked levels", () => {
  it("sweep violet differs from zone green/red, marked gold, and channel cyan/emerald/rose", () => {
    for (const other of [ZONE_COL.SUPPORT, ZONE_COL.RESISTANCE, ZONE_COL.MARKED, CH_INSIDE, CH_UP, CH_DOWN]) expect(SWEEP_RGB).not.toEqual(other);
    expect(SWEEP_RGB).toEqual([167, 139, 250]);                                            // = SWEEP_COLOUR #a78bfa
  });
});

describe("v5.25.7 chart / panel agreement and the two toggles", () => {
  const line = (now: number) => ({ slope_per_bar: 0, anchor_ts: 1, intercept: now, value_last_bar: now, value_now: now, touches: [] });
  const CH = (id: string): Channel => ({ id, tf: "H1", upper: line(3740), lower: line(3700), width: 40, width_drift: 0, touches: 6, start_ts: 1, end_ts: 2,
    status: "INSIDE", breakout: null, atr: 10 });
  it("the chart draws exactly what the Channels panel lists, at any distance", () => {
    const c = [CH("a")];
    for (const price of [3715, 3720, 3725, 3685, 4000]) {
      expect(channelView(c, price).inside).toHaveLength(1);
      expect(chartChannels(c, price)).toHaveLength(1);
    }
  });
  it("both toggles default ON, persist independently", () => {
    const store: Record<string, string> = {};
    (globalThis as unknown as { localStorage: Storage }).localStorage = { getItem: (k: string) => store[k] ?? null,
      setItem: (k: string, v: string) => { store[k] = v; }, removeItem: () => undefined, clear: () => undefined, key: () => null, length: 0 } as Storage;
    expect(readShowSweeps()).toBe(true); expect(readShowChannels()).toBe(true);
    writeShowSweeps(false);
    expect(store[SWEEP_CHART_KEY]).toBe("0"); expect(readShowSweeps()).toBe(false); expect(readShowChannels()).toBe(true);
    writeShowChannels(false); expect(store[CHANNEL_CHART_KEY]).toBe("0"); expect(readShowChannels()).toBe(false);
    writeShowSweeps(true); writeShowChannels(true);
    expect(readShowSweeps() && readShowChannels()).toBe(true);
  });
  it("the overlay strip shows both switches side by side, reflecting their state", () => {
    const on = renderToStaticMarkup(<OverlayToggles channels sweeps onChannels={() => undefined} onSweeps={() => undefined} />);
    expect(on.indexOf("Channels")).toBeGreaterThan(-1); expect(on.indexOf("Channels")).toBeLessThan(on.indexOf("Sweeps"));
    expect((on.match(/checked/g) ?? []).length).toBe(2);
    const off = renderToStaticMarkup(<OverlayToggles channels={false} sweeps onChannels={() => undefined} onSweeps={() => undefined} />);
    expect((off.match(/checked/g) ?? []).length).toBe(1);
    expect(renderToStaticMarkup(<OverlayToggles channels sweeps />)).toBe("");
  });
});
