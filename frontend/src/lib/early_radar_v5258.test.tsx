import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import appSrc from "../App.tsx?raw";
import chartSrc from "../chart/PriceChart.tsx?raw";
import { EarlyRadarCard } from "../components/EarlyRadar";
import { OverlayToggles } from "../components/OverlayToggles";
import { TfRadarCard } from "../components/TfRadar";
import { chartChannels, lineStyle } from "./channelLines";
import { readShowUnconfirmed, UNCONFIRMED_CHART_KEY, writeShowUnconfirmed } from "./channelToggle";
import { earlyRadar, earlyRadarBadge } from "./earlyRadar";
import type { Channel, TfPattern, TfPatterns } from "./types";

const TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"];
const line = (now: number, slope = -2) => ({ slope_per_bar: slope, anchor_ts: 1000, intercept: now + 10, value_last_bar: now, value_now: now,
  touches: [1, 2, 3].map((i) => ({ ts: i, price: now })) });
const CH = (tf: string, status: Channel["status"] = "UNCONFIRMED"): Channel => ({ id: `${tf}-${status}`, tf, upper: line(3640), lower: line(3560), width: 80,
  width_drift: 1, touches: 6, start_ts: 1, end_ts: 2, now_ts: 2000, status, breakout: null, atr: 20, expiry_bars: 12, expiry_bars_left: null });
const PT = (tf: string, o: Partial<TfPattern> = {}): TfPattern => ({ tf, type: "DOUBLE_BOTTOM", name: "Double Bottom", bias: "BULLISH", status: "FORMING",
  neckline: 3610, atr: 10, invalidation: 3570, extremes: { bottom1: 3570, bottom2: 3572 }, distance_to_neckline: -10, near_zone: null, gating_active: false,
  gating_signals: 0, needs_close: `${tf} close above 3,610.50`, at_neckline: false, break_ts: null, note: "", ...o } as TfPattern);
const PATTERNS = { M5: [PT("M5")], H4: [PT("H4"), PT("H4", { status: "CONFIRMED" })], D1: [PT("D1", { type: "HEAD_SHOULDERS", name: "Head & Shoulders", bias: "BEARISH",
  extremes: { left_shoulder: 3650, head: 3700, right_shoulder: 3648 }, invalidation: 3700 })] } as unknown as TfPatterns;

describe("early radar", () => {
  it("lists every timeframe 5m..W with forming patterns and unconfirmed channels only", () => {
    const rows = earlyRadar([CH("M30"), CH("H4", "INSIDE"), CH("W1"), CH("H1", "EXPIRED")], PATTERNS, 3600);
    expect(rows.map((r) => r.tf)).toEqual(TFS);
    expect(rows.map((r) => r.items.map((i) => i.kind).join())).toEqual(["pattern", "", "channel", "", "pattern", "pattern", "channel"]);
    expect(earlyRadarBadge([CH("M30")], PATTERNS, 3600)).toBe("4 developing");
    expect(earlyRadarBadge([CH("H4", "INSIDE")], undefined, 3600)).toBe("none");
  });
  it("shows direction, stage, touch count, levels and ATR distance", () => {
    const [m5, , m30, , , d1] = earlyRadar([CH("M30")], PATTERNS, 3600);
    expect(m5!.items[0]).toMatchObject({ direction: "Bullish", stage: "neckline watch", touches: "2 touches" });
    expect(m5!.items[0]!.levels).toEqual([{ label: "breakout (neckline)", price: 3610, atrs: 1 }, { label: "invalidation", price: 3570, atrs: 3 }]);
    expect(m30!.items[0]).toMatchObject({ direction: "Falling", stage: "unconfirmed", touches: "3+3 touches" });
    expect(m30!.items[0]!.levels.map((l) => l.atrs)).toEqual([2, 2]);
    expect(d1!.items[0]!.touches).toBe("3 touches");
    const html = renderToStaticMarkup(<EarlyRadarCard channels={[CH("M30")]} patterns={PATTERNS} price={3600} />);
    for (const t of ["Double Bottom", "neckline watch", "3.00 ATR from price", "needs M5 close above", "before its touches were confirmed",
      "chart patterns are not detected on W", "no 2-touch channel stage"]) expect(html.toLowerCase()).toContain(t.toLowerCase());
    expect(renderToStaticMarkup(<EarlyRadarCard channels={undefined} patterns={undefined} price={3600} />)).toContain("No radar data");
  });
  it("does not depend on the chart timeframe, and is mounted in the app", () => {
    expect(appSrc).toContain("<EarlyRadarCard channels={snap?.channels} patterns={snap?.patterns_by_tf} price={price} potential={snap?.potential_patterns} radar={snap?.radar_patterns} />");
  });
});

describe("unconfirmed channel preview on the chart", () => {
  const all = [CH("M5"), CH("H4"), CH("D1", "INSIDE"), CH("W1", "EXPIRED"), CH("H1", "INVALIDATED")];
  it("is off by default: nothing about the chart changes", () => {
    expect(chartChannels(all, 3600, true, "M5").map((c) => c.tf)).toEqual(["D1"]);
    expect(readShowUnconfirmed()).toBe(false);
  });
  it("on: adds only UNCONFIRMED channels of the chart timeframe and higher, drawn underneath; the others are unchanged", () => {
    const on = chartChannels(all, 3600, true, "H1", true);
    expect(on.map((c) => [c.tf, c.status])).toEqual([["H4", "UNCONFIRMED"], ["D1", "INSIDE"]]);
    expect(on[1]).toEqual(chartChannels(all, 3600, true, "H1")[0]);
    expect(on[0]!.label).toBe("4h CH UNCONFIRMED");
    const faint = lineStyle(on[0]!, on[0]!.lines[0]!), inside = lineStyle(on[1]!, on[1]!.lines[0]!);
    expect(faint.alpha).toBeLessThan(inside.alpha);
    expect(faint.dash).not.toEqual(inside.dash);
    expect(inside).toMatchObject({ alpha: 0.55, width: 1, dash: [6, 4] });
    expect(chartChannels(all, 3600, false, "M5", true)).toEqual([]);          // the Channels switch still hides everything
  });
  it("has its own remembered switch, wired to the chart", () => {
    const store: Record<string, string> = {};
    (globalThis as unknown as { localStorage: Storage }).localStorage = { getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; },
      removeItem: () => undefined, clear: () => undefined, key: () => null, length: 0 } as Storage;
    expect(readShowUnconfirmed()).toBe(false);
    writeShowUnconfirmed(true);
    expect(store[UNCONFIRMED_CHART_KEY]).toBe("1"); expect(readShowUnconfirmed()).toBe(true);
    const html = renderToStaticMarkup(<OverlayToggles channels sweeps onChannels={() => undefined} onSweeps={() => undefined} onUnconfirmed={() => undefined} />);
    expect(html.match(/data-toggle-unconfirmed.*?<\/label>/)![0]).not.toContain("checked");
    expect(chartSrc).toContain("chartChannels(snapshot?.channels, price, showChannels, tf, showUnconfirmed)");
  });
});

describe("By timeframe panel", () => {
  it("no longer carries a channel state line", () => {
    const row = { tf: "H4", signal: { run: false, state: "NOT_RUN", side: null, reason: "x", detail: null, next_close: null, last: null }, patterns: { run: true, rows: [] },
      channel: { state: "EXPIRED", direction: "BEARISH", line: 3600, distance: 1, at_line: false, upper: 3600, lower: 3500, bars_since_breakout: 20, expiry_bars_left: 0, signal: null }, broken_zone: null };
    const html = renderToStaticMarkup(<TfRadarCard radar={{ rows: [row] } as never} />);
    expect(html).not.toContain('data-line="channel"');
    expect(html).not.toContain("expired");
  });
});
