import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import chartSrc from "../chart/PriceChart.tsx?raw";
import primSrc from "../chart/ZonesPrimitive.ts?raw";
import { ringTags, type Ring } from "../chart/ZonesPrimitive";
import { chartChannels } from "./channelLines";
import { chartSweeps } from "./sweeps";
import { headsUp, PATTERN_TF_ORDER } from "./tfPatterns";
import { AlertsPanel } from "../components/Alerts";
import { LiveSignalView } from "../components/LiveSignal";
import { PatternsByTfCard } from "../components/PatternsByTf";
import { PatternLines } from "../components/PatternPopup";
import type { Channel, LiveSignal, Pattern, Sweep, TfPattern } from "./types";

const TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"];
const line = (now: number) => ({ slope_per_bar: 1, anchor_ts: 1000, intercept: now - 60, value_last_bar: now - 1, value_now: now, touches: [] });
const CH = (tf: string, status: Channel["status"] = "BREAKOUT"): Channel => ({ id: `${tf}-${status}`, tf, upper: line(3740), lower: line(3700), width: 40,
  width_drift: 0, touches: 6, start_ts: 1, end_ts: 2, now_ts: 2000, status, atr: 10,
  breakout: status === "INSIDE" ? null : { direction: "BULLISH", side: "BUY", trendline: "upper", close: 3745, line_value: 3738, ts: 10, close_ts: 3610, invalidated_ts: null } });
const PAT = (tf: string, o: Partial<TfPattern> = {}): TfPattern => ({ tf, type: "DOUBLE_TOP", name: "Double Top", bias: "BEARISH", status: "FORMING",
  neckline: 3700, extremes: {}, distance_to_neckline: 2, near_zone: null, gating_active: false, gating_signals: 0, needs_close: null, at_neckline: false,
  break_ts: null, note: null, ...o }) as unknown as TfPattern;
const LIVE = (tf: string, o: Partial<LiveSignal> = {}): LiveSignal => ({ id: `live-${tf}`, tf, side: "BUY", state: "CONFIRMED", tradeable: true, counts: true,
  ladder: [], conflict: false, confidence: 60, conf_label: "MEDIUM", zone_top: 3700, zone_bottom: 3690, zone_tf: "H1", members: [], source: "ZONE", ...o }) as unknown as LiveSignal;

describe("v5.25.8 origin timeframe labels", () => {
  it("patterns panel now lists M5; the live-card heads-up still starts at M15", () => {
    expect([...PATTERN_TF_ORDER]).toEqual(["D1", "H4", "H1", "M30", "M15", "M5"]);
    expect(renderToStaticMarkup(<PatternsByTfCard patterns={{ M5: [PAT("M5")] }} />)).toContain('data-pattern="M5-DOUBLE_TOP"');
    expect(headsUp({ M5: [PAT("M5")] }, LIVE("M5"))).toBeNull();
    expect(headsUp({ M15: [PAT("M15")] }, LIVE("M5"))?.tf).toBe("M15");
  });
  it("signal alerts, pattern alerts, pattern lines and the live card use 5m .. W, not engine codes", () => {
    const p = { type: "DOUBLE_TOP", tf: "H4", status: "CONFIRMED", direction: "SELL", neckline: 3700, at_zone: false } as unknown as Pattern;
    const a = { id: "a", mode: "scalp", side: "BUY", tf: "M15", entry: 3600, confirm_ts: 1, status: "ACTIVE" };
    const alerts = renderToStaticMarkup(<AlertsPanel alerts={[a] as never} prefs={{ browser: false, sound: false }} patterns={[p]} />);
    expect(alerts).toContain('data-origin-tf="H4"'); expect(alerts).toContain(">4h<"); expect(alerts).toContain("· 15m");
    expect(alerts).not.toMatch(/· (H4|M15)</);
    expect(renderToStaticMarkup(<PatternLines pats={[p]} />)).toContain("4h</span>");
    const live = renderToStaticMarkup(<LiveSignalView s={LIVE("M30")} />);
    expect(live).toContain('data-origin-tf="M30"'); expect(live).toContain(">30m<");
    expect(renderToStaticMarkup(<LiveSignalView s={LIVE("M30", { side: null, state: "WAITING" })} />)).not.toContain("data-origin-tf");
  });
});

describe("v5.25.8 chart: overlays by selected timeframe, ring tags", () => {
  it.each(TFS.map((t, i) => [t, i] as const))("%s chart: channels and sweeps are drawn at or above it only", (chartTf, i) => {
    expect(chartChannels(TFS.map((t) => CH(t)), 3702, true, chartTf).map((c) => c.tf).sort()).toEqual(TFS.slice(i).sort());
    const sw = TFS.map((t) => ({ id: t, tf: t, type: "bearish", status: "active", confirm_close_ts: 2, level: 1 }) as unknown as Sweep);
    expect(chartSweeps(sw, chartTf).map((s) => s.tf).sort()).toEqual(TFS.slice(i).sort());
  });
  it("rings keep their same-or-lower filter (approved) and carry one tag per candle", () => {
    expect(chartSrc).toContain("ringPool.filter((s) => (TF_S[s.tf] ?? 0) <= sec)");
    const R = (ts: number, tf?: string) => ({ ts, h: 2, l: 1, side: "BUY", counts: false, tf }) as Ring;
    expect(ringTags([R(1, "H1"), R(1, "M5"), R(1, "M5"), R(2, "M15"), R(3)]).map((t) => [t.ts, t.text])).toEqual([[1, "5m 1h"], [2, "15m"]]);
    expect(primSrc).toContain("for (const tag of ringTags(d.rings ?? []))");
  });
});
