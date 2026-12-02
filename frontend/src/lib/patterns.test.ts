import { describe, expect, it } from "vitest";
import { isConfirmed, lifecycleLabel, patternState } from "./patterns";
import type { Pattern } from "./types";

const P = (status: Pattern["status"], entry_state: Pattern["entry_state"] = "FORMING"): Pattern => ({
  type: "DOUBLE_TOP", tf: "H1", direction: "SELL", status, neckline: 3680, key_prices: {}, pivot_ts: [],
  at_zone: null, entry_state,
});

describe("patterns: one state each, forming never an alert", () => {
  it("only a close beyond the neckline is confirmed", () => {
    expect(isConfirmed(P("FORMING"))).toBe(false);
    expect(isConfirmed(P("POTENTIAL"))).toBe(false);
    expect(isConfirmed(P("FALSE"))).toBe(false);
    expect(isConfirmed(P("CONFIRMED", "WAIT_PULLBACK"))).toBe(true);
    expect(isConfirmed(P("CONFIRMED", "AT_NECKLINE"))).toBe(true);
  });
  it("every pattern has exactly one lifecycle label", () => {
    expect(lifecycleLabel(P("FORMING"))).toBe("FORMING");
    expect(lifecycleLabel(P("POTENTIAL"))).toBe("FORMING");
    expect(lifecycleLabel(P("CONFIRMED"))).toBe("CONFIRMED");
    expect(lifecycleLabel(P("FALSE"))).toBe("FALSE");
  });
  it("a FALSE pattern says it is invalidated, never confirmed or forming", () => {
    const f = { ...P("FALSE"), note: "invalidated: closed above 3,701.00 before the neckline broke" };
    expect(patternState(f)).toMatch(/^invalidated/);
    expect(patternState(f)).not.toMatch(/confirmed|forming/);
  });
  it("a FORMING pattern names the close still needed", () => {
    const f = { ...P("FORMING"), needs_close: "15m close below 3,679.50" };
    expect(patternState(f)).toBe("forming — needs 15m close below 3,679.50");
  });
  it("a forming pattern never reads as confirmed or broken", () => {
    for (const s of ["FORMING", "POTENTIAL"] as const) {
      const t = patternState(P(s));
      expect(t).toBe("forming");
    }
    expect(patternState(P("CONFIRMED", "WAIT_PULLBACK"))).toMatch(/^neckline broken/);
    expect(patternState(P("CONFIRMED", "WAIT_PULLBACK"))).not.toMatch(/forming/);
    expect(patternState(P("CONFIRMED", "AT_NECKLINE"))).toMatch(/price back at the neckline/);
  });
});
