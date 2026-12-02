import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { EarlyRadarCard } from "../components/EarlyRadar";
import { earlyRadar, earlyRadarBadge } from "./earlyRadar";
import type { PotentialPatterns, EarlyPattern, EarlyPatterns, TfPatterns } from "./types";

const R = (tf: string, o: Partial<EarlyPattern> = {}): EarlyPattern => ({ tf, type: "DOUBLE_TOP", name: "Double Top", bias: "BEARISH", stage: "POTENTIAL",
  neckline: 3590, invalidation: 3630, atr: 10, extremes: { top1: 3630, top2: 3628 }, swing_ts: [1, 2], needs_close: `${tf} close below 3,589.50`, ...o });
const DB = R("M15", { type: "DOUBLE_BOTTOM", name: "Double Bottom", bias: "BULLISH", stage: "FORMING", extremes: { bottom1: 3570, bottom2: 3571 }, neckline: 3610, invalidation: 3570 });
const HS = R("M15", { type: "HEAD_SHOULDERS", name: "Head & Shoulders", extremes: { left_shoulder: 3620, head: 3640, right_shoulder: 3621 } });
const TOP = R("H4", { stage: "TESTING", extremes: { top1: 3605, top2: 3602 }, peak_zone: [3602, 3605], neckline: 3560 });
const BOT = R("M15", { type: "DOUBLE_BOTTOM", name: "Double Bottom", bias: "BULLISH", stage: "TESTING", extremes: { bottom1: 3595, bottom2: 3597 }, peak_zone: [3595, 3597], neckline: 3640 });
const RADAR: EarlyPatterns = { M5: [], M15: [R("M15"), DB, HS], H4: [TOP], W1: [R("W1", { stage: "FORMING" }), R("W1", { stage: "CONFIRMED", swing_ts: [3, 4] })] };
const html = (radar?: EarlyPatterns) => renderToStaticMarkup(<EarlyRadarCard channels={undefined} patterns={undefined} price={3600} radar={radar} />);
const items = (h: string, tf: string) => h.split(`data-early-item="${tf}-pattern"`).length - 1;

describe("early radar: every forming pattern, testing watch and W1", () => {
  it("renders every row of a timeframe, opposing ones side by side", () => {
    const h = html(RADAR);
    expect(items(h, "M15")).toBe(3); expect(items(h, "H4")).toBe(1); expect(items(h, "W1")).toBe(2);
    for (const t of ["Double Top", "Double Bottom", "Head &amp; Shoulders"]) expect(h).toContain(t);
  });
  it("labels testing peak 2 / bottom 2 with the zone, the neckline and ATR distances", () => {
    const rows = earlyRadar(undefined, undefined, 3600, undefined, { H4: [TOP], M15: [BOT] });
    const h4 = rows.find((r) => r.tf === "H4")!.items[0]!, m15 = rows.find((r) => r.tf === "M15")!.items[0]!;
    expect(h4).toMatchObject({ name: "Potential Double Top (testing peak 2)", direction: "Bearish", stage: "testing peak 2", testing: true });
    expect(h4.levels).toEqual([{ label: "peak 1", price: 3605, atrs: 0.5 }, { label: "peak 2 so far", price: 3602, atrs: 0.2 },
      { label: "breakdown (neckline)", price: 3560, atrs: 4 }]);
    expect(h4.note).toBe("peak zone 3,602.00–3,605.00; if price rejects here, needs H4 close below 3,589.50");
    expect(m15).toMatchObject({ name: "Potential Double Bottom (testing bottom 2)", direction: "Bullish", stage: "testing bottom 2" });
    expect(m15.levels.map((l) => l.label)).toEqual(["bottom 1", "bottom 2 so far", "breakout (neckline)"]);
    expect(html({ H4: [TOP] })).toContain("Potential Double Top (testing peak 2)");
  });
  it("shows W1 patterns instead of the placeholder", () => {
    const h = html(RADAR);
    expect(h).not.toContain("chart patterns are not detected on W");
    expect(h).toContain("neckline broken · display only"); expect(h).toContain("neckline watch");
    expect(html({})).not.toContain("not detected");
  });
  it("counts testing entries in the panel badge", () => {
    expect(earlyRadarBadge(undefined, undefined, 3600, undefined, RADAR)).toBe("6 developing · 1 testing");
    expect(earlyRadarBadge(undefined, undefined, 3600, undefined, { M5: [R("M5")] })).toBe("1 developing");
  });
  it("takes patterns from the radar list only when the server sends it (no double listing), else from the old fields", () => {
    const old = { M5: [{ tf: "M5", name: "Old", status: "FORMING", bias: "BEARISH", neckline: 1, atr: 1, invalidation: null, extremes: {}, needs_close: "" }] } as unknown as TfPatterns;
    const pot = { M5: [R("M5")] } as unknown as PotentialPatterns;
    expect(earlyRadar(undefined, old, 3600, pot, { M5: [R("M5")] })[0]!.items).toHaveLength(1);
    expect(earlyRadar(undefined, old, 3600, pot)[0]!.items).toHaveLength(2);
  });
});
