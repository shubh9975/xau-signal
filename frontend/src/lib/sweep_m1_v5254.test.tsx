import { describe, expect, it } from "vitest";
import { chartSweeps, groupSweeps } from "./sweeps";
import { shadowCandleTime } from "./shadow";
import type { PaperTradeView } from "./api";
import type { Sweep } from "./types";

const SW = (tf: string, id: string, o: Partial<Sweep> = {}): Sweep => ({
  id, kind: "liquidity_sweep", type: "bearish", tf, bias: "SELL", side_liquidity: "buy-side (swing high)", level: 3633, pivot_ts: 1,
  sweep_ts: 900, confirm_ts: 900, confirm_close_ts: 1800, extreme: 3635, penetration: 2, penetration_atr: 0.4, tolerance: 2.5,
  bars_to_confirm: 1, age_bars: 0, expires_in_bars: 24, status: "active", role: "context", counts: false, creates_trade: false,
  zone_id: null, zone_tf: null, zone_top: null, zone_bottom: null, marked_level: null, confluence: false, note: "", ...o });

describe("v5.25.4 M1 sweeps in the sweep display only", () => {
  it("an M1 sweep is listed as a LOWER timeframe under every chart timeframe, never selected", () => {
    const all = [SW("M1", "m1"), SW("M5", "m5"), SW("H1", "h1")];
    for (const tf of ["M5", "M15", "H1", "D1"]) {
      const g = groupSweeps(all, tf);
      expect(g.lower.map((s) => s.id)).toContain("m1");
      expect(g.selected.map((s) => s.id)).not.toContain("m1");
    }
    expect(groupSweeps(all, "M5").lower.map((s) => s.id)).toEqual(["m1"]);
  });
  it("lower timeframes sort highest first, so M1 comes after M5", () => {
    expect(groupSweeps([SW("M1", "m1"), SW("M5", "m5")], "M15").lower.map((s) => s.id)).toEqual(["m5", "m1"]);
  });
  it("M1 sweeps are never drawn on the chart (only the selected and higher timeframes are)", () => {
    expect(chartSweeps([SW("M1", "m1"), SW("M5", "m5")], "M5").map((s) => s.id)).toEqual(["m5"]);
    expect(chartSweeps([SW("M1", "m1")], "M1")).toHaveLength(1);                    // M1 is not a chart timeframe anyway
  });
  it("a shadow M1 sweep trade shows its candle time (open = close minus 60 s)", () => {
    const t = { opened_ts: 1795312860, tf: "M1" } as unknown as PaperTradeView;
    expect(shadowCandleTime(t)).toBe("11-22 02:00 UTC");
  });
});
