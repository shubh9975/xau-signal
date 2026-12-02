import { describe, expect, it, vi } from "vitest";
import { chartPoolMarks, poolLabel, poolX0, POOL_RGB } from "./poolMarks";
import { SWEEP_RGB } from "./sweepMarks";
import { CH_DOWN, CH_INSIDE, CH_UP } from "./channelLines";
import { FRESH_POLL_DOWN_MS, FRESH_POLL_OPEN_MS, WS_BACKOFF_BASE_MS, WS_BACKOFF_MAX_MS, freshInterval } from "./cadence";
import { backoff } from "./api";
import { ZONE_COL } from "../chart/ZonesPrimitive";
import type { Candle, LiquidityPool } from "./types";

const P = (tf: string, type: "high" | "low", level: number, o: Partial<LiquidityPool> = {}): LiquidityPool => ({
  id: `pool-${type}-${tf}-${level}`, kind: "liquidity_pool", tf, type, side_liquidity: type === "high" ? "buy-side (resting high)" : "sell-side (resting low)",
  level, pivot_ts: 1000, touches: 1, status: "RESTING", sweep_id: null, swept_ts: null, age_bars: 10, distance: type === "high" ? level - 3640 : level - 3640,
  role: "context", counts: false, creates_trade: false, ...o });
const bars = (n: number, t0: number, sec: number): Candle[] => Array.from({ length: n }, (_, i) => ({ t: t0 + i * sec, o: 1, h: 2, l: 0, c: 1, closed: true }));

describe("v5.25.7 resting liquidity pool marks on the chart", () => {
  it("tags use the app's timeframe labels: LIQ ↑ for a resting high, LIQ ↓ for a resting low, ×N for equal highs / lows", () => {
    expect(poolLabel({ tf: "M30", type: "high", touches: 1 })).toBe("30m LIQ ↑");
    expect(poolLabel({ tf: "M30", type: "low", touches: 1 })).toBe("30m LIQ ↓");
    expect(poolLabel({ tf: "H1", type: "high", touches: 2 })).toBe("1h LIQ ↑ ×2");
    expect(poolLabel({ tf: "M5", type: "low", touches: 1 })).toBe("5m LIQ ↓");
    expect(poolLabel({ tf: "D1", type: "high", touches: 3 })).toBe("D LIQ ↑ ×3");
  });
  it("only RESTING pools are drawn; a SWEPT pool is already its SWP marker", () => {
    const all = [P("M30", "high", 3672), P("M30", "high", 3689, { status: "SWEPT", sweep_id: "s", swept_ts: 5 })];
    expect(chartPoolMarks(all, "M30").map((m) => m.level)).toEqual([3672]);
  });
  it("selected timeframe: every resting pool (nearest first); higher timeframes: the nearest pool per side only; lower timeframes: none", () => {
    const all = [P("M30", "high", 3680, { distance: 40 }), P("M30", "high", 3672, { distance: 32 }), P("M30", "high", 3689, { distance: 49 }),
      P("M30", "low", 3620, { distance: -20 }),
      P("H4", "high", 3800, { distance: 160 }), P("H4", "high", 3750, { distance: 110 }), P("H4", "low", 3500, { distance: -140 }),
      P("M15", "high", 3650, { distance: 10 }), P("M5", "low", 3630, { distance: -10 })];
    const m = chartPoolMarks(all, "M30");
    expect(m.filter((x) => x.tf === "M30" && x.type === "high").map((x) => x.level)).toEqual([3672, 3680, 3689]);
    expect(m.filter((x) => x.tf === "H4").map((x) => `${x.type}:${x.level}`).sort()).toEqual(["high:3750", "low:3500"]);
    expect(m.some((x) => x.tf === "M15" || x.tf === "M5")).toBe(false);
    expect(m.find((x) => x.level === 3672)!.selected).toBe(true); expect(m.find((x) => x.level === 3750)!.selected).toBe(false);
    expect(chartPoolMarks(all, "M5").some((x) => x.tf === "M5" || x.tf === "M15")).toBe(true);                 // a lower chart also sees its own + higher
  });
  it("the Sweeps toggle off, no data, and M1 pools draw nothing", () => {
    const all = [P("M30", "high", 3672)];
    expect(chartPoolMarks(all, "M30", false)).toEqual([]); expect(chartPoolMarks(undefined, "M30")).toEqual([]);
    expect(chartPoolMarks([P("M1", "high", 3672)], "M5")).toEqual([]);
  });
  it("the line starts at the swing that made the pool, clipped at the first loaded bar", () => {
    const c = bars(50, 2000, 300);
    expect(poolX0(chartPoolMarks([P("M5", "high", 3672, { pivot_ts: 2000 + 12 * 300 })], "M5")[0]!, c)).toBe(12);
    expect(poolX0(chartPoolMarks([P("M5", "high", 3672, { pivot_ts: 5 })], "M5")[0]!, c)).toBe(0);
  });
  it("styling is subtle slate, clearly distinct from SWP violet, channel cyan / emerald / rose, zone green / red and marked gold", () => {
    const dist = (a: readonly number[], b: readonly number[]) => Math.hypot(a[0]! - b[0]!, a[1]! - b[1]!, a[2]! - b[2]!);
    for (const other of [SWEEP_RGB, CH_INSIDE, CH_UP, CH_DOWN, ZONE_COL.SUPPORT, ZONE_COL.RESISTANCE, ZONE_COL.MARKED, [139, 147, 167]]) {
      expect(dist(POOL_RGB, other)).toBeGreaterThan(45);
    }
  });
});

describe("v5.25.7 fallback poll and websocket reconnect cadence", () => {
  it("the cached-snapshot poll is 5 s while the socket is down and 8 s while it is open (never the provider: no credits)", () => {
    expect(FRESH_POLL_DOWN_MS).toBe(5000); expect(FRESH_POLL_OPEN_MS).toBe(8000);
    expect(freshInterval("open")).toBe(8000);
    for (const c of ["connecting", "reconnecting", "offline", "unauthorized", "payment_required"] as const) expect(freshInterval(c)).toBe(5000);
    expect(FRESH_POLL_DOWN_MS).toBeGreaterThanOrEqual(5000); expect(FRESH_POLL_OPEN_MS).toBeLessThanOrEqual(10000);   // inside the 5-10 s window
  });
  it("reconnect ladder 0.5 s -> 8 s with jitter: never 0, never above the cap, grows then flattens", () => {
    const at = (n: number, r: number) => { const sp = vi.spyOn(Math, "random").mockReturnValue(r); const v = backoff(n, WS_BACKOFF_BASE_MS, WS_BACKOFF_MAX_MS); sp.mockRestore(); return v; };
    expect(at(0, 0)).toBe(250); expect(at(0, 1)).toBe(500);
    expect(at(1, 1)).toBe(1000); expect(at(2, 1)).toBe(2000); expect(at(3, 1)).toBe(4000); expect(at(4, 1)).toBe(8000);
    expect(at(10, 1)).toBe(8000); expect(at(10, 0)).toBe(4000);                                  // capped: was 15 s, retries never wait longer than 8 s
    for (let n = 0; n <= 12; n++) for (const r of [0, 0.5, 1]) { const v = at(n, r); expect(v).toBeGreaterThan(0); expect(v).toBeLessThanOrEqual(WS_BACKOFF_MAX_MS); }
  });
});
