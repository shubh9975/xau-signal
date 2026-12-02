import { describe, expect, it } from "vitest";
import { ladderRows } from "./ladder";
import type { Zone } from "./types";
import { zoneColor, ZONE_COL } from "../chart/ZonesPrimitive";
import { ALL_TFS, chartZones, isAllSel, nearestPerTf, nextZones, srFallback, toggleSel } from "./zoneFilter";

const Z = (id: string, tf: Zone["tf"], bottom: number, top: number, touches = 3): Zone => ({
  id, tf, role: "SUPPORT", state: "VALID", top, bottom, mid: (top + bottom) / 2, touches, touch_ts: [], touch_list: [],
  pokes: 0, breaks: 0, flipped: false, nest_depth: 0, parent_id: null, strength: 50, first_touch_ts: 0, style: "solid",
} as Zone);

describe("multi-select timeframe filter", () => {
  it("All is the default set; from All a click isolates that timeframe", () => {
    expect(isAllSel(ALL_TFS)).toBe(true);
    expect(toggleSel(ALL_TFS, "H1")).toEqual(["H1"]);
  });
  it("buttons toggle, several can be selected, and the last one cannot be deselected", () => {
    let s = toggleSel(ALL_TFS, "H1");
    s = toggleSel(s, "H4");
    expect(s).toEqual(["H1", "H4"]);
    s = toggleSel(s, "M15");
    expect(s).toEqual(["M15", "H1", "H4"]);
    s = toggleSel(s, "H4");
    expect(s).toEqual(["M15", "H1"]);
    expect(toggleSel(toggleSel(s, "H1"), "M15")).toEqual(["M15"]);          // refuses to empty the selection
  });
});

describe("nearest zone per selected timeframe", () => {
  const price = 3586.7;
  const zones = [
    Z("h1a", "H1", 3841.13, 3853.62), Z("h1b", "H1", 3300, 3320), Z("h1c", "H1", 3990, 4000),
    Z("h4a", "H4", 3638.89, 3657.67), Z("h4b", "H4", 3457.7, 3466.73), Z("d", "D1", 3374.97, 3408.83, 4),
    Z("m15", "M15", 3590, 3594),
  ];
  it("draws only the selected timeframes, nearest above and below each", () => {
    const ids = nearestPerTf(zones, ["H1", "H4"], price).map((z) => z.id).sort();
    expect(ids).toEqual(["h1a", "h1b", "h4a", "h4b"]);                      // not h1c (farther above), not d, not m15
  });
  it("a 5m/15m zone only shows when its timeframe is selected", () => {
    expect(nearestPerTf(zones, ["H1"], price).some((z) => z.id === "m15")).toBe(false);
    expect(nearestPerTf(zones, ["M15", "H1"], price).some((z) => z.id === "m15")).toBe(true);
  });
  it("Next zone reports the nearest above and below among the selection", () => {
    const n = nextZones(zones, ["H1", "H4", "D1"], price);
    expect(n.above?.id).toBe("h4a");
    expect(n.below?.id).toBe("h4b");
    expect(nextZones(zones, ["D1"], price).above).toBeUndefined();
  });
});

describe("ladder follows the selection and keeps the marked levels", () => {
  const zones = [Z("h1a", "H1", 3841.13, 3853.62), Z("h4a", "H4", 3638.89, 3657.67), Z("d", "D1", 3374.97, 3408.83, 4), Z("m15", "M15", 3590, 3594)];
  const marked = [{ tf: "W1", top: 3501.5, bottom: 3501.5, label: "" }];
  it("shows the All row plus only the selected timeframes, including 5m/15m rows", () => {
    const { rows } = ladderRows(zones, marked, 3586.7, ["M15", "H4"]);
    expect(rows.map((r) => r.label)).toEqual(["All", "15m", "4h"]);
    expect(rows[1]!.pair.above?.bottom).toBe(3590);
    expect(rows[2]!.pair.above?.bottom).toBe(3638.89);
    expect(rows[2]!.pair.below).toBeUndefined();
  });
  it("D row shows the daily zone below even when it is nested under a weekly zone elsewhere", () => {
    const { rows } = ladderRows([...zones, Z("w", "W1", 3438.59, 3451.62)], marked, 3586.7, ["D1", "W1"]);
    expect(rows.find((r) => r.label === "D")!.pair.below?.top).toBe(3408.83);
    expect(rows.find((r) => r.label === "W")!.pair.below?.top).toBe(3451.62);
  });
});

describe("the nearest zone above and below is never hidden (price 3,560.03, 1h selected)", () => {
  const price = 3560.03;
  const zones = [
    Z("h1", "H1", 3841.13, 3853.62), Z("m5s", "M5", 3552.55, 3558.68), Z("m15r", "M15", 3566.26, 3570.13),
    Z("h4", "H4", 3638.89, 3657.67),
  ];
  it("Next zone uses all timeframes: 5m support $1 below, 15m resistance $6 above", () => {
    const n = nextZones(zones, ALL_TFS, price);
    expect(n.below?.id).toBe("m5s");
    expect(n.above?.id).toBe("m15r");
  });
  it("the chart keeps the global nearest two even when only 1h is selected, and adds the 1h zone", () => {
    const ids = chartZones(zones, ["H1"], price).map((z) => z.id).sort();
    expect(ids).toEqual(["h1", "m15r", "m5s"]);                 // the 1h filter ADDS; it never removes the nearest two
  });
  it("SR fallback appears only where the selected timeframe has no 3-touch zone that side", () => {
    const sr = [{ tf: "H1", kind: "SUPPORT" as const, price: 3532.1 }, { tf: "H1", kind: "RESISTANCE" as const, price: 3600 }];
    const got = srFallback(zones, sr, ["H1"], price);
    expect(got.map((l) => l.kind)).toEqual(["SUPPORT"]);         // 1h has a zone above (3,841), none below
    const { rows } = ladderRows(zones, [], price, ["H1"], sr);
    expect(rows.find((r) => r.label === "1h")!.srBelow).toBe(3532.1);
    expect(rows.find((r) => r.label === "1h")!.srAbove).toBeUndefined();
  });
  it("colour follows position: zone above price is red, zone below is green", () => {
    expect(zoneColor(zones[2]!, price)).toEqual(ZONE_COL.RESISTANCE);
    expect(zoneColor(zones[1]!, price)).toEqual(ZONE_COL.SUPPORT);
  });
});

describe("v5.23 zone marking on 5m / 15m / 30m / 1h", () => {
  const zs = [Z("h1-sup", "H1", 3990, 3995), Z("h1-res", "H1", 4020, 4025), Z("m30-sup", "M30", 3998, 4000),
              Z("m30-res", "M30", 4010, 4012), Z("h4-in", "H4", 4002, 4008), Z("d1-far", "D1", 3900, 3910)];
  it("5m and 15m draw the 1h zones (locked rule: 5m/15m use the 1h zone)", () => {
    for (const tf of ["M5", "M15"] as const) {
      const ids = chartZones(zs, [tf], 4005).map((z) => z.id);
      expect(ids).toEqual(expect.arrayContaining(["h1-sup", "h1-res"]));
    }
  });
  it("on every one of 5m/15m/30m/1h the nearest zone ABOVE and BELOW price and the zone price is inside are drawn", () => {
    for (const tf of ["M5", "M15", "M30", "H1"] as const) {
      const ids = chartZones(zs, [tf], 4005).map((z) => z.id);
      expect(ids).toEqual(expect.arrayContaining(["m30-sup", "m30-res", "h4-in"]));
      expect(ids).not.toContain("d1-far");
    }
  });
  it("colours: above price RED, below price GREEN, never yellow", () => {
    const out = chartZones(zs, ["M5"], 4005);
    for (const z of out) {
      const c = zoneColor(z, 4005);
      if (z.bottom > 4005) expect(c).toEqual(ZONE_COL.RESISTANCE);
      if (z.top < 4005) expect(c).toEqual(ZONE_COL.SUPPORT);
    }
    expect(ZONE_COL.RESISTANCE[0]).toBeGreaterThan(200);
    expect(ZONE_COL.RESISTANCE[1]).toBeLessThan(100);                     // red, not yellow/orange
    expect(ZONE_COL.SUPPORT[1]).toBeGreaterThan(ZONE_COL.SUPPORT[0]);    // green
  });
});
