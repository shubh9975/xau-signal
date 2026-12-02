import { describe, expect, it } from "vitest";
import { isOlderSnapshot } from "./store";
import { chartPoolMarks } from "./poolMarks";
import type { LiquidityPool } from "./types";

const at = (generated_at: number, seq: number) => ({ generated_at, seq });

describe("M10: the snapshot guard never goes backwards", () => {
  const cur = at(1000, 50);
  it("refuses an older engine time whatever its sequence number", () => {
    expect(isOlderSnapshot(cur, at(999, 49))).toBe(true);
    expect(isOlderSnapshot(cur, at(999, 50))).toBe(true);   // the old AND guard accepted these two
    expect(isOlderSnapshot(cur, at(999, 51))).toBe(true);
  });
  it("uses the sequence number only to break a tie", () => {
    expect(isOlderSnapshot(cur, at(1000, 49))).toBe(true);
    expect(isOlderSnapshot(cur, at(1000, 50))).toBe(false); // same pass re-read (new feed status)
    expect(isOlderSnapshot(cur, at(1000, 51))).toBe(false);
  });
  it("accepts a newer pass after a server restart reset the sequence", () => {
    expect(isOlderSnapshot(cur, at(1001, 1))).toBe(false);
  });
});

describe("M6: an old swept pool is drawn even when price sits back beyond its level", () => {
  const pool: LiquidityPool = {
    id: "pool-high-H1-1", kind: "liquidity_pool", tf: "H1", type: "high", side_liquidity: "buy-side (resting high)", level: 120,
    pivot_ts: 1, touches: 1, status: "SWEPT", sweep_id: null, swept_ts: 2, age_bars: 90, distance: -0.4, role: "context",
    counts: false, creates_trade: false,
  };
  it("keeps the SWEPT tag", () => {
    expect(chartPoolMarks([pool], "H1").map((m) => [m.level, m.swept, m.label.endsWith("SWEPT")])).toEqual([[120, true, true]]);
  });
});
