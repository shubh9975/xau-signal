import { brokenLine, channelView, tfName } from "./channels";
import type { Candle, Channel } from "./types";

/** v5.25.7 channels drawn on the price chart (display only). Same visibility filter as the Channels panel: BREAKOUT / PULLBACK_ENTRY
 *  plus the INSIDE channel of each timeframe at any distance from price; EXPIRED / INVALIDATED are never drawn, UNCONFIRMED only with the
 *  opt-in "Unconfirmed" preview. */

export interface ChartPoint { t: number; v: number }
/** v5.25.7 (A4-LOW-7, approved): how to run a line past its last anchor: `slopePerBar` ($ per CHANNEL-TF bar, from the payload) and that
 *  timeframe's seconds. The last segment's per-TIME slope is wrong when that segment spans a weekend / holiday gap (the line is straight in
 *  bar-index space, not in time), so the payload slope is used whenever it is known. */
export interface LineExt { slopePerBar: number; tfSec: number }
export interface ChartChannelLine { kind: "upper" | "lower"; pts: ChartPoint[]; broken: boolean; ext?: LineExt }
export const CH_TF_SEC: Record<string, number> = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
export interface ChartChannel {
  id: string; tf: string; status: Channel["status"]; direction: "BULLISH" | "BEARISH" | null; lines: ChartChannelLine[]; label: string;
  short: string;                  // v5.25.8: origin timeframe only ("5m"), drawn when there is no room for `label`
}

/** Piecewise-linear value of a line at time `t` (anchors are straight in time between neighbours; see channels.line_points).
 *  Before the first anchor: null (the channel did not exist yet). After the last anchor: extended along the last segment's slope. */
export function valueAt(pts: readonly ChartPoint[], t: number, ext?: LineExt): number | null {
  const n = pts.length;
  if (!n) return null;
  const first = pts[0]!, last = pts[n - 1]!;
  if (t < first.t) return null;
  if (n === 1) return first.v;
  if (t >= last.t) {
    if (ext && ext.tfSec > 0 && Number.isFinite(ext.slopePerBar)) return last.v + (ext.slopePerBar * (t - last.t)) / ext.tfSec;
    const prev = pts[n - 2]!;
    return last.v + ((last.v - prev.v) / (last.t - prev.t || 1)) * (t - last.t);
  }
  for (let i = 1; i < n; i++) {
    const a = pts[i - 1]!, b = pts[i]!;
    if (t <= b.t) return a.v + ((b.v - a.v) * (t - a.t)) / (b.t - a.t || 1);
  }
  return last.v;
}

/** Fractional logical bar index of time `t` on the CHART timeframe (so a line is exact between bars and on any timeframe M5..D1).
 *  Past the newest bar it extends by that bar's duration; before the first bar it is -1 + fraction (clamped to -1 by callers).
 *  The last bar uses the MEDIAN inter-bar gap, not the previous gap: after a weekend/holiday gap the previous gap would
 *  compress the fractional x of the `now` point by up to ~1 bar. */
export function logicalAt(candles: readonly Candle[], t: number): number {
  const n = candles.length;
  if (!n) return -1;
  let lo = 0, hi = n - 1, i = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (candles[m]!.t <= t) { i = m; lo = m + 1; } else hi = m - 1; }
  if (i < 0) return -1;
  const dur = i + 1 < n ? candles[i + 1]!.t - candles[i]!.t : i > 0
    ? [...Array(n - 1)].map((_, k) => candles[k + 1]!.t - candles[k]!.t).sort((a, b) => a - b)[Math.floor((n - 1) / 2)]!
    : 0;
  return dur > 0 ? i + Math.min((t - candles[i]!.t) / dur, 1) : i;       // at most one bar past the newest candle
}

const toPts = (c: Channel, key: "upper" | "lower"): ChartPoint[] => {
  const ln = c[key];
  const pts = (ln.points ?? []).map((p) => ({ t: p.ts, v: p.price }));
  if (!pts.length) pts.push({ t: ln.anchor_ts, v: ln.intercept });                // older payload: the first anchor only
  const last = pts[pts.length - 1]!;
  const now = c.now_ts ?? c.last_bar_ts;
  if (now != null && now > last.t) pts.push({ t: now, v: ln.value_now });          // run the line out to the current bar
  return pts;
};

const lineExt = (c: Channel, key: "upper" | "lower"): LineExt | undefined => {
  const m = c[key].slope_per_bar, sec = CH_TF_SEC[c.tf];
  return typeof m === "number" && Number.isFinite(m) && sec ? { slopePerBar: m, tfSec: sec } : undefined;
};

export const statusTag = (c: Channel): string => {
  const arrow = c.breakout?.direction === "BULLISH" ? " ↑" : c.breakout?.direction === "BEARISH" ? " ↓" : "";
  if (c.status === "BREAKOUT") return `${tfName(c.tf)} CH BREAKOUT${arrow}`;
  if (c.status === "PULLBACK_ENTRY") return `${tfName(c.tf)} CH PULLBACK${arrow}`;
  if (c.status === "UNCONFIRMED") return `${tfName(c.tf)} CH UNCONFIRMED`;
  return `${tfName(c.tf)} CH`;
};

/** v5.25.8: a chart draws its own timeframe's channel and every HIGHER one (same rule as the sweep markers): a lower-timeframe channel
 *  collapses into a steep stub inside a few chart bars. Chart drawing only; the Channels panel lists every timeframe. */
export const onChartTf = (channelTf: string, chartTf: string): boolean => (CH_TF_SEC[channelTf] ?? 0) >= (CH_TF_SEC[chartTf] ?? 0);

/** The channels to draw. `show` false = nothing. `chartTf` = the chart's candle timeframe (lower-timeframe channels are not drawn).
 *  Order: INSIDE first, active last (so the highlighted lines sit on top). */
export function chartChannels(channels: Channel[] | undefined, price: number | null | undefined, show = true, chartTf?: string,
  preview = false): ChartChannel[] {
  if (!show) return [];
  const v = channelView(channels, price);
  const out: ChartChannel[] = [];
  for (const c of preview ? channels ?? [] : []) {                       // opt-in preview, drawn first (underneath everything else)
    if (c.status !== "UNCONFIRMED" || !CH_TF_SEC[c.tf] || (chartTf && !onChartTf(c.tf, chartTf))) continue;
    out.push({
      id: c.id, tf: c.tf, status: c.status, direction: c.breakout?.direction ?? null, label: statusTag(c), short: tfName(c.tf),
      lines: (["upper", "lower"] as const).map((k) => ({ kind: k, pts: toPts(c, k), broken: false, ext: lineExt(c, k) })),
    });
  }
  for (const c of [...v.inside, ...v.active.slice().reverse()]) {
    if (c.status === "UNCONFIRMED" || c.status === "EXPIRED" || c.status === "INVALIDATED") continue;
    if (chartTf && !onChartTf(c.tf, chartTf)) continue;
    const active = c.status === "BREAKOUT" || c.status === "PULLBACK_ENTRY";
    const broken = active ? (brokenLine(c) === c.upper ? "upper" : "lower") : null;
    out.push({
      id: c.id, tf: c.tf, status: c.status, direction: c.breakout?.direction ?? null, label: statusTag(c), short: tfName(c.tf),
      lines: (["upper", "lower"] as const).map((k) => ({ kind: k, pts: toPts(c, k), broken: broken === k, ext: lineExt(c, k) })),
    });
  }
  return out;
}

/** Style by status. INSIDE = muted cyan, dashed; the broken line of an active setup = bright, in the breakout direction's colour
 *  (emerald up / rose down); the intact opposite boundary stays subtle. Never green/red zone fills, never gold (marked), never violet (sweeps). */
export const CH_INSIDE: readonly [number, number, number] = [96, 165, 190];
export const CH_UP: readonly [number, number, number] = [16, 185, 129];
export const CH_DOWN: readonly [number, number, number] = [244, 63, 94];
export function lineStyle(c: ChartChannel, l: ChartChannelLine): { rgb: readonly [number, number, number]; alpha: number; width: number; dash: number[] } {
  if (c.status === "UNCONFIRMED") return { rgb: CH_INSIDE, alpha: 0.3, width: 1, dash: [2, 6] };   // preview: faintest
  if (c.status === "INSIDE") return { rgb: CH_INSIDE, alpha: 0.55, width: 1, dash: [6, 4] };
  const rgb = c.direction === "BEARISH" ? CH_DOWN : CH_UP;
  return l.broken ? { rgb, alpha: 0.95, width: 2, dash: [] } : { rgb: CH_INSIDE, alpha: 0.4, width: 1, dash: [3, 4] };
}

/** x of a fractional bar position. The chart library answers 0 (the left edge) for any non-whole logical index, so interpolate
 *  between the two whole bars around it. */
export function barX(logical: number, coord: (i: number) => number | null): number | null {
  const i = Math.floor(logical), a = coord(i);
  if (a == null || logical === i) return a;
  const b = coord(i + 1);
  return b == null ? null : a + (b - a) * (logical - i);
}

/** Screen-ready polyline for one line on the chart's candles: [logical index, price] pairs from the channel's first anchor to now. */
export function projectLine(l: ChartChannelLine, candles: readonly Candle[]): { x: number; v: number }[] {
  if (candles.length < 2) return [];
  const t0 = candles[0]!.t;
  const out = l.pts.filter((p) => p.t >= t0).map((p) => ({ x: logicalAt(candles, p.t), v: p.v }));
  if (l.pts.length && l.pts[0]!.t < t0) {                                       // began before the loaded history: clip at bar 0
    const v0 = valueAt(l.pts, t0, l.ext);
    if (v0 != null) out.unshift({ x: 0, v: v0 });
  }
  const newest = candles[candles.length - 1]!.t, lastPt = l.pts[l.pts.length - 1];
  const bar = newest - candles[candles.length - 2]!.t;
  if (out.length >= 2 && lastPt && lastPt.t >= t0 && lastPt.t < newest && newest - lastPt.t <= 2 * bar) {   // the payload is at most 2 chart bars behind: run on along the slope
    const v1 = valueAt(l.pts, newest, l.ext);
    if (v1 != null) out.push({ x: logicalAt(candles, newest), v: v1 });
  }
  return out.length >= 2 ? out : [];
}
