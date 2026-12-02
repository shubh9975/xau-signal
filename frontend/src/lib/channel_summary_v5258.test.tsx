import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ChannelsCard } from "../components/Channels";
import { chartChannels } from "./channelLines";
import { channelSummary, channelView } from "./channels";
import type { Channel } from "./types";

const line = (now: number, slope: number, n: number) => ({ slope_per_bar: slope, anchor_ts: 1000, intercept: now - slope, value_last_bar: now, value_now: now,
  touches: Array.from({ length: n }, (_, i) => ({ ts: i, price: now })) });
const CH = (tf: string, status: Channel["status"], o: { slopes?: [number, number]; touches?: [number, number] } = {}): Channel => {
  const [u, l] = o.slopes ?? [-2.6, -2.7], [a, b] = o.touches ?? [3, 3];
  return { id: `${tf}-${status}`, tf, upper: line(3640, u, a), lower: line(3400, l, b), width: 240, width_drift: 5, touches: a + b, start_ts: 1, end_ts: 2,
    now_ts: 2000, status, breakout: null, atr: 20, expiry_bars: 12, expiry_bars_left: null };
};
const PRICE = 3600;       // $40 under the upper line = 2.00 ATR
const ROWS = [CH("M5", "INSIDE", { slopes: [0.3, 0.2], touches: [3, 4] }), CH("M30", "EXPIRED"), CH("H1", "UNCONFIRMED", { slopes: [0.4, -0.1] }),
  CH("H4", "INSIDE"), CH("D1", "INVALIDATED", { slopes: [1.7, 1.7], touches: [3, 6] })];
const html = (channels: Channel[] | undefined) => renderToStaticMarkup(<ChannelsCard channels={channels} signals={[]} price={PRICE} />);
const cells = (h: string, tf: string) => [...h.match(new RegExp(`<tr data-summary-tf="${tf}".*?</tr>`))![0].matchAll(/<td[^>]*>(.*?)<\/td>/g)].map((m) => m[1]);

describe("channels panel: one status row per timeframe", () => {
  it("always has all seven timeframes, 5m to W, with 'none' where there is no channel", () => {
    const rows = channelSummary(ROWS, PRICE);
    expect(rows.map((r) => r.tf)).toEqual(["M5", "M15", "M30", "H1", "H4", "D1", "W1"]);
    expect(rows.filter((r) => r.status === null).map((r) => r.tf)).toEqual(["M15", "W1"]);
    expect(cells(html(ROWS), "M15")).toEqual(["15m", "none", "-", "-", "-"]);
    expect(channelSummary([], PRICE).every((r) => r.status === null)).toBe(true);
  });
  it("shows state, direction, upper+lower touches and nearest-line distance in ATR, hidden states included", () => {
    const h = html(ROWS);
    expect(cells(h, "M5")).toEqual(["5m", "INSIDE", "rising", "3+4", "2.00 ATR"]);
    expect(cells(h, "M30")).toEqual(["30m", "EXPIRED", "falling", "3+3", "2.00 ATR"]);
    expect(cells(h, "H1")).toEqual(["1h", "UNCONFIRMED", "mixed", "3+3", "2.00 ATR"]);
    expect(cells(h, "D1")).toEqual(["D", "INVALIDATED", "rising", "3+6", "2.00 ATR"]);
    expect(cells(html([CH("W1", "BREAKOUT")]), "W1")[1]).toBe("BREAKOUT");
    expect(cells(html([CH("W1", "PULLBACK_ENTRY")]), "W1")[1]).toBe("PULLBACK ENTRY");
    expect(channelSummary([CH("H4", "INSIDE")], null)[4]!.atrs).toBeNull();
  });
  it("keeps the 'Price inside a channel' section and changes nothing about what is listed or drawn", () => {
    const h = html(ROWS);
    expect(h).toContain("Price inside a channel");
    expect(h).toContain("nearest line 2.00 ATR away");
    expect(h).toContain("3 hidden: 1 expired · 1 invalidated · 1 unconfirmed");
    expect(channelView(ROWS, PRICE).inside.map((c) => c.tf)).toEqual(["H4", "M5"]);
    expect(chartChannels(ROWS, PRICE, true, "H1").map((c) => c.tf)).toEqual(["H4"]);
    expect(chartChannels(ROWS, PRICE, true, "M5").map((c) => c.tf).sort()).toEqual(["H4", "M5"]);
  });
  it("is left out until the server has sent channels (so it never says 'none' without data)", () => {
    expect(html(undefined)).not.toContain("data-channel-summary");
    expect(html([])).toContain("data-channel-summary");
  });
});
