import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { CH_TF_SEC, chartChannels, logicalAt, projectLine, valueAt } from "./channelLines";
import { ChannelsCard } from "../components/Channels";
import type { Candle, Channel, ChannelSignal } from "./types";

const H = 3600;
const T0 = 1_800_000_000;
/** Bar i of the channel; bars after 10 sit behind a 3-bar time gap (a weekend), so the 10 -> 11 segment is 4 h long in time but 1 bar in bar-index space. */
const gapTs = (i: number) => T0 + (i > 10 ? i + 3 : i) * H;
const line = (base: number) => ({
  slope_per_bar: 1, anchor_ts: gapTs(0), intercept: base, value_last_bar: base + 11, value_now: base + 11 + 3,
  points: [0, 10, 11].map((i) => ({ ts: gapTs(i), price: base + i })),            // the LAST segment spans the gap
  touches: [{ ts: gapTs(0), price: base }],
});
const CH = (tf: string): Channel => ({
  id: `${tf}-x`, tf, upper: line(3740), lower: line(3700), width: 40, width_drift: 0, touches: 6, start_ts: gapTs(0), end_ts: gapTs(11),
  last_bar_ts: gapTs(11), now_ts: gapTs(11), status: "INSIDE", breakout: null, atr: 10, expiry_bars: 12, bars_since_breakout: null,
  expiry_bars_left: null });
const bars = (n: number, t0: number, sec: number): Candle[] => Array.from({ length: n }, (_, i) => ({ t: t0 + i * sec, o: 1, h: 2, l: 0, c: 1, closed: true }));

describe("v5.25.7 #14 valueAt takes slope_per_bar + channel-TF seconds", () => {
  const pts = line(3700).points.map((p) => ({ t: p.ts, v: p.price }));
  const after = (n: number) => gapTs(11) + n * H;
  it("without the slope it extends along the last segment's per-TIME slope, which the weekend gap flattens ($0.25 per hour)", () => {
    expect(valueAt(pts, after(4))).toBeCloseTo(3711 + 1, 6);                         // 4 bars of time = only $1
  });
  it("with the payload slope it extends $slope_per_bar per channel bar, whatever the last segment spans", () => {
    const ext = { slopePerBar: 1, tfSec: H };
    expect(valueAt(pts, after(4), ext)).toBeCloseTo(3711 + 4, 6);
    expect(valueAt(pts, after(0), ext)).toBe(3711);                                  // exactly at the last anchor
    expect(valueAt(pts, after(2), { slopePerBar: 2.5, tfSec: H / 2 })).toBeCloseTo(3711 + 2.5 * 4, 6);   // other TF seconds scale it
    expect(valueAt(pts, gapTs(5), ext)).toBeCloseTo(3705, 6);                        // inside the anchors the ext is not used
    expect(valueAt(pts, gapTs(0) - 1, ext)).toBeNull();                              // before the channel existed: still null
    expect(valueAt(pts, after(4), { slopePerBar: Number.NaN, tfSec: H })).toBeCloseTo(3712, 6);   // a bad slope falls back
    expect(valueAt(pts, after(4), { slopePerBar: 1, tfSec: 0 })).toBeCloseTo(3712, 6);
  });
  it("chartChannels threads each line's slope_per_bar and the channel TF's seconds onto the drawn line", () => {
    for (const [tf, sec] of [["H1", 3600], ["H4", 14400], ["D1", 86400]] as const) {
      const [c] = chartChannels([CH(tf)], 3711);
      expect(c!.lines.map((l) => l.ext)).toEqual([{ slopePerBar: 1, tfSec: sec }, { slopePerBar: 1, tfSec: sec }]);
    }
    expect(CH_TF_SEC.H1).toBe(3600);
    const noSlope = { ...CH("H1"), upper: { ...line(3740), slope_per_bar: undefined as unknown as number } };
    expect(chartChannels([noSlope], 3711)[0]!.lines[0]!.ext).toBeUndefined();
  });
  it("projectLine runs the line on along the payload slope when the chart's newest candle is a bar newer than the payload (not further)", () => {
    const l = chartChannels([CH("H1")], 3711)[0]!.lines[1]!;                         // lower: 3711 at the last anchor
    const c = bars(16, gapTs(0), H);                                                 // newest bar = last anchor + 1 h
    expect(projectLine(l, bars(40, gapTs(0), H)).every((q) => q.x <= logicalAt(c, gapTs(11)) + 1e-9)).toBe(true);   // a far-newer chart: no extension
    const proj = projectLine(l, c);
    const end = proj[proj.length - 1]!;
    expect(end.x).toBeCloseTo(logicalAt(c, c[c.length - 1]!.t), 6);                  // reaches the newest chart bar
    expect(end.v).toBeCloseTo(3700 + 11 + (c[c.length - 1]!.t - gapTs(11)) / H, 6);  // + $1 per channel bar of time since the last anchor
  });
  it("logicalAt keeps the median-gap handling for the newest bar (unchanged)", () => {
    const c = bars(50, T0, 300);
    expect(logicalAt(c, T0 + 49 * 300 + 150)).toBeCloseTo(49.5, 6);
    expect(logicalAt(c, T0 + 80 * 300)).toBeCloseTo(50, 6);
    const gappy = [...bars(10, T0, 300), ...bars(10, T0 + 9 * 300 + 3 * 86400, 300)];  // a weekend inside the series
    expect(logicalAt(gappy, gappy[gappy.length - 1]!.t + 150)).toBeCloseTo(19.5, 6);   // median bar (300 s), not the weekend gap
  });
});

describe("v5.25.7 #15 / #16 shadow rows in the panel", () => {
  const sig = (o: Partial<ChannelSignal>): ChannelSignal => ({
    id: "CH-BUY-M5-1", side: "BUY", source: "CHANNEL", kind: "REJECTION_CLOSE", trigger_type: "channel_breakout", shadow_only: true, counts: false,
    class: "extra", tf: "M5", zone_tf: "H1", zone_top: 3710, zone_bottom: 3710, entry: 3712, sl: 3700, tp1: 3736, tp2: 3760, rr1: 2, rr2: 4, close_ts: 1,
    ts: 1, h: 1, l: 1, note: "", tradeable: true, blocked: null,
    channel: { tf: "H1", direction: "BULLISH", trendline: "upper", line_at_entry: 3710, breakout_close: 3711, breakout_ts: 1, breakout_line: 3708,
      width: 40, measured_move: 3780, upper_touches: 3, lower_touches: 3 }, ...o } as unknown as ChannelSignal);
  const html = (s: ChannelSignal) => renderToStaticMarkup(<ChannelsCard channels={[]} signals={[s]} price={3700} />);
  it("a backfilled row names pre-invalidation / pre-expiry; a live row shows neither", () => {
    expect(html(sig({ backfill: "pre_invalidation" }))).toContain('data-channel-backfill="pre_invalidation"');
    expect(html(sig({ backfill: "pre_invalidation" }))).toContain("pre-invalidation (backfilled)");
    expect(html(sig({ backfill: "pre_expiry" }))).toContain("pre-expiry (backfilled)");
    expect(html(sig({}))).not.toContain("data-channel-backfill");
  });
  it("a projected-TP1 row says 'projected, no zone' and 'not tradeable' (still shadow only)", () => {
    const h = html(sig({ tp1_projected: true, tradeable: false, blocked: "projected TP1 (2.0R, no opposing zone): not tradeable, shadow measurement only" }));
    expect(h).toContain("projected, no zone");
    expect(h).toContain("data-channel-blocked");
    expect(h).toContain("shadow only");
  });
});
