import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { channelBadge, channelShadowSignals, channelView, hasActiveChannel, hiddenFooter, shadowBadgeText } from "./channels";
import { ChannelsCard } from "../components/Channels";
import type { Channel, ChannelSignal } from "./types";

const line = (now: number, n = 3) => ({ slope_per_bar: 1, anchor_ts: 1, intercept: now - 60, value_last_bar: now - 1, value_now: now,
  touches: Array.from({ length: n }, (_, i) => ({ ts: i, price: now - 50 + i })) });
const CH = (tf: string, status: Channel["status"], o: Partial<Channel> = {}): Channel => ({
  id: `${tf}-${status}`, tf, upper: line(3740), lower: line(3700), width: 40, width_drift: 0, touches: 6, start_ts: 1, end_ts: 2,
  status, breakout: null, atr: 10, expiry_bars: 12, bars_since_breakout: null, expiry_bars_left: null, ...o });
const BRK = (dir: "BULLISH" | "BEARISH") => ({ direction: dir, side: dir === "BULLISH" ? "BUY" : "SELL", trendline: dir === "BULLISH" ? "upper" : "lower",
  close: 3745, line_value: 3738, ts: 10, close_ts: 3610, invalidated_ts: null }) as Channel["breakout"];
const SIG = (o: Partial<ChannelSignal> = {}): ChannelSignal => ({
  id: "CH-BUY-M5-1", side: "BUY", source: "CHANNEL", zone_top: 3740.5, zone_bottom: 3740.5, zone_tf: "H4", tf: "M5", ts: 1, close_ts: 301,
  h: 3743, l: 3740.3, kind: "REJECTION_CLOSE", strength: 0, entry: 3742, sl: 3732, tp1: 3770, tp2: 3781.5, rr1: 2.8, rr2: 3.95, note: "",
  counts: false, trigger_type: "channel_breakout", shadow_only: true, class: "extra", tradeable: true, blocked: null, risk_usd: 10,
  channel: { tf: "H4", direction: "BULLISH", trendline: "upper", line_at_entry: 3740.5, breakout_close: 3745, breakout_ts: 1, breakout_line: 3738,
    width: 40, measured_move: 3778, upper_touches: 3, lower_touches: 3 }, ...o });

describe("v5.25.7 channels panel filtering", () => {
  it("active setups first (PULLBACK_ENTRY then BREAKOUT), hidden statuses omitted with a footer count", () => {
    const all = [CH("H1", "BREAKOUT", { breakout: BRK("BULLISH"), expiry_bars_left: 7 }), CH("H4", "PULLBACK_ENTRY", { breakout: BRK("BULLISH") }),
      CH("D1", "EXPIRED"), CH("D1", "INVALIDATED"), CH("H1", "UNCONFIRMED")];
    const v = channelView(all, 3720);
    expect(v.active.map((c) => c.status)).toEqual(["PULLBACK_ENTRY", "BREAKOUT"]);
    expect(v.inside).toEqual([]);
    expect(hiddenFooter(v)).toBe("3 hidden: 1 expired · 1 invalidated · 1 unconfirmed");
    expect(hasActiveChannel(all)).toBe(true);
    expect(hasActiveChannel([CH("D1", "EXPIRED"), CH("H1", "INSIDE")])).toBe(false);
  });
  it("INSIDE: listed at any distance from price (approved), at most 1 per timeframe (the nearest)", () => {
    const near = CH("H1", "INSIDE", { id: "near" });                          // lower line 3700, price 3712 -> $12
    const nearer = CH("H1", "INSIDE", { id: "nearer", lower: line(3708) });   // $4
    const far = CH("H4", "INSIDE", { id: "far", atr: 5 });                    // $12 = 2.4 ATR
    const v = channelView([near, nearer, far], 3712);
    expect(v.inside.map((c) => c.id)).toEqual(["far", "nearer"]);             // H4 before H1
    expect(v.hidden.INSIDE_EXTRA).toBe(1);
    expect(channelView([near], 3720).inside.map((c) => c.id)).toEqual(["near"]);       // mid-channel
    expect(channelView([near], undefined).inside.map((c) => c.id)).toEqual(["near"]);  // no price yet
    expect(channelView([CH("H1", "INSIDE", { atr: 0 })], 3701).inside).toHaveLength(1);
  });
  it("badge summarises active / inside / shadow, 'none' otherwise", () => {
    expect(channelBadge([CH("H1", "PULLBACK_ENTRY", { breakout: BRK("BULLISH") }), CH("H4", "INSIDE")], 3702, [SIG()]))
      .toBe("1 pullback entry · 1 inside · 1 shadow");
    expect(channelBadge([CH("D1", "EXPIRED")], 3720, [])).toBe("none");
    expect(channelBadge(undefined, undefined, undefined)).toBe("none");
  });
});

describe("v5.25.7 channels panel rendering", () => {
  it("active row shows direction, broken line level, distance from price and expiry bars left of 12", () => {
    const c = CH("H1", "BREAKOUT", { breakout: BRK("BULLISH"), bars_since_breakout: 5, expiry_bars_left: 7 });
    const html = renderToStaticMarkup(<ChannelsCard channels={[c]} signals={[]} price={3750} />);
    expect(html).toContain("1h channel bullish breakout"); expect(html).toContain("BREAKOUT");
    expect(html).toContain("Broken upper line 3,740.00"); expect(html).toContain("$10.00 below price");
    expect(html).toContain("7/12 1h bars left");
  });
  it("inside row shows upper / lower levels, width and touches; hidden rows never render", () => {
    const html = renderToStaticMarkup(<ChannelsCard channels={[CH("D1", "INSIDE", { atr: 30 }), CH("H4", "EXPIRED")]} signals={[]} price={3735} />);
    expect(html).toContain("D channel"); expect(html).toContain("Upper 3,740.00"); expect(html).toContain("Lower 3,700.00");
    expect(html).toContain("width $40.00"); expect(html).toContain("3+3 touches");
    expect(html).not.toContain('data-status="EXPIRED"'); expect(html).toContain("1 hidden: 1 expired");
  });
  it("empty state", () => {
    expect(renderToStaticMarkup(<ChannelsCard channels={undefined} signals={undefined} price={3700} />)).toContain("No channel to show");
  });
});

describe("v5.25.7 channel shadow signal badge (never COUNTS)", () => {
  it("SHADOW · channel breakout · TF with direction, broken line, SL, TP1, TP2 measured move", () => {
    const html = renderToStaticMarkup(<ChannelsCard channels={[]} signals={[SIG()]} price={3742} />);
    expect(html).toContain("SHADOW · channel breakout · 4h");
    expect(html).toContain("bullish"); expect(html).toContain("Broken line 3,740.50");
    expect(html).toContain("SL 3,732.00 ($10.00)"); expect(html).toContain("TP1 3,770.00 (2.8R)");
    expect(html).toContain("TP2 3,781.50 (measured move)");
    expect(html).toContain("does not use the 1/day COUNTS trade");
    expect(html).not.toMatch(/>COUNTS</);
    expect(shadowBadgeText(SIG({ channel: { ...SIG().channel, tf: "D1" } }))).toBe("SHADOW · channel breakout · D");
  });
  it("only channel_breakout rows with counts=false are shown; blocked ones say why", () => {
    const other = { ...SIG({ id: "x" }), trigger_type: "Zone" } as unknown as ChannelSignal;
    const leaked = { ...SIG({ id: "y" }), counts: true } as unknown as ChannelSignal;
    expect(channelShadowSignals([SIG(), other, leaked]).map((s) => s.id)).toEqual(["CH-BUY-M5-1"]);
    const html = renderToStaticMarkup(<ChannelsCard channels={[]} signals={[SIG({ tradeable: false,
      blocked: "pattern conflict: Double Top H4 confirmed", rr_warning: "pattern conflict: Double Top H4 confirmed" })]} price={3742} />);
    expect(html).toContain("not tradeable"); expect(html).toContain("pattern conflict: Double Top H4 confirmed");
  });
});
