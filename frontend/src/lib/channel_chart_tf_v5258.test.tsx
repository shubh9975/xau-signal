import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import chartSrc from "../chart/PriceChart.tsx?raw";
import { chartChannels } from "./channelLines";
import { channelTfRows, summaryRows } from "./summary";
import { ChannelsCard } from "../components/Channels";
import { SignalSummaryView } from "../components/SignalSummary";
import type { PerfBucket, PerfSummary, Performance } from "./api";
import type { Channel } from "./types";

const TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"];
const line = (now: number) => ({ slope_per_bar: 1, anchor_ts: 1000, intercept: now - 60, value_last_bar: now - 1, value_now: now,
  touches: [1, 2, 3].map((i) => ({ ts: i, price: now - 50 + i })) });
const CH = (tf: string, status: Channel["status"] = "BREAKOUT"): Channel => ({
  id: `${tf}-${status}`, tf, upper: line(3740), lower: line(3700), width: 40, width_drift: 0, touches: 6, start_ts: 1, end_ts: 2,
  now_ts: 2000, status, atr: 10, expiry_bars: 12, expiry_bars_left: 7,
  breakout: status === "INSIDE" ? null : { direction: "BULLISH", side: "BUY", trendline: "upper", close: 3745, line_value: 3738, ts: 10,
    close_ts: 3610, invalidated_ts: null } });
const drawn = (cs: Channel[], chartTf: string, show = true) => chartChannels(cs, 3702, show, chartTf).map((c) => c.tf).sort();

describe("v5.25.8 chart draws the selected timeframe's channels and higher only", () => {
  it.each(TFS.map((tf, i) => [tf, i] as const))("%s chart: lower timeframes are not drawn, equal and higher are", (chartTf, i) => {
    for (const status of ["BREAKOUT", "PULLBACK_ENTRY", "INSIDE"] as const)
      expect(drawn(TFS.map((t) => CH(t, status)), chartTf)).toEqual(TFS.slice(i).sort());
  });
  it("daily chart: only D and W (no 5m stub)", () => {
    expect(drawn(TFS.map((t) => CH(t)), "D1")).toEqual(["D1", "W1"]);
    expect(drawn([CH("M5")], "D1")).toEqual([]);
  });
  it("visibility rules and the toggle still apply on top of the filter", () => {
    expect(drawn([CH("D1", "EXPIRED"), CH("W1", "INVALIDATED"), CH("H4", "UNCONFIRMED")], "H1")).toEqual([]);
    expect(drawn([CH("D1", "INSIDE")], "H1")).toEqual(["D1"]);
    expect(drawn(TFS.map((t) => CH(t)), "M5", false)).toEqual([]);
  });
  it("the price chart passes its own timeframe to the filter", () => {
    expect(chartSrc).toContain("chartChannels(snapshot?.channels, price, showChannels, tf, showUnconfirmed)");
  });
  it("the panel still lists every timeframe with its chip", () => {
    const html = renderToStaticMarkup(<ChannelsCard channels={TFS.map((t) => CH(t))} signals={[]} price={3702} showOnChart onShowOnChart={() => {}} />);
    for (const t of TFS) expect(html).toContain(`data-channel-tf="${t}"`);
    expect(html).toContain("chart timeframe and higher");
  });
});

const B = (o: Partial<PerfBucket> = {}): PerfBucket => ({ signals: 0, closed: 0, open: 0, wins: 0, win_rate: null, avg_r: null, total_r: 0, max_dd_r: 0, outcomes: {}, ...o });
const byTf = Object.fromEntries(TFS.map((t) => [t, B()]));
const SUM: PerfSummary = { days: 7, live: B(), shadow_other: B(), shadow_channel: B({ signals: 12, closed: 11, open: 1, wins: 4, win_rate: 36.4, avg_r: 0.1 }),
  shadow_channel_by_tf: { ...byTf, M5: B({ signals: 10, closed: 10, wins: 3, win_rate: 30, avg_r: -0.2 }),
    H4: B({ signals: 2, closed: 1, open: 1, wins: 1, win_rate: 100, avg_r: 3 }) } };
const rowHtml = (html: string, tf: string) => html.split(`data-channel-tf-row="${tf}"`)[1]?.split("</tr>")[0] ?? "";
const view = (summary: PerfSummary) => renderToStaticMarkup(
  <SignalSummaryView data={{ summary, daily_cap: 1 } as unknown as Performance} feed={null} conn="open" snap={undefined} />);

describe("v5.25.8 shadow channel performance by timeframe", () => {
  it("one row per timeframe, M5 .. W1, next to the mixed total", () => {
    expect(channelTfRows(SUM).map((r) => r.tf)).toEqual(TFS);
    expect(channelTfRows(SUM).map((r) => r.label)).toEqual(["5m", "15m", "30m", "1h", "4h", "D", "W"]);
    const total = summaryRows(SUM)[1]!;
    expect([total.signals, total.winRate]).toEqual([12, 36.4]);
    expect(total.note).toContain("all timeframes");
    const html = view(SUM);
    expect(rowHtml(html, "M5")).toContain("30%"); expect(rowHtml(html, "M5")).toContain("-0.20R");
    expect(rowHtml(html, "H4")).toContain("100%"); expect(rowHtml(html, "H4")).toContain("+3.00R"); expect(rowHtml(html, "H4")).toContain("1 open");
    expect(rowHtml(html, "W1")).toContain("–"); expect(rowHtml(html, "W1")).not.toContain("%");
    expect(html.indexOf('data-book="shadow_channel"')).toBeLessThan(html.indexOf('data-channel-tf-row="M5"'));
    expect(html.indexOf('data-channel-tf-row="W1"')).toBeLessThan(html.indexOf('data-book="shadow_other"'));
  });
  it("an 'other' row only when the server sends one; no rows without a breakdown", () => {
    expect(channelTfRows({ ...SUM, shadow_channel_by_tf: { ...byTf, other: B({ signals: 1 }) } }).map((r) => r.tf)).toEqual([...TFS, "other"]);
    expect(channelTfRows({ ...SUM, shadow_channel_by_tf: undefined })).toEqual([]);
    expect(channelTfRows(undefined)).toEqual([]);
    expect(view({ ...SUM, shadow_channel_by_tf: undefined })).not.toContain("data-channel-tf-row");
  });
});
