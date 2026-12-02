import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ageText, clockText, patternWhen, patternWhenText } from "./patternTimes";
import { earlyRadar } from "./earlyRadar";
import { PatternsByTfCard } from "../components/PatternsByTf";
import { EarlyRadarCard } from "../components/EarlyRadar";
import { PatternLines } from "../components/PatternPopup";
import type { EarlyPattern, Pattern, TfPattern } from "./types";

const IST = "Asia/Kolkata";
// 2026-12-02 02:30:00 UTC = 08:00 IST
const T0 = Date.UTC(2026, 11, 2, 2, 30) / 1000;

describe("v5.25.9 pattern timestamps and age", () => {
  it("CONFIRMED uses the CLOSE of the breaking candle (open + timeframe), in IST, with the age from the bar time", () => {
    // 15m candle opened 08:00 IST closes 08:15 IST; now = 08:33 IST -> 18m ago
    const w = patternWhen({ tf: "M15", stage: "CONFIRMED", break_ts: T0, swing_ts: [T0 - 7200] })!;
    expect(w).toEqual({ label: "Confirmed", ts: T0 + 900 });
    expect(patternWhenText({ tf: "M15", stage: "CONFIRMED", break_ts: T0 }, T0 + 900 + 18 * 60, IST)).toBe("Confirmed 08:15 IST (18m ago)");
  });
  it("FORMING = last swing; POTENTIAL / TESTING = last CONFIRMED swing (the list ends with the bar in progress); FALSE says invalidated", () => {
    expect(patternWhenText({ tf: "M15", stage: "FORMING", swing_ts: [T0 - 3600, T0 - 900] }, T0 + 1800, IST)).toBe("Forming since 07:45 IST (45m ago)");
    expect(patternWhen({ tf: "M15", stage: "POTENTIAL", swing_ts: [100, 200, 300] })).toEqual({ label: "Leg forming since", ts: 200 });
    expect(patternWhen({ tf: "M15", stage: "TESTING", swing_ts: [100, 200] })).toEqual({ label: "Leg forming since", ts: 100 });
    expect(patternWhen({ tf: "H1", stage: "FALSE", swing_ts: [100, 200] })!.label).toBe("Invalidated · last swing");
    expect(patternWhen({ tf: "H1", stage: "FORMING", swing_ts: [] })).toBeNull();
  });
  it("the shown time never depends on the render clock: the same bar gives the same clock text at any 'now'", () => {
    const a = patternWhenText({ tf: "M5", stage: "FORMING", swing_ts: [T0] }, T0 + 600, IST);
    const b = patternWhenText({ tf: "M5", stage: "FORMING", swing_ts: [T0] }, T0 + 6000, IST);
    expect(a).toContain("08:00 IST"); expect(b).toContain("08:00 IST"); expect(a).not.toBe(b);
  });
  it("age wording and the date once a row is 12 h old", () => {
    expect(ageText(T0, T0 + 20)).toBe("just now");
    expect(ageText(T0, T0 + 65 * 60)).toBe("1h 05m ago");
    expect(ageText(T0, T0 + 26 * 3600)).toBe("1d 2h ago");
    expect(patternWhenText({ tf: "H1", stage: "FORMING", swing_ts: [T0] }, T0 + 13 * 3600, IST)).toContain("02 Dec 08:00 IST");
    expect(clockText(T0, false, IST)).toBe("08:00 IST");
  });
  const tfp = (o: Partial<TfPattern>): TfPattern => ({ tf: "M15", type: "DOUBLE_TOP", name: "Double top", bias: "BEARISH", status: "CONFIRMED", neckline: 3600,
    extremes: { top1: 3620, top2: 3621 }, distance_to_neckline: -5, near_zone: null, gating_active: false, ...o });
  it("Patterns-by-timeframe card shows the time on CONFIRMED and FORMING rows", () => {
    const html = renderToStaticMarkup(<PatternsByTfCard patterns={{ M15: [tfp({ break_ts: T0, swing_ts: [T0 - 3600, T0 - 900] }), tfp({ status: "FORMING", neckline: 3590, swing_ts: [T0 - 3600, T0 - 900] })] }} />);
    expect((html.match(/data-pattern-when/g) ?? []).length).toBeGreaterThanOrEqual(2);
    expect(html).toContain("Confirmed "); expect(html).toContain("Forming since ");
  });
  it("main popup lines (incl. an invalid row) carry the time", () => {
    const pt = (status: Pattern["status"]): Pattern => ({ type: "DOUBLE_TOP", tf: "M15", direction: "SELL", status, neckline: 3600, key_prices: {}, pivot_ts: [T0 - 3600, T0 - 900], at_zone: null, break_ts: status === "CONFIRMED" ? T0 : null, note: "x" });
    const html = renderToStaticMarkup(<PatternLines pats={[pt("CONFIRMED"), pt("FORMING"), pt("FALSE")]} />);
    expect((html.match(/data-pattern-when/g) ?? []).length).toBe(3);
    expect(html).toContain("Invalidated · last swing");
  });
  it("Early radar items (forming, potential, testing) carry the time; none for a row without bar times", () => {
    const row = (stage: EarlyPattern["stage"], swing_ts: number[]): EarlyPattern => ({ tf: "M15", type: "DOUBLE_TOP", name: "Double top", bias: "BEARISH", stage, neckline: 3600,
      invalidation: 3625, atr: 4, extremes: { top1: 3620, top2: 3621 }, swing_ts, needs_close: "a close below 3599.50" });
    const rows = earlyRadar(undefined, undefined, 3610, undefined, { M15: [row("FORMING", [T0 - 3600, T0 - 900]), row("POTENTIAL", [T0 - 3600, T0 - 900, T0]), row("TESTING", [])] });
    const items = rows.find((r) => r.tf === "M15")!.items;
    expect(items.map((i) => i.when?.label ?? null)).toEqual(["Forming since", "Leg forming since", null]);
    const html = renderToStaticMarkup(<EarlyRadarCard channels={[]} patterns={{}} price={3610} radar={{ M15: [row("FORMING", [T0 - 900])] }} />);
    expect(html).toContain("data-pattern-when"); expect(html).toContain("Forming since");
  });
});
