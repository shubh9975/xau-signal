import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { channelView, hiddenFooter } from "./channels";
import { chartChannels } from "./channelLines";
import { ChannelsCard } from "../components/Channels";
import type { Channel } from "./types";

const TFS = ["W1", "D1", "H4", "H1", "M30", "M15", "M5"];
const LABEL: Record<string, string> = { M5: "5m", M15: "15m", M30: "30m", H1: "1h", H4: "4h", D1: "D", W1: "W" };
const line = (now: number) => ({ slope_per_bar: 1, anchor_ts: 1000, intercept: now - 60, value_last_bar: now - 1, value_now: now,
  touches: [1, 2, 3].map((i) => ({ ts: i, price: now - 50 + i })) });
const CH = (tf: string, status: Channel["status"], o: Partial<Channel> = {}): Channel => ({
  id: `${tf}-${status}`, tf, upper: line(3740), lower: line(3700), width: 40, width_drift: 0, touches: 6, start_ts: 1, end_ts: 2,
  now_ts: 2000, status, atr: 10, expiry_bars: 12, expiry_bars_left: status === "BREAKOUT" ? 7 : null,
  breakout: status === "INSIDE" ? null : { direction: "BULLISH", side: "BUY", trendline: "upper", close: 3745, line_value: 3738, ts: 10,
    close_ts: 3610, invalidated_ts: null }, ...o });

describe("v5.25.8 channels on every timeframe M5..W1", () => {
  it.each(TFS)("%s: active and near-price INSIDE channels are listed and drawn with the origin timeframe", (tf) => {
    for (const status of ["BREAKOUT", "PULLBACK_ENTRY", "INSIDE"] as const) {
      const c = CH(tf, status);
      const drawn = chartChannels([c], 3702);
      expect(drawn.map((d) => d.tf)).toEqual([tf]);
      expect(drawn[0]!.short).toBe(LABEL[tf]);
      expect(drawn[0]!.label.startsWith(`${LABEL[tf]} CH`)).toBe(true);
      expect(drawn[0]!.lines[0]!.ext?.tfSec).toBeGreaterThan(0);
      const html = renderToStaticMarkup(<ChannelsCard channels={[c]} signals={[]} price={3702} />);
      expect(html).toContain(`data-channel-tf="${tf}"`);
      expect(html).toContain(`${LABEL[tf]} channel`);
    }
  });

  it.each(TFS)("%s: UNCONFIRMED / EXPIRED / INVALIDATED stay hidden, a far INSIDE draws; the toggle hides everything", (tf) => {
    const hidden = [CH(tf, "UNCONFIRMED"), CH(tf, "EXPIRED"), CH(tf, "INVALIDATED")];
    expect(chartChannels(hidden, 3702)).toEqual([]);
    expect(hiddenFooter(channelView(hidden, 3702))).toBe("3 hidden: 1 expired · 1 invalidated · 1 unconfirmed");
    expect(chartChannels([CH(tf, "INSIDE")], 3720).map((d) => d.tf)).toEqual([tf]);  // $20 = 2 ATR from both lines: still drawn
    expect(chartChannels([CH(tf, "BREAKOUT"), CH(tf, "INSIDE")], 3702, false)).toEqual([]);
  });

  it("orders highest timeframe first, one near INSIDE per timeframe, never M1", () => {
    const shuffled = ["M5", "H1", "W1", "M30", "D1", "M15", "H4", "M1"];
    const v = channelView(shuffled.map((tf) => CH(tf, "BREAKOUT")), 3702);
    expect(v.active.map((c) => c.tf)).toEqual(TFS);
    const w = channelView(shuffled.flatMap((tf) => [CH(tf, "INSIDE"), CH(tf, "INSIDE", { id: `${tf}-2`, lower: line(3701) })]), 3702);
    expect(w.inside.map((c) => c.id)).toEqual(TFS.map((tf) => `${tf}-2`));
    expect(chartChannels([CH("M1", "BREAKOUT")], 3702)).toEqual([]);
  });
});
