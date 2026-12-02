import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SweepTag } from "../components/Sweeps";
import { sweepBehind } from "./sweeps";
import type { LiveSignal, Sweep } from "./types";

const TF = 900;                                   // M15
const CONFIRM = 10_000;
const SW = (o: Partial<Sweep> = {}): Sweep => ({
  id: "sweep-bearish-M15-1", kind: "liquidity_sweep", type: "bearish", tf: "M15", bias: "SELL", side_liquidity: "buy-side (swing high)",
  level: 3633, pivot_ts: 1, sweep_ts: CONFIRM - TF, confirm_ts: CONFIRM, confirm_close_ts: CONFIRM + TF, extreme: 3635, penetration: 2,
  penetration_atr: 0.4, tolerance: 2.5, bars_to_confirm: 2, age_bars: 0, expires_in_bars: 24, valid_until_ts: CONFIRM + 24 * TF,
  status: "active", role: "context", counts: false, creates_trade: false,
  zone_id: null, zone_tf: null, zone_top: null, zone_bottom: null, marked_level: null, confluence: false, note: "", ...o });
const LIVE = (ts: number, o: Partial<LiveSignal> = {}): LiveSignal => ({
  id: "l1", area_id: "a", zone_top: 3640, zone_bottom: 3631, zone_tf: "H1", source: "ZONE", members: [], first_touch_ts: 1, last_touch_ts: 2,
  at_zone_now: true, ladder: [], conflict: false, state: "CONFIRMED", side: "SELL", confidence: 70, conf_label: "HIGH", tf: "M15", ts,
  tradeable: true, counts: true, ...o }) as unknown as LiveSignal;

describe("v5.25.4 sweep badge window = the sweep's whole active life (context only)", () => {
  it("a pin confirming 3 to 10 bars after the sweep still gets the badge", () => {
    for (const k of [0, 1, 3, 4, 5, 7, 10]) {
      const html = renderToStaticMarkup(<SweepTag sweeps={[SW()]} live={[LIVE(CONFIRM + k * TF)]} />);
      expect(html, `${k} bars after`).toContain("data-sweep-badge");
      expect(html).toContain("context only");
    }
  });
  it("the window ends at confirm_ts + expiry_bars x TF and starts at the sweep bar", () => {
    const end = CONFIRM + 24 * TF;
    expect(sweepBehind(LIVE(end), [SW()])).not.toBeNull();
    expect(sweepBehind(LIVE(end + TF), [SW()])).toBeNull();
    expect(sweepBehind(LIVE(CONFIRM - 2 * TF), [SW()])).toBeNull();            // before the sweep bar
  });
  it("falls back to the 1-2 bar window when an older payload has no valid_until_ts", () => {
    const old = SW({ valid_until_ts: undefined });
    expect(sweepBehind(LIVE(CONFIRM), [old])).not.toBeNull();
    expect(sweepBehind(LIVE(CONFIRM + 3 * TF), [old])).toBeNull();
  });
  it("needs the same timeframe, the same side and the swept level inside the signal's zone band", () => {
    const t = CONFIRM + 5 * TF;
    expect(sweepBehind(LIVE(t, { tf: "H1" }), [SW()])).toBeNull();
    expect(sweepBehind(LIVE(t, { side: "BUY" }), [SW()])).toBeNull();
    expect(sweepBehind(LIVE(t, { zone_top: 3700, zone_bottom: 3690 }), [SW()])).toBeNull();      // a different level
    expect(sweepBehind(LIVE(t, { zone_top: 3636, zone_bottom: 3634 }), [SW()])).not.toBeNull();  // within the 2.5 tolerance
    expect(sweepBehind(LIVE(t), [SW({ status: "expired" })])).toBeNull();
  });
  it("stays context only: the sweep carries no trade, count or score fields", () => {
    const w = SW();
    expect([w.counts, w.creates_trade, w.role]).toEqual([false, false, "context"]);
    expect(Object.keys(w)).not.toContain("confidence");
    expect(Object.keys(w)).not.toContain("score");
  });
});
