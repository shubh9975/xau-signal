import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import appSrc from "../App.tsx?raw";
import chartSrc from "../chart/PriceChart.tsx?raw";
import primSrc from "../chart/ZonesPrimitive.ts?raw";
import { readShowIct } from "./channelToggle";
import { bosVisible, chartBosMarks, chartFvgMarks, fvgTfs, ICT_RGB, ICT_TFS } from "./ict";
import { chartPoolMarks, poolLabel } from "./poolMarks";
import { bosLine, LiquidityCard, liquidityBadge, poolLine } from "../components/Liquidity";
import { OverlayToggles } from "../components/OverlayToggles";
import type { Bos, Candle, Fvg, LiquidityPool } from "./types";

const TFS = [...ICT_TFS];
const FVG = (tf: string, o: Partial<Fvg> = {}): Fvg => ({ id: `g-${tf}-${o.distance ?? 1}-${o.direction ?? "b"}`, kind: "fvg", tf, direction: "bullish", top: 105, bottom: 100,
  start_ts: 1000, mid_ts: 1300, confirm_ts: 1600, status: "open", filled_ts: null, filled_pct: 0, distance: 1, role: "context", counts: false, creates_trade: false, ...o });
const BOS = (tf: string, o: Partial<Bos> = {}): Bos => ({ id: `b-${tf}-${o.break_ts ?? 5}`, kind: "bos", tf, direction: "bullish", level: 110, swing_ts: 1000, break_ts: 2000,
  break_close_ts: 2300, close: 111, age_bars: 1, role: "context", counts: false, creates_trade: false, ...o });
const POOL = (tf: string, o: Partial<LiquidityPool> = {}): LiquidityPool => ({ id: `p-${tf}`, kind: "liquidity_pool", tf, type: "high", side_liquidity: "", level: 130, pivot_ts: 1,
  touches: 1, status: "RESTING", sweep_id: null, swept_ts: null, age_bars: 5, distance: 3, role: "context", counts: false, creates_trade: false, liquidity: "external", ...o });

describe("External / Internal pool tags", () => {
  it("names the side on the chart tag and in the panel", () => {
    expect(poolLabel(POOL("M30"))).toBe("30m LIQ ↑ EXT");
    expect(poolLabel(POOL("M30", { type: "low", liquidity: "internal", touches: 2 }))).toBe("30m LIQ ↓ INT ×2");
    expect(poolLabel(POOL("M30", { liquidity: undefined }))).toBe("30m LIQ ↑");        // older server
    expect(poolLine(POOL("H1", { liquidity: "internal", status: "SWEPT" }))).toBe("↑ 130.00 · Internal · SWEPT");
    expect(chartPoolMarks([POOL("H1")], "M5")[0]!.label).toBe("1h LIQ ↑ EXT");
  });
});

describe("chart filtering: FVG = selected + next timeframe; BOS / CHoCH and pools = selected and higher", () => {
  it.each(TFS.map((t, i) => [t, i] as const))("%s chart: FVG from it and the next up; BOS and pools from it and above", (tf, i) => {
    const want = TFS.slice(i).sort();
    expect(chartFvgMarks(TFS.map((t) => FVG(t)), tf).map((m) => m.tf).sort()).toEqual(TFS.slice(i, i + 2).sort());
    expect(fvgTfs(tf)).toEqual(TFS.slice(i, i + 2));
    expect(chartBosMarks(TFS.map((t) => BOS(t)), tf).map((m) => m.tf).sort()).toEqual(want);
    expect(chartPoolMarks(TFS.map((t) => POOL(t)), tf).map((m) => m.tf).sort()).toEqual(want);
    expect(chartFvgMarks([FVG(tf)], tf)[0]!.selected).toBe(true);
  });
  it("draws open gaps only; the next timeframe up shows its nearest per direction; nothing from two or more up", () => {
    const g = [FVG("M15", { distance: 9 }), FVG("M15", { distance: 2 }), FVG("M15", { distance: 4, direction: "bearish" }), FVG("M15", { status: "filled", distance: 0 }),
      FVG("M5", { distance: 7 }), FVG("M5", { distance: 8 }), FVG("M30", { distance: 0 }), FVG("H1", { distance: 0 }), FVG("W1", { distance: 0 })];
    expect(chartFvgMarks(g, "M5").map((m) => m.id)).toEqual(["g-M15-2-b", "g-M15-4-bearish", "g-M5-7-b", "g-M5-8-b"]);
    expect(chartFvgMarks(g, "M5")[0]!.label).toBe("15m FVG ↑");
    const b = [BOS("H1", { break_ts: 10 }), BOS("H1", { break_ts: 20 }), BOS("M5", { break_ts: 5 }), BOS("M5", { break_ts: 6 })];
    expect(chartBosMarks(b, "M5").map((m) => m.id)).toEqual(["b-H1-20", "b-M5-6", "b-M5-5"]);
    expect(chartBosMarks([BOS("M30", { direction: "bearish" })], "M5")[0]!.label).toBe("30m BOS ↓");
  });
  it("labels counter-trend breaks CHoCH on the chart and in the panel", () => {
    const m = chartBosMarks([BOS("H1", { kind: "choch", direction: "bearish" })], "M5")[0]!;
    expect([m.label, m.choch]).toEqual(["1h CHoCH ↓", true]);
    expect(chartBosMarks([BOS("H1")], "M5")[0]!.choch).toBe(false);
    expect(bosLine(BOS("H1", { kind: "choch" }))).toContain("CHoCH ↑ bullish · broke 110.00");
    expect(primSrc).toContain("ctx.setLineDash(m.choch ? [5, 3] : []);");
  });
  it("shows a pool swept after the sweep lookback as SWEPT, and leaves normal swept pools to the SWP marker", () => {
    const rows = [POOL("H1", { id: "old", status: "SWEPT", sweep_id: null }), POOL("H1", { id: "young", status: "SWEPT", sweep_id: "sweep-x" }), POOL("H1", { id: "rest", distance: 9 })];
    expect(chartPoolMarks(rows, "H1").map((m) => [m.id, m.swept, m.label])).toEqual([["rest", false, "1h LIQ ↑ EXT"], ["old", true, "1h LIQ ↑ EXT SWEPT"]]);
    expect(chartPoolMarks(rows, "M5").map((m) => m.id)).toEqual(["rest", "old"]);
    expect(chartPoolMarks(rows, "H4")).toEqual([]);
    expect(chartPoolMarks(rows, "H1", false)).toEqual([]);
  });
  it("has its own toggle (default on), one colour per timeframe, and nothing before the loaded history", () => {
    expect(chartFvgMarks([FVG("H1")], "M5", false)).toEqual([]);
    expect(chartBosMarks([BOS("H1")], "M5", false)).toEqual([]);
    expect(readShowIct()).toBe(true);
    expect(new Set(TFS.map((t) => ICT_RGB[t]!.join(","))).size).toBe(7);
    const html = renderToStaticMarkup(<OverlayToggles channels sweeps ict onChannels={() => {}} onSweeps={() => {}} onIct={() => {}} />);
    expect(html).toContain("data-toggle-ict"); expect(html).toContain("FVG · BOS");
    const candles = [{ t: 5000 }, { t: 5300 }] as Candle[];
    expect(bosVisible(chartBosMarks([BOS("M5", { break_ts: 2000 })], "M5")[0]!, candles)).toBe(false);
    expect(chartSrc).toContain("chartFvgMarks(snapshot?.fvgs, tf, showIct)");
    expect(chartSrc).toContain("chartBosMarks(snapshot?.bos, tf, showIct)");
    expect(primSrc).toContain("for (const m of d.fvgs ?? [])");
    expect(primSrc).toContain("ictTag(m.label");
  });
});

describe("Liquidity panel", () => {
  it("lists every timeframe 5m..W with pools, FVGs (open / filled) and BOS", () => {
    const html = renderToStaticMarkup(<LiquidityCard chartTf="H1" pools={[POOL("H1")]} fvgs={[FVG("H1", { filled_pct: 40 }), FVG("H4", { status: "filled", direction: "bearish" })]} bos={[BOS("D1", { direction: "bearish" })]} />);
    for (const tf of TFS) expect(html).toContain(`data-liq-tf="${tf}"`);
    expect(html).not.toContain('data-liq-tf="M1"');
    for (const t of ["Context only", "↑ 130.00 · External · RESTING", "↑ bullish 100.00–105.00 · open (40% filled)", "↓ bearish 100.00–105.00 · filled", "BOS ↓ bearish · broke 110.00"]) expect(html).toContain(t);
    expect(html).toMatch(/data-liq-tf="H1" data-selected="true"/);
    expect(liquidityBadge([POOL("H1")], [FVG("H1")])).toBe("1 pools · 1 open FVG");
    expect(liquidityBadge()).toBe("none");
    expect(appSrc).toContain("<LiquidityCard pools={snap?.liquidity_pools} fvgs={snap?.fvgs} bos={snap?.bos} chartTf={tf} />");
  });
});
