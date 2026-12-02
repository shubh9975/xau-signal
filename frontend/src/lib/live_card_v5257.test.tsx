import appSrc from "../App.tsx?raw";
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { liveEmptyReason, RESOLVED_WINDOW_S } from "./liveEmpty";
import { PANEL_DEFAULT_OPEN, panelOpen } from "./panelDefaults";
import { ZoneSignalsCard } from "../components/ZoneSignals";
import type { LevelSignal, Zone } from "./types";

const NOW = 1_800_000_000;
const Z = (top: number, bottom: number): Zone => ({ top, bottom, tf: "H1" } as unknown as Zone);
const SIG = (agoS: number): LevelSignal => ({ id: "x", side: "SELL", tf: "M5", close_ts: NOW - agoS } as unknown as LevelSignal);

describe("v5.25.7 #19 panel defaults (A5-F11)", () => {
  it("News, Candle read and Zones start closed; every other panel stays open", () => {
    expect(["news", "candle", "zones"].map(panelOpen)).toEqual([false, false, false]);
    const open = Object.entries(PANEL_DEFAULT_OPEN).filter(([, v]) => v).map(([k]) => k).sort();
    expect(open).toEqual(["alerts", "channels", "earlyradar", "liquidity", "nextzone", "perf", "signalsummary", "structure", "sweeps", "tfoverview", "tfpatterns"]);
    expect(panelOpen("something-new")).toBe(true);                                // unknown panels default open
  });
  it("App.tsx takes the default from this table for each of the three (and never hard-codes defaultOpen on them)", () => {
    const app = appSrc;
    for (const [title, key] of [["Candle read", "candle"], ["Zones", "zones"], ["News", "news"]]) {
      expect(app).toContain(`defaultOpen={panelOpen("${key}")} title="${title}" storageKey="${key}"`);
    }
    expect(app).not.toMatch(/<Collapsible panel defaultOpen title="(News|Candle read|Zones)"/);
  });
});

describe("v5.25.7 #17 three-state empty live card (A5-F4 step 2)", () => {
  it("NO_AREA: price between zones names the nearest area above and below with the distance", () => {
    const r = liveEmptyReason(3650, [Z(3700, 3690), Z(3600, 3590)], [], [], NOW);
    expect(r.kind).toBe("NO_AREA");
    expect(r.detail).toContain("3,690.00 ($40.00 away)");
    expect(r.detail).toContain("3,600.00 ($50.00 away)");
  });
  it("NO_AREA without any zone or price", () => {
    expect(liveEmptyReason(3650, [], [], [], NOW).kind).toBe("NO_AREA");
    expect(liveEmptyReason(null, [Z(3700, 3690)], [], [], NOW).kind).toBe("NO_AREA");
  });
  it("WAITING: price inside a zone band (or at a marked level) with no confirmation yet", () => {
    expect(liveEmptyReason(3695, [Z(3700, 3690)], [], [], NOW)).toMatchObject({ kind: "WAITING", title: "Waiting" });
    expect(liveEmptyReason(3650, [], [{ top: 3650, bottom: 3650 }], [], NOW).detail).toContain("marked level");
  });
  it("RESOLVED: a confirmed signal from the last 4 h that is no longer live wins over the other two", () => {
    const r = liveEmptyReason(3695, [Z(3700, 3690)], [], [SIG(30 * 60)], NOW);
    expect(r.kind).toBe("RESOLVED");
    expect(r.detail).toContain("30 min ago");
    expect(liveEmptyReason(3650, [Z(3700, 3690)], [], [SIG(RESOLVED_WINDOW_S + 60)], NOW).kind).toBe("NO_AREA");   // older than 4 h = history only
    expect(liveEmptyReason(3650, [Z(3700, 3690)], [], [SIG(-60)], NOW).kind).toBe("NO_AREA");                      // a future close_ts is ignored
  });
  it("the card renders the reason (and keeps History); a live signal replaces it", () => {
    const html = (extra: object) => renderToStaticMarkup(
      <ZoneSignalsCard live={[]} signals={[]} showHistory={false} onHistory={() => undefined} nowS={NOW} {...extra} />);
    expect(html({ price: 3650, zones: [Z(3700, 3690)] })).toMatch(/data-live-empty="NO_AREA"[^>]*>.*No live signal · No area\./);
    expect(html({ price: 3695, zones: [Z(3700, 3690)] })).toContain('data-live-empty="WAITING"');
    expect(html({ price: 3695, zones: [Z(3700, 3690)], signals: [SIG(600)] })).toContain('data-live-empty="RESOLVED"');
    expect(html({})).toContain("No live signal");                                  // props are optional: old callers still render
    expect(html({})).toContain("History (testing");
  });
});
