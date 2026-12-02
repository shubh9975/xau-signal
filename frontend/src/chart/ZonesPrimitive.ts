import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, Logical,
  PrimitivePaneViewZOrder, SeriesAttachedParameter, SeriesType, Time,
} from "lightweight-charts";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import { barIndexAt, fmtPrice } from "../lib/time";
import { TF_LABEL } from "../lib/ladder";
import { barX, type ChartChannel, lineStyle, projectLine } from "../lib/channelLines";
import { bosVisible, ictColour, ictX, type BosMark, type FvgMark } from "../lib/ict";
import { poolX0, POOL_RGB, type PoolMark } from "../lib/poolMarks";
import { levelX0, markerTriangle, markX, SWEEP_RGB, type SweepMark } from "../lib/sweepMarks";
import type { Candle, SrLevel, Zone } from "../lib/types";

/**
 * The ONLY drawings on the chart canvas: zone bands (30m / 1h / 4h / daily / weekly) and your marked levels.
 *   • band from the first of its 3 touches to the right edge, exact top/bottom
 *   • label: range, timeframe and touch count, e.g. "3,841.13–3,853.62 · 1h · 3x"
 *   • colours by CURRENT role: support = GREEN, resistance = RED (no yellow on zone bands);
 *              a flipped zone (SBR = now resistance, RBS = now support) keeps its new role's colour, drawn dashed;
 *              your marked levels = gold line
 * A broken support is never drawn as support: a flipped zone always takes its NEW role's colour.
 */

export interface MarkedLevel { tf: string; top: number; bottom: number; label: string }
/** v5.20 ring: `counts` = the day's counting trade, `tradeable` false = confirmed but the risk rules refuse it. */
export interface Ring {
  ts: number; h: number; l: number; side: "BUY" | "SELL"; counts: boolean; tradeable?: boolean; tf?: string;
  active?: boolean;   // v5.22: false = no trade / timeframes disagree -> neutral grey dashed ring, never a BUY/SELL colour
}

/** v5.25.8 (approved): one small origin-timeframe tag per ringed candle ("5m", or "5m 1h" when two timeframes ring the same bar),
 *  lowest timeframe first. Exported for tests. */
export function ringTags(rings: readonly Ring[]): { ts: number; h: number; l: number; text: string }[] {
  const by = new Map<number, { h: number; l: number; tfs: Set<string> }>();
  for (const r of rings) {
    if (!r.tf) continue;
    const g = by.get(r.ts) ?? { h: r.h, l: r.l, tfs: new Set<string>() };
    g.tfs.add(r.tf);
    by.set(r.ts, g);
  }
  const rank = (tf: string) => ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"].indexOf(tf);
  return [...by].map(([ts, g]) => ({ ts, h: g.h, l: g.l, text: [...g.tfs].sort((a, b) => rank(a) - rank(b)).map((t) => TF_LABEL[t] ?? t).join(" ") }));
}

/** Ring style (exported for tests). The only text by a ring is its timeframe tag (ringTags); a ring is coloured
 *  by side only when the signal is an active trade; no-trade / disagreement rings are neutral grey and dashed. */
export function ringStyle(r: Ring): { width: number; dash: number[]; neutral: boolean } {
  const active = r.active ?? r.tradeable !== false;
  return { width: active && r.counts ? 3 : 2, dash: active ? [] : [4, 3], neutral: !active };
}

/** Collision-aware label placement (exported for tests): the first candidate rect that stays inside the pane and
 *  touches none of `blocked` (other labels, candle bodies/wicks, the pop-up corner); null if every candidate collides. */
export function placeLabel(cands: Rect[], blocked: Rect[], W: number, H: number): Rect | null {
  for (const r of cands) {
    if (r.x < 2 || r.y < 0 || r.x + r.w > W - 2 || r.y + r.h > H) continue;
    if (!blocked.some((b) => hits(b, r))) return r;
  }
  return null;
}

/** The chart corner the HTML pop-up covers (right-16 / top-2 / w-80 over the pane): canvas labels stay out of it. */
export const POPUP_RESERVE = { w: 340, h: 230 };

export interface ZoneOverlayData {
  zones: Zone[];
  candles: Candle[];
  marked: MarkedLevel[];
  price?: number;
  sr?: SrLevel[];     // display-only swing SR fallback: labeled "SR", never "3x", never a zone
  rings?: Ring[];   // confirming candles (this chart's timeframe)
  chartTf?: string;   // the chart's own timeframe (a sweep marker sits exactly on its bar only on its own timeframe)
  fvgs?: FvgMark[];   // v5.25.8 open fair value gaps (boxes, display only)
  bos?: BosMark[];    // v5.25.8 breaks of structure (display only)
  pools?: PoolMark[];   // v5.25.7 resting liquidity (faint dotted slate, display only; already filtered by lib/poolMarks.chartPoolMarks)
  sweeps?: SweepMark[];   // v5.25.7 liquidity sweeps (violet, display only; already filtered by lib/sweepMarks.chartSweepMarks)
  channels?: ChartChannel[];   // v5.25.7 parallel-trendline channels (display only; already filtered by lib/channelLines.chartChannels)
}

type Kind = "SUPPORT" | "RESISTANCE" | "SBR" | "RBS";
export const ZONE_COL: Record<Kind | "MARKED", readonly [number, number, number]> = {
  SUPPORT: [34, 197, 94],      // green
  RESISTANCE: [239, 68, 68],   // red
  SBR: [239, 68, 68],          // broken support = resistance now: red, dashed
  RBS: [34, 197, 94],          // broken resistance = support now: green, dashed
  MARKED: [232, 184, 74],
};
const FONT = "600 10px ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif";
const rgba = (c: readonly number[], a: number) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

/** The zone's CURRENT meaning. Born from swing lows = support; a flipped support is resistance (SBR). */
export function zoneKind(z: Zone): Kind {
  const bornSupport = (z.born ?? (z.touch_list?.[0]?.from_side === "below" ? "RESISTANCE" : "SUPPORT")) === "SUPPORT";
  if (z.flipped) return bornSupport ? "SBR" : "RBS";
  return bornSupport ? "SUPPORT" : "RESISTANCE";
}

/** Colour by where the zone sits against the live price: above = resistance = RED, below = support = GREEN.
 *  Only a zone price is inside falls back to its own kind. */
export function zoneColor(z: Zone, price?: number): readonly [number, number, number] {
  if (price != null && isFinite(price)) {
    if (z.top < price) return ZONE_COL.SUPPORT;
    if (z.bottom > price) return ZONE_COL.RESISTANCE;
  }
  return ZONE_COL[zoneKind(z)];
}

export function zoneLabel(z: Zone): string {
  return `${fmtPrice(z.bottom)}–${fmtPrice(z.top)} · ${TF_LABEL[z.tf] ?? z.tf} · ${z.touches}x`;
}

export interface Rect { x: number; y: number; w: number; h: number }
const hits = (a: Rect, b: Rect) => a.x < b.x + b.w + 2 && b.x < a.x + a.w + 2 && a.y < b.y + b.h + 1 && b.y < a.y + a.h + 1;

class Renderer implements IPrimitivePaneRenderer {
  constructor(private src: ZonesPrimitive, private layer: "fill" | "ink") {}

  draw(target: CanvasRenderingTarget2D): void {
    const { chart, series, data: d } = this.src;
    if (!chart || !series || !d.candles.length) return;
    const ts = chart.timeScale();
    const fill = this.layer === "fill";
    // x of any bar position, whole or not (the library itself answers 0, the left edge, between two bars)
    const barPos = (logical: number) => barX(logical, (i) => ts.logicalToCoordinate(i as Logical));
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const W = mediaSize.width;
      const xOf = (t: number): number => {
        const i = barIndexAt(d.candles, t);
        const x = ts.logicalToCoordinate((i < 0 ? -1 : i) as Logical);
        return x == null ? 0 : x;
      };
      const placed: Rect[] = [];
      const edge: { z: Zone; up: boolean }[] = [];
      // v5.22: labels never sit on candles, on each other, or under the top-right pop-up
      const candleBoxes: Rect[] = [];
      const vr = fill ? null : ts.getVisibleLogicalRange();
      if (vr) {
        for (let i = Math.max(0, Math.floor(vr.from)); i <= Math.min(d.candles.length - 1, Math.ceil(vr.to)); i++) {
          const c = d.candles[i]!;
          const x = ts.logicalToCoordinate(i as Logical);
          const yH = series.priceToCoordinate(c.h), yL = series.priceToCoordinate(c.l);
          if (x == null || yH == null || yL == null) continue;
          candleBoxes.push({ x: x - 4, y: yH - 1, w: 8, h: yL - yH + 2 });
        }
      }
      const reserve: Rect = { x: W - POPUP_RESERVE.w, y: 0, w: POPUP_RESERVE.w, h: POPUP_RESERVE.h };
      const xsFrom = (x0: number, tw: number): number[] => {                 // left -> right, then the far left
        const xs: number[] = [];
        for (let x = x0; x + tw <= W - 2; x += 36) xs.push(x);
        return [...xs, 6];
      };
      const put = (tw: number, ys: number[], xs: number[]): Rect | null => {
        const cands = ys.flatMap((y) => xs.map((x) => ({ x, y, w: tw, h: 15 })));
        return placeLabel(cands, [...placed, reserve, ...candleBoxes], W, mediaSize.height)
          ?? placeLabel(cands, [...placed, reserve], W, mediaSize.height);      // crowded: allow over candles, never over text
      };
      // v5.25.7 channels: sloping lines on the BOTTOM layer (behind candles, zone bands and every ink-layer line / label).
      const screenLine = (l: ChartChannel["lines"][number]): { x: number; y: number }[] => {
        const pts: { x: number; y: number }[] = [];
        for (const q of projectLine(l, d.candles)) {
          const x = barX(q.x, (i) => ts.logicalToCoordinate(i as Logical)), y = series.priceToCoordinate(q.v);
          if (x != null && y != null) pts.push({ x, y });
        }
        return pts;
      };
      if (fill) {
        for (const ch of d.channels ?? []) {
          for (const l of ch.lines) {
            const pts = screenLine(l);
            if (pts.length < 2) continue;
            const st = lineStyle(ch, l);
            ctx.save();
            ctx.beginPath();
            ctx.rect(0, 0, W, mediaSize.height);                          // never paint outside the pane
            ctx.clip();
            ctx.lineWidth = st.width;
            ctx.lineJoin = "round";
            ctx.strokeStyle = rgba(st.rgb, st.alpha);
            ctx.setLineDash(st.dash);
            ctx.beginPath();
            pts.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y)));
            ctx.stroke();
            ctx.restore();
          }
        }
      }
      if (fill) {                                           // v5.25.8 fair value gaps (faint boxes) and broken swings: behind everything else
        for (const m of d.fvgs ?? []) {
          const yT = series.priceToCoordinate(m.top), yB = series.priceToCoordinate(m.bottom);
          if (yT == null || yB == null || yB < 0 || yT > mediaSize.height) continue;
          const x0 = Math.max(0, Math.min(W, barPos(ictX(m.startTs, d.candles)) ?? 0));
          const col = ictColour(m.tf);
          ctx.save();
          ctx.fillStyle = rgba(col, m.selected ? 0.13 : 0.07);
          ctx.fillRect(x0, yT, W - x0, Math.max(1, yB - yT));
          ctx.lineWidth = 1;
          ctx.strokeStyle = rgba(col, m.selected ? 0.6 : 0.35);
          ctx.strokeRect(x0 + 0.5, yT + 0.5, W - x0 - 1, Math.max(1, yB - yT - 1));
          ctx.restore();
        }
        for (const m of d.bos ?? []) {
          const y = series.priceToCoordinate(m.level);
          if (!bosVisible(m, d.candles) || y == null || y < -2 || y > mediaSize.height + 2) continue;
          const x0 = barPos(ictX(m.swingTs, d.candles)), x1 = barPos(ictX(m.breakTs, d.candles));
          if (x0 == null || x1 == null) continue;
          ctx.save();
          ctx.lineWidth = m.selected ? 1.5 : 1;
          ctx.strokeStyle = rgba(ictColour(m.tf), m.selected ? 0.9 : 0.6);
          ctx.beginPath();
          ctx.setLineDash(m.choch ? [5, 3] : []);                       // CHoCH dashed, BOS solid
          ctx.moveTo(Math.max(0, x0), y + 0.5);
          ctx.lineTo(Math.min(W, x1), y + 0.5);
          ctx.stroke();
          ctx.restore();
        }
      }
      if (fill) {                                           // resting liquidity: faint dotted slate from the swing to the right edge (behind everything)
        for (const m of d.pools ?? []) {
          const y = series.priceToCoordinate(m.level);
          if (y == null || y < -2 || y > mediaSize.height + 2) continue;
          const x0 = barPos(poolX0(m, d.candles));
          ctx.save();
          ctx.lineWidth = 1;
          ctx.strokeStyle = rgba(POOL_RGB, m.selected ? 0.55 : 0.35);
          ctx.setLineDash([1.5, 4]);
          ctx.beginPath();
          ctx.moveTo(Math.max(0, Math.min(W, x0 ?? 0)), y + 0.5);
          ctx.lineTo(W, y + 0.5);
          ctx.stroke();
          ctx.restore();
        }
      }
      if (fill) {                                           // swept levels: dashed violet from the swing that made the pool to the right edge
        for (const m of d.sweeps ?? []) {
          const y = series.priceToCoordinate(m.level);
          if (y == null || y < -2 || y > mediaSize.height + 2) continue;
          const x0 = barPos(levelX0(m, d.candles));
          ctx.save();
          ctx.lineWidth = m.selected ? 1.5 : 1;
          ctx.strokeStyle = rgba(SWEEP_RGB, m.selected ? 0.75 : 0.5);
          ctx.setLineDash([6, 4]);
          ctx.beginPath();
          ctx.moveTo(Math.max(0, Math.min(W, x0 ?? 0)), y + 0.5);
          ctx.lineTo(W, y + 0.5);
          ctx.stroke();
          ctx.restore();
        }
      }
      for (const z of d.zones) {
        const yTop = series.priceToCoordinate(z.top);
        const yBot = series.priceToCoordinate(z.bottom);
        if (yTop == null || yBot == null) continue;
        const y0 = Math.min(yTop, yBot);
        const h = Math.max(2, Math.abs(yBot - yTop));
        if (y0 > mediaSize.height || y0 + h < 0) {              // off-screen: edge indicator (ink layer) instead
          if (!fill) edge.push({ z, up: y0 + h < 0 });
          continue;
        }
        const x0 = Math.max(0, Math.min(W, xOf(z.touch_ts?.[0] ?? z.first_touch_ts)));
        const kind = zoneKind(z);
        const c = zoneColor(z, d.price);
        const flipped = kind === "SBR" || kind === "RBS";
        if (fill) {
          ctx.fillStyle = rgba(c, flipped ? 0.08 : 0.12);
          ctx.fillRect(x0, y0, W - x0, h);
          continue;
        }
        ctx.save();
        ctx.lineWidth = 1;
        ctx.strokeStyle = rgba(c, 0.8);
        if (flipped) ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.moveTo(x0, y0 + 0.5);
        ctx.lineTo(W, y0 + 0.5);
        ctx.moveTo(x0, y0 + h - 0.5);
        ctx.lineTo(W, y0 + h - 0.5);
        ctx.moveTo(x0 + 0.5, y0);
        ctx.lineTo(x0 + 0.5, y0 + h);
        ctx.stroke();
        ctx.restore();
        // label: range + touch count, inside the band at its left end
        const tag = zoneLabel(z);
        ctx.font = FONT;
        const tw = ctx.measureText(tag).width + 10;
        const r = put(tw, [h >= 18 ? y0 + 2 : y0 - 17, y0 + h + 2, y0 - 17], xsFrom(Math.max(x0 + 6, 6), tw));
        if (r) {
          placed.push(r);
          ctx.fillStyle = "rgba(14,17,24,0.85)";
          ctx.fillRect(r.x, r.y, r.w, r.h);
          ctx.strokeStyle = rgba(c, 0.9);
          ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
          ctx.fillStyle = rgba(c, 1);
          ctx.textBaseline = "middle";
          ctx.fillText(tag, r.x + 5, r.y + 8);
        }
      }
      if (fill) return;
      // edge indicators: the next zone is never lost off-screen: arrow + range + timeframe + distance at the edge
      const slot = { up: 0, down: 0 };
      for (const { z, up } of edge) {
        const px = d.price ?? z.mid;
        // `up` = the band sits entirely above the visible area (its bottom edge is above y=0), so the zone is
        // ABOVE the view: top edge, up arrow, "$X above". (This was fully inverted: arrow, word, distance
        // and edge all pointed the wrong way, e.g. a $50-above resistance read "↓ … $0 below" at the bottom.)
        const dist = up ? Math.max(0, z.bottom - px) : Math.max(0, px - z.top);
        const tag = `${up ? "↑" : "↓"} ${fmtPrice(z.bottom)}–${fmtPrice(z.top)} · ${TF_LABEL[z.tf] ?? z.tf} · $${dist.toFixed(0)} ${up ? "above" : "below"}`;
        const c = zoneColor(z, d.price);
        ctx.font = FONT;
        const w = ctx.measureText(tag).width + 12;
        const n = up ? slot.up++ : slot.down++;
        const y = up ? 4 + n * 19 : mediaSize.height - 20 - n * 19;       // zone above the view: top edge
        const x = W - w - 62;
        ctx.fillStyle = "rgba(14,17,24,0.92)";
        ctx.fillRect(x, y, w, 16);
        ctx.strokeStyle = rgba(c, 0.95);
        ctx.strokeRect(x + 0.5, y + 0.5, w - 1, 15);
        ctx.fillStyle = rgba(c, 1);
        ctx.textBaseline = "middle";
        ctx.fillText(tag, x + 6, y + 8.5);
      }
      // SR fallback: thin dotted line + "SR" label (display only; a swing high/low, not a 3-touch zone)
      for (const l of d.sr ?? []) {
        const y = series.priceToCoordinate(l.price);
        if (y == null || y < 0 || y > mediaSize.height) continue;
        const c = l.kind === "RESISTANCE" ? ZONE_COL.RESISTANCE : ZONE_COL.SUPPORT;
        ctx.save();
        ctx.lineWidth = 1;
        ctx.strokeStyle = rgba(c, 0.7);
        ctx.setLineDash([2, 4]);
        ctx.beginPath();
        ctx.moveTo(0, y + 0.5);
        ctx.lineTo(W, y + 0.5);
        ctx.stroke();
        ctx.restore();
        const tag = `${fmtPrice(l.price)} · ${TF_LABEL[l.tf] ?? l.tf} · SR`;
        ctx.font = FONT;
        const w = ctx.measureText(tag).width + 10;
        const r = put(w, [y - 16, y + 2], xsFrom(6, w));
        if (!r) continue;
        placed.push(r);
        ctx.fillStyle = "rgba(14,17,24,0.85)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.fillStyle = rgba(c, 1);
        ctx.textBaseline = "middle";
        ctx.fillText(tag, r.x + 5, r.y + 8);
      }
      // v5.25.8 FVG / BOS tags ("30m FVG ↑", "1h BOS ↓"): after the zone labels, skipped when there is no room
      const ictTag = (text: string, col: readonly [number, number, number], y: number, xEnd: number) => {
        if (y < 10 || y > mediaSize.height - 10) return;
        ctx.font = FONT;
        const tw = ctx.measureText(text).width + 10;
        const xs: number[] = [];
        for (let x = Math.min(xEnd, W - 2) - tw - 4; x >= 6; x -= 36) xs.push(x);
        const r = put(tw, [y - 8, y - 17, y + 3], xs);
        if (!r) return;
        placed.push(r);
        ctx.fillStyle = "rgba(14,17,24,0.85)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.fillStyle = rgba(col, 1);
        ctx.textBaseline = "middle";
        ctx.fillText(text, r.x + 5, r.y + 8);
      };
      for (const m of d.bos ?? []) {
        const y = series.priceToCoordinate(m.level);
        const x1 = bosVisible(m, d.candles) ? barPos(ictX(m.breakTs, d.candles)) : null;
        if (y != null && x1 != null) ictTag(m.label, ictColour(m.tf), y, x1);
      }
      for (const m of d.fvgs ?? []) {
        const y = series.priceToCoordinate((m.top + m.bottom) / 2);
        if (y != null) ictTag(m.label, ictColour(m.tf), y, W - 70);
      }
      // v5.25.7 resting-liquidity tags ("30m LIQ ↑"): a small outlined tag at the right end of the pool line, placed after the zone labels and
      // before the sweep markers, never over a candle, a label or the pop-up (skipped when there is no room). No marker on the candles.
      for (const m of d.pools ?? []) {
        const y = series.priceToCoordinate(m.level);
        if (y == null || y < 10 || y > mediaSize.height - 10) continue;
        ctx.font = FONT;
        const tw = ctx.measureText(m.label).width + 10;
        const xs: number[] = [];
        for (let x = W - tw - 70; x >= 6; x -= 36) xs.push(x);
        const r = put(tw, m.type === "high" ? [y - 17, y + 3] : [y + 3, y - 17], xs);
        if (!r) continue;
        placed.push(r);
        ctx.fillStyle = "rgba(14,17,24,0.8)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.strokeStyle = rgba(POOL_RGB, m.selected ? 0.8 : 0.55);
        ctx.setLineDash([1.5, 2.5]);
        ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
        ctx.setLineDash([]);
        ctx.fillStyle = rgba(POOL_RGB, 1);
        ctx.textBaseline = "middle";
        ctx.fillText(m.label, r.x + 5, r.y + 8);
      }
      // v5.25.7 sweep markers: a small violet triangle just outside the wick that took the liquidity (never over the candle body) and a
      // "5m SWP ↑" tag, placed after the zone labels so a zone label always keeps its place; skipped when there is no room
      for (const m of d.sweeps ?? []) {
        const xi = markX(m, d.candles, d.chartTf ?? "");
        const x = xi == null ? null : barPos(xi);
        const y = series.priceToCoordinate(m.extreme);
        if (x == null || y == null || x < 0 || x > W || y < 8 || y > mediaSize.height - 8) continue;
        ctx.save();
        ctx.fillStyle = rgba(SWEEP_RGB, m.selected ? 0.95 : 0.7);
        ctx.beginPath();
        markerTriangle(m, x, y).forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py)));
        ctx.closePath();
        ctx.fill();
        ctx.restore();
        ctx.font = FONT;
        const tw = ctx.measureText(m.label).width + 10;
        const below = m.type === "bullish";
        const near = [Math.round(x - tw / 2), Math.round(x + 8), Math.round(x - tw - 8)];
        const r = put(tw, below ? [y + 17, y + 33] : [y - 33, y - 17], [...near, ...xsFrom(6, tw)]);
        if (!r) continue;
        placed.push(r);
        ctx.fillStyle = "rgba(14,17,24,0.85)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.strokeStyle = rgba(SWEEP_RGB, 0.8);
        ctx.setLineDash([3, 2]);
        ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
        ctx.setLineDash([]);
        ctx.fillStyle = rgba(SWEEP_RGB, 1);
        ctx.textBaseline = "middle";
        ctx.fillText(m.label, r.x + 5, r.y + 8);
      }
      // v5.25.7 channel tags ("1h CH", "4h CH BREAKOUT ↑"): at the right end of the broken line (INSIDE: the upper line), after the zone
      // labels so a zone label always keeps its place; never over a candle, a label or the pop-up (skipped when there is no room)
      for (const ch of d.channels ?? []) {
        const l = ch.lines.find((x) => x.broken) ?? ch.lines.find((x) => x.kind === "upper");
        if (!l) continue;
        const pts = screenLine(l);
        const end = pts[pts.length - 1];
        if (!end || end.y < 0 || end.y > mediaSize.height) continue;
        const st = lineStyle(ch, l);
        ctx.font = FONT;
        const above = l.kind === "upper";
        const place = (text: string) => {
          const tw = ctx.measureText(text).width + 10;
          const xs: number[] = [];
          for (let x = Math.min(end.x, W - 2) - tw - 8; x >= 6; x -= 36) xs.push(x);
          const rect = put(tw, above ? [end.y - 17, end.y + 3] : [end.y + 3, end.y - 17], xs);
          return rect ? { rect, text } : null;
        };
        const tag = place(ch.label) ?? place(ch.short);   // v5.25.8: with 7 timeframes, keep at least the origin TF on a crowded chart
        if (!tag) continue;
        const r = tag.rect;
        placed.push(r);
        ctx.fillStyle = "rgba(14,17,24,0.85)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.strokeStyle = rgba(st.rgb, Math.max(0.6, st.alpha));
        ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
        ctx.fillStyle = rgba(st.rgb, 1);
        ctx.textBaseline = "middle";
        ctx.fillText(tag.text, r.x + 5, r.y + 8);
      }
      // confirming candles: a ring around the exact candle that confirmed (like the circles on a TradingView chart)
      for (const r of d.rings ?? []) {
        const i = barIndexAt(d.candles, r.ts);
        if (i < 0 || d.candles[i]!.t !== r.ts) continue;
        const x = ts.logicalToCoordinate(i as Logical);
        const yH = series.priceToCoordinate(r.h), yL = series.priceToCoordinate(r.l);
        if (x == null || yH == null || yL == null) continue;
        const cy = (yH + yL) / 2, rad = Math.max(12, Math.abs(yL - yH) / 2 + 9);
        const st = ringStyle(r);
        const c: readonly [number, number, number] = st.neutral ? [139, 147, 167] : r.side === "BUY" ? ZONE_COL.SUPPORT : ZONE_COL.RESISTANCE;
        ctx.save();
        if (r.counts && !st.neutral) {                    // the counting trade: gold halo under the side-coloured ring
          ctx.lineWidth = st.width + 3;
          ctx.strokeStyle = rgba(ZONE_COL.MARKED, 0.9);
          ctx.beginPath();
          ctx.ellipse(x, cy, Math.max(12, rad * 0.55), rad, 0, 0, Math.PI * 2);
          ctx.stroke();
        }
        ctx.lineWidth = st.width;
        ctx.strokeStyle = rgba(c, 1);
        ctx.setLineDash(st.dash);
        ctx.beginPath();
        ctx.ellipse(x, cy, Math.max(12, rad * 0.55), rad, 0, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }
      // v5.25.8 ring tags: just the origin timeframe, below the ring (above when there is no room); skipped rather than overlapping a label
      for (const tag of ringTags(d.rings ?? [])) {
        const i = barIndexAt(d.candles, tag.ts);
        if (i < 0 || d.candles[i]!.t !== tag.ts) continue;
        const x = ts.logicalToCoordinate(i as Logical);
        const yH = series.priceToCoordinate(tag.h), yL = series.priceToCoordinate(tag.l);
        if (x == null || yH == null || yL == null) continue;
        const cy = (yH + yL) / 2, rad = Math.max(12, Math.abs(yL - yH) / 2 + 9);
        ctx.font = FONT;
        const tw = ctx.measureText(tag.text).width + 8;
        const r = put(tw, [cy + rad + 2, cy - rad - 17], [x - tw / 2]);
        if (!r) continue;
        placed.push(r);
        ctx.fillStyle = "rgba(14,17,24,0.85)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.fillStyle = "rgba(209,212,220,1)";
        ctx.textBaseline = "middle";
        ctx.fillText(tag.text, r.x + 4, r.y + 8);
      }
      // your marked levels: gold, drawn as levels (not zones)
      for (const m of d.marked) {
        const yT = series.priceToCoordinate(m.top);
        const yB = series.priceToCoordinate(m.bottom);
        if (yT == null || yB == null) continue;
        const y0 = Math.min(yT, yB);
        const h = Math.abs(yB - yT);
        if (y0 > mediaSize.height + 20 || y0 + h < -20) continue;
        ctx.save();
        ctx.strokeStyle = rgba(ZONE_COL.MARKED, 1);
        ctx.fillStyle = rgba(ZONE_COL.MARKED, 0.12);
        ctx.lineWidth = 2;
        if (h >= 2) ctx.fillRect(0, y0, W, h);
        ctx.beginPath();
        ctx.moveTo(0, y0);
        ctx.lineTo(W, y0);
        if (h >= 2) {
          ctx.moveTo(0, y0 + h);
          ctx.lineTo(W, y0 + h);
        }
        ctx.stroke();
        const tag = h >= 2 ? `${fmtPrice(m.bottom)}–${fmtPrice(m.top)} · marked` : `${fmtPrice(m.top)} · marked`;
        ctx.font = FONT;
        const tw = ctx.measureText(tag).width + 10;
        // right end first (clear of the newest candles), stepping left; never under the pop-up, a candle or a label
        const xs: number[] = [];
        for (let x = W - tw - 12; x >= 6; x -= 36) xs.push(x);
        const r = put(tw, [y0 - 16, y0 + h + 2], xs);
        if (r) {
          placed.push(r);
          ctx.fillStyle = "rgba(14,17,24,0.9)";
          ctx.fillRect(r.x, r.y, r.w, r.h);
          ctx.fillStyle = rgba(ZONE_COL.MARKED, 1);
          ctx.textBaseline = "middle";
          ctx.fillText(tag, r.x + 5, r.y + 8);
        }
        ctx.restore();
      }
    });
  }
}

class View implements IPrimitivePaneView {
  constructor(private r: Renderer, private z: PrimitivePaneViewZOrder) {}
  zOrder(): PrimitivePaneViewZOrder {
    return this.z;
  }
  renderer(): IPrimitivePaneRenderer {
    return this.r;
  }
}

export class ZonesPrimitive implements ISeriesPrimitive<Time> {
  chart: IChartApi | null = null;
  series: ISeriesApi<SeriesType> | null = null;
  data: ZoneOverlayData = { zones: [], candles: [], marked: [] };
  private requestUpdate: (() => void) | null = null;
  private views: IPrimitivePaneView[] = [
    new View(new Renderer(this, "fill"), "bottom"),
    new View(new Renderer(this, "ink"), "top"),
  ];

  attached(p: SeriesAttachedParameter<Time>): void {
    this.chart = p.chart as IChartApi;
    this.series = p.series;
    this.requestUpdate = p.requestUpdate;
  }

  detached(): void {
    this.chart = null;
    this.series = null;
    this.requestUpdate = null;
  }

  setData(d: ZoneOverlayData): void {
    this.data = d;
    this.requestUpdate?.();
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return this.views;
  }
}
