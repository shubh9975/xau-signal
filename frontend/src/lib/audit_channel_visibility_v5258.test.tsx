import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { barX, chartChannels } from "./channelLines";
import primitiveSrc from "../chart/ZonesPrimitive.ts?raw";
import { channelBadge, channelView, hiddenFooter, nearestLineAtr } from "./channels";
import { ChannelsCard } from "../components/Channels";
import type { Channel } from "./types";

/** An INSIDE channel is shown at any distance from price (approved; display only). Numbers from the H4 case of 2026-11-26. */
const line = (now: number) => ({ slope_per_bar: -2.6, anchor_ts: 1000, intercept: now + 100, value_last_bar: now, value_now: now,
  touches: [1, 2, 3].map((i) => ({ ts: i, price: now })) });
const CH = (tf: string, status: Channel["status"] = "INSIDE"): Channel => ({
  id: `${tf}-${status}`, tf, upper: line(3645.76), lower: line(3414.14), width: 228.35, width_drift: 5.41, touches: 6, start_ts: 1, end_ts: 2,
  now_ts: 2000, status, breakout: null, atr: 27.71, expiry_bars: 12, expiry_bars_left: null });
const PRICE = 3581.75;          // $64.01 under the upper line = 2.31 ATR

describe("INSIDE channel far from price", () => {
  it("is drawn on the H1 chart and listed with its distance", () => {
    expect(nearestLineAtr(CH("H4"), PRICE)!.toFixed(2)).toBe("2.31");
    expect(chartChannels([CH("H4")], PRICE, true, "H1").map((c) => [c.tf, c.status, c.label, c.lines.length])).toEqual([["H4", "INSIDE", "4h CH", 2]]);
    expect(channelView([CH("H4")], PRICE).inside.map((c) => c.tf)).toEqual(["H4"]);
    expect(channelBadge([CH("H4")], PRICE)).toBe("1 inside");
    const html = renderToStaticMarkup(<ChannelsCard channels={[CH("H4")]} signals={[]} price={PRICE} />);
    expect(html).toContain("4h channel"); expect(html).toContain("nearest line 2.31 ATR away"); expect(html).not.toContain("price not near");
  });
  it("keeps UNCONFIRMED / EXPIRED / INVALIDATED hidden", () => {
    const dead = [CH("H1", "UNCONFIRMED"), CH("H4", "EXPIRED"), CH("D1", "INVALIDATED")];
    expect(chartChannels(dead, PRICE, true, "H1")).toEqual([]);
    expect(channelView(dead, PRICE).inside).toEqual([]);
    expect(hiddenFooter(channelView(dead, PRICE))).toBe("3 hidden: 1 expired · 1 invalidated · 1 unconfirmed");
  });
  it("still applies the chart timeframe filter and the toggle; the panel lists every timeframe", () => {
    const all = [CH("M5"), CH("H4")];
    expect(chartChannels(all, PRICE, true, "H1").map((c) => c.tf)).toEqual(["H4"]);
    expect(chartChannels(all, PRICE, true, "D1")).toEqual([]);
    expect(chartChannels(all, PRICE, false, "H1")).toEqual([]);
    expect(channelView(all, PRICE).inside.map((c) => c.tf)).toEqual(["H4", "M5"]);
  });
});

describe("a channel line that ends between two bars", () => {
  // what lightweight-charts 5 does: a whole index maps linearly (8 px a bar here), anything else comes back as 0
  const coord = (i: number) => (Number.isInteger(i) ? 100 + i * 8 : 0);
  it("is placed between those bars, not at the left edge", () => {
    expect(barX(493, coord)).toBe(4044);
    expect(barX(499.25, coord)).toBeCloseTo(4094, 6);
    expect(barX(499.25, () => null)).toBeNull();
  });
  it("is what the chart uses for channel lines", () => {
    expect(primitiveSrc).toContain("barX(q.x, (i) => ts.logicalToCoordinate(i as Logical))");
  });
});
