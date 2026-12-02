import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { chartChannels } from "./channelLines";
import { ChannelsCard } from "../components/Channels";
import type { Channel } from "./types";

const line = (now: number) => ({ slope_per_bar: 1, anchor_ts: 1000, intercept: now - 16, value_last_bar: now - 1, value_now: now,
  touches: [{ ts: 1, price: now }, { ts: 2, price: now }] });
const CH = (o: Partial<Channel> = {}): Channel => ({ id: "M5-r", tf: "M5", upper: line(3470), lower: line(3447), width: 23.57, width_drift: 3.55,
  touches: 4, start_ts: 1, end_ts: 2, now_ts: 2000, status: "INSIDE", atr: 7.76, breakout: null, relaxed: true, ...o });
const UP = { direction: "BULLISH" as const, side: "BUY" as const, trendline: "upper" as const, close: 3474, line_value: 3469.7, ts: 10, close_ts: 310, invalidated_ts: null };

describe("5m fallback channel on screen (visibility rules unchanged)", () => {
  it("is drawn on the 5m chart with its 5m tag, near INSIDE and BREAKOUT / PULLBACK_ENTRY", () => {
    expect(chartChannels([CH()], 3468, true, "M5").map((c) => [c.tf, c.short, c.label])).toEqual([["M5", "5m", "5m CH"]]);
    expect(chartChannels([CH({ status: "BREAKOUT", breakout: UP })], 3480, true, "M5")[0]!.label).toBe("5m CH BREAKOUT ↑");
    expect(chartChannels([CH({ status: "PULLBACK_ENTRY", breakout: UP })], 3480, true, "M5")[0]!.label).toBe("5m CH PULLBACK ↑");
  });
  it("draws far from price; stays hidden on higher charts, when dead and when switched off", () => {
    for (const tf of ["M15", "M30", "H1", "H4", "D1", "W1"]) expect(chartChannels([CH()], 3468, true, tf)).toEqual([]);
    expect(chartChannels([CH()], 3400, true, "M5")).toHaveLength(1);               // INSIDE shows at any distance
    for (const status of ["UNCONFIRMED", "EXPIRED", "INVALIDATED"] as const) expect(chartChannels([CH({ status })], 3468, true, "M5")).toEqual([]);
    expect(chartChannels([CH()], 3468, false, "M5")).toEqual([]);
  });
  it("the panel names the 2-touch rule, and only for fallback channels", () => {
    const card = (c: Channel) => renderToStaticMarkup(<ChannelsCard channels={[c]} signals={undefined} price={3468} />);
    expect(card(CH())).toContain("5m 2-touch rule");
    expect(card(CH({ status: "BREAKOUT", breakout: UP }))).toContain("5m 2-touch rule");
    expect(card(CH({ relaxed: undefined }))).not.toContain("2-touch rule");
  });
});

describe("a live fallback channel in place of an expired / invalidated 5m channel", () => {
  it("is drawn and listed; the dead one stays hidden", () => {
    for (const status of ["EXPIRED", "INVALIDATED"] as const) {
      const dead = CH({ id: "M5-old", status, relaxed: undefined, breakout: UP });
      expect(chartChannels([CH()], 3468, true, "M5").map((c) => c.id)).toEqual(["M5-r"]);
      expect(chartChannels([dead], 3468, true, "M5")).toEqual([]);
      const html = renderToStaticMarkup(<ChannelsCard channels={[dead, CH()]} signals={undefined} price={3468} />);
      expect(html).toContain('data-channel="M5-r"'); expect(html).not.toContain('data-channel="M5-old"'); expect(html).toContain("5m 2-touch rule");
    }
  });
});
