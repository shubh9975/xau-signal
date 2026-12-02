import { describe, expect, it } from "vitest";
import { chartSweeps, groupSweeps, sweepBehind, sweepContext, sweepDetail, sweepTitle } from "./sweeps";
import type { LiveSignal, Sweep } from "./types";

const S = (o: Partial<Sweep> = {}): Sweep => ({
  id: "sweep-bearish-M15-1", kind: "liquidity_sweep", type: "bearish", tf: "M15", bias: "SELL", side_liquidity: "buy-side (swing high)",
  level: 3633, pivot_ts: 1, sweep_ts: 2, confirm_ts: 2, confirm_close_ts: 902, extreme: 3636.5, penetration: 3.5, penetration_atr: 0.7,
  tolerance: 5, bars_to_confirm: 1, age_bars: 0, expires_in_bars: 24, status: "active", role: "context", counts: false,
  creates_trade: false, zone_id: null, zone_tf: null, zone_top: null, zone_bottom: null, marked_level: null, confluence: false,
  note: "", ...o });

describe("sweep display helpers", () => {
  const all = [S({ id: "m5", tf: "M5", confirm_close_ts: 5 }), S({ id: "m15", tf: "M15" }), S({ id: "h1", tf: "H1" }),
    S({ id: "d1", tf: "D1" }), S({ id: "old", tf: "M15", status: "expired" })];
  it("selected timeframe first, higher TFs as context, lower TFs last; inactive ones never shown", () => {
    const g = groupSweeps(all, "M15");
    expect(g.selected.map((s) => s.id)).toEqual(["m15"]);
    expect(g.higher.map((s) => s.id)).toEqual(["d1", "h1"]);        // highest first
    expect(g.lower.map((s) => s.id)).toEqual(["m5"]);
  });
  it("chart lines = selected + higher timeframes (higher-TF sweeps stay visible on a lower TF; lower TFs are not drawn)", () => {
    expect(chartSweeps(all, "M15").map((s) => s.id)).toEqual(["m15", "d1", "h1"]);
    expect(chartSweeps(all, "D1").map((s) => s.id)).toEqual(["d1"]);
    expect(chartSweeps(undefined, "M15")).toEqual([]);
  });
  it("text labels carry the timeframe and say sweeps are context only", () => {
    expect(sweepTitle(S())).toBe("M15 bearish sweep ▼");
    expect(sweepTitle(S({ type: "bullish", tf: "H4" }))).toBe("H4 bullish sweep ▲");
    expect(sweepDetail(S())).toContain("above 3633.00");
    expect(sweepContext(S())).toContain("never a COUNTS trade");
    expect(sweepContext(S({ confluence: true, zone_id: "z", zone_tf: "H1", zone_top: 3640, zone_bottom: 3631 }))).toContain("not a new signal");
  });
});

describe("sweep matching mirrors the backend", () => {
  it("a sweep with a missing status counts as active, like backend sweep_matches", () => {
    const w = S();
    delete (w as Partial<Sweep>).status;
    const live = { side: "SELL", ts: 2, tf: "M15", zone_top: 3640, zone_bottom: 3631 } as LiveSignal;
    expect(sweepBehind(live, [w])).toBe(w);
  });
});
