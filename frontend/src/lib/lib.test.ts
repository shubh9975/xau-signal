import { describe, expect, it } from "vitest";
import { backoff } from "./api";
import { applyCandleEvent, applyTick } from "./candles";
import { scoreCandle } from "./score";
import { barIndexAt, barOpen, ordinal } from "./time";
import type { Candle } from "./types";

const C = (t: number, o: number, h: number, l: number, c: number, closed = true): Candle => ({ t, o, h, l, c, closed });

describe("time", () => {
  it("aligns weekly bars to Monday 00:00 UTC exactly like the backend", () => {
    const wed = Date.UTC(2026, 10, 18, 15) / 1000; // Wed 18 Nov 2026 15:00 UTC
    expect(new Date(barOpen(wed, "W1") * 1000).toISOString()).toBe("2026-11-16T00:00:00.000Z");
    expect(barOpen(wed, "H4") % 14400).toBe(0);
    expect(new Date(barOpen(wed, "D1") * 1000).toISOString()).toBe("2026-11-18T00:00:00.000Z");
  });

  it("maps any timestamp to its containing bar (cross-timeframe touches)", () => {
    const cs = [C(0, 1, 1, 1, 1), C(900, 1, 1, 1, 1), C(1800, 1, 1, 1, 1)];
    expect(barIndexAt(cs, -5)).toBe(-1);
    expect(barIndexAt(cs, 0)).toBe(0);
    expect(barIndexAt(cs, 1799)).toBe(1);
    expect(barIndexAt(cs, 99999)).toBe(2);
  });

  it("writes touch ordinals like the reference chart", () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22].map(ordinal)).toEqual(
      ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd"]);
  });
});

describe("candle score (PDF rule C3, same as backend)", () => {
  const pct = (lower: number, body: number, upper: number, green: boolean) => {
    const b0 = 100 + lower;
    const b1 = b0 + body;
    return scoreCandle({ o: green ? b0 : b1, c: green ? b1 : b0, l: 100, h: b1 + upper });
  };
  it.each([
    [50, 30, 20, true, 80], [20, 30, 50, false, 20], [50, 50, 0, false, 50], [80, 20, 0, false, 80],
    [70, 30, 0, false, 70], [70, 30, 0, true, 100], [5, 20, 75, false, 5],
  ])("lower %i body %i upper %i green %s → %i%% buyers", (l, b, u, g, exp) => {
    expect(pct(l, b, u, g).buy).toBeCloseTo(exp, 5);
  });
});

describe("live candles", () => {
  it("updates the forming bar and rolls a new one at the boundary", () => {
    let cs = [C(0, 10, 11, 9, 10.5, false)];
    cs = applyTick(cs, "M5", 120, 12);
    expect(cs).toHaveLength(1);
    expect(cs[0]).toMatchObject({ h: 12, c: 12, closed: false });
    cs = applyTick(cs, "M5", 300, 11.5);
    expect(cs).toHaveLength(2);
    expect(cs[0]!.closed).toBe(true);
    expect(cs[1]).toMatchObject({ t: 300, o: 11.5, closed: false });
    expect(applyTick(cs, "M5", 100, 99)).toBe(cs); // late tick for an old bar is ignored
  });

  it("server candle events overwrite local bars", () => {
    const cs = [C(0, 10, 11, 9, 10), C(300, 10, 12, 10, 11, false)];
    const out = applyCandleEvent(cs, { tf: "M5", closed: C(300, 10, 12.5, 9.8, 11.2), forming: C(600, 11.2, 11.2, 11.2, 11.2, false) });
    expect(out.map((c) => c.t)).toEqual([0, 300, 600]);
    expect(out[1]!.h).toBe(12.5);
  });
});

describe("reconnect backoff", () => {
  it("grows exponentially, never exceeds the cap and is never zero", () => {
    for (let a = 0; a < 12; a++) {
      const d = backoff(a);
      expect(d).toBeGreaterThan(0);
      expect(d).toBeLessThanOrEqual(15000);
      expect(d).toBeGreaterThanOrEqual(Math.min(15000, 500 * 2 ** a) / 2);
    }
  });
});

describe("zone chart (zones only)", () => {
  const z = (o: object) => ({ id: "z", tf: "H1", role: "SUPPORT", state: "VALID", top: 3853, bottom: 3841, mid: 3847,
    touches: 3, touch_ts: [1, 2, 3], touch_list: [{ n: 1, ts: 1, price: 3841, from_side: "above", poke: false }],
    live_touch: null, pokes: 0, breaks: 0, flipped: false, born: "SUPPORT", nest_depth: 1, parent_id: null,
    strength: 50, first_touch_ts: 1, style: "solid", ...o }) as never;
  it("labels a band with its range, timeframe and touch count", async () => {
    const { zoneLabel } = await import("../chart/ZonesPrimitive");
    expect(zoneLabel(z({}))).toBe("3,841.00–3,853.00 · 1h · 3x");
  });
  it("never draws a broken support as support (SBR / RBS)", async () => {
    const { zoneKind } = await import("../chart/ZonesPrimitive");
    expect(zoneKind(z({}))).toBe("SUPPORT");
    expect(zoneKind(z({ flipped: true, role: "RESISTANCE" }))).toBe("SBR");
    expect(zoneKind(z({ born: "RESISTANCE", flipped: true, role: "SUPPORT" }))).toBe("RBS");
    expect(zoneKind(z({ born: "RESISTANCE" }))).toBe("RESISTANCE");
  });
  it("finds the nearest zone above and below price to keep in view", async () => {
    const { nearestZones } = await import("../chart/PriceChart");
    const zs = [z({ id: "a", top: 3700, bottom: 3690 }), z({ id: "b", top: 3800, bottom: 3790 }),
      z({ id: "c", top: 4100, bottom: 4090 }), z({ id: "d", top: 4020, bottom: 4010 })];
    const r = nearestZones(zs, 3950);
    expect((r.below as { id: string }).id).toBe("b");
    expect((r.above as { id: string }).id).toBe("d");
  });
});

import { buildRungs, ladderRows, runningSentence } from "./ladder";
import type { Zone } from "./types";

const Z = (id: string, tf: Zone["tf"], bottom: number, top: number, touches = 3): Zone => ({
  id, tf, role: "SUPPORT", state: "VALID", top, bottom, mid: (top + bottom) / 2, touches, touch_ts: [], touch_list: [],
  pokes: 0, breaks: 0, flipped: false, nest_depth: 1, parent_id: null, strength: 50, first_touch_ts: 0, style: "solid",
});

describe("zone ladder", () => {
  const zones = [Z("a", "W1", 3366.39, 3451.62), Z("b", "M30", 3790, 3796), Z("c", "H1", 3788, 3797), Z("d", "H4", 3649, 3674.5)];
  const marked = [{ tf: "W1", top: 3501.5, bottom: 3501.5, label: "" }, { tf: "W1", top: 3402.588, bottom: 3402.588, label: "" }];
  it("shows an area marked on two timeframes once", () => {
    const r = buildRungs(zones, [], 3528);
    expect(r.filter((x) => x.bottom > 3780).length).toBe(1);
    expect(r.find((x) => x.bottom > 3780)!.tfs.sort()).toEqual(["H1", "M30"]);
  });
  it("folds a marked level that sits inside a zone into that zone; keeps the other as its own rung", () => {
    const r = buildRungs(zones, marked, 3528);
    expect(r.find((x) => x.markedPrices.includes(3402.588))?.marked).toBe(false);   // inside the 3,366–3,451 W zone
    expect(r.find((x) => x.marked)?.top).toBe(3501.5);
  });
  it("gives above/below per timeframe and a running sentence with $ distances", () => {
    const { rows, sentence } = ladderRows(zones, marked, 3528);
    const wRow = rows.find((x) => x.label === "W")!;
    expect(wRow.pair.below?.top).toBe(3451.62);                       // the W ZONE, never your marked 3,501.50
    expect(wRow.pair.below?.marked).toBe(false);
    expect(wRow.pair.above).toBeUndefined();
    expect(wRow.extras.map((m) => m.top)).toEqual([3501.5, 3402.588]); // marked levels ride along as extra info
    expect(rows.find((x) => x.label === "All")!.pair.below?.top).toBe(3501.5);   // overall row still sees them
    expect(rows.find((x) => x.label === "4h")!.pair.above?.bottom).toBe(3649);
    expect(sentence).toContain("$27 above your marked 3,501.50");
    expect(runningSentence([], 3528)).toBe("no zone near price yet");
  });
});

import { popupBias, popupState } from "./patterns";
import type { Pattern } from "./types";

describe("pattern pop-up wording", () => {
  const P = (status: Pattern["status"], es: Pattern["entry_state"], direction: Pattern["direction"] = "SELL"): Pattern => ({
    type: "DOUBLE_TOP", tf: "M30", direction, status, neckline: 3500, key_prices: {}, pivot_ts: [], at_zone: null, entry_state: es });
  it("uses the three requested states", () => {
    expect(popupState(P("FORMING", "FORMING"))).toBe("Forming");
    expect(popupState(P("CONFIRMED", "WAIT_PULLBACK"))).toBe("Neckline Broken — Awaiting Pullback");
    expect(popupState(P("CONFIRMED", "ENTRY_CONFIRMED"))).toBe("Pullback at Neckline — Entry Ready");
    expect(popupState(P("FALSE", "FORMING"))).toBe("Invalidated");
    expect(popupBias(P("CONFIRMED", "WAIT_PULLBACK"))).toBe("Bearish (SELL)");
  });
});

import { zoneVisible } from "../chart/PriceChart";
import { zoneLabel, ZONE_COL, zoneKind } from "../chart/ZonesPrimitive";

describe("chart zone filter and band colours", () => {
  const zs = [Z("a", "H1", 3841.13, 3853.62), Z("b", "H4", 3719.19, 3723.73), Z("c", "D1", 3381.27, 3408.83)];
  it("All shows every timeframe; a timeframe shows only its own zones", () => {
    expect(zs.filter((z) => zoneVisible(z, null)).length).toBe(3);
    expect(zs.filter((z) => zoneVisible(z, "H4")).map((z) => z.id)).toEqual(["b"]);
    expect(zs.filter((z) => zoneVisible(z, "M5")).length).toBe(0);     // 5m has no zones of its own (uses the 1h zone)
  });
  it("support is green, resistance is red, no yellow on zone bands; label has range, timeframe, touches", () => {
    expect(ZONE_COL.SUPPORT).toEqual(ZONE_COL.RBS);
    expect(ZONE_COL.RESISTANCE).toEqual(ZONE_COL.SBR);
    expect(ZONE_COL.SUPPORT[1]).toBeGreaterThan(ZONE_COL.SUPPORT[0]);          // green channel dominates
    expect(ZONE_COL.RESISTANCE[0]).toBeGreaterThan(ZONE_COL.RESISTANCE[1]);    // red channel dominates
    expect(ZONE_COL.MARKED).toEqual([232, 184, 74]);                           // marked levels stay gold
    expect(zoneLabel(zs[0]!)).toBe("3,841.13–3,853.62 · 1h · 3x");
    expect(zoneKind(zs[0]!)).toBeDefined();
  });
});
