import {
  CandlestickSeries, ColorType, createChart, CrosshairMode, TickMarkType,
  type AutoscaleInfo, type IChartApi, type ISeriesApi, type Logical, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { fmtPrice } from "../lib/time";
import { liveVerdict } from "../lib/levelSignals";
import type { Candle, ChartTF, SignalSnapshot, Zone } from "../lib/types";
import { type MarkedLevel, ZonesPrimitive } from "./ZonesPrimitive";
import { ALL_TFS, chartZones, srFallback } from "../lib/zoneFilter";
import { chartChannels } from "../lib/channelLines";
import { chartSweepMarks } from "../lib/sweepMarks";
import { chartPoolMarks } from "../lib/poolMarks";
import { chartBosMarks, chartFvgMarks } from "../lib/ict";
import { OverlayToggles } from "../components/OverlayToggles";

/**
 * Chart canvas = candles + zone bands (30m/1h/4h/D/W) + your marked levels + the current price line. Nothing else:
 * no pattern names, boxes or cards, no necklines, signal markers (signal rings carry only a small timeframe tag), entry/SL/TP lines or overlays — nothing floats over
 * the canvas either. Confirmed patterns live in Signal Alerts, forming ones in Structure & Patterns. The OHLC
 * readout sits ABOVE the canvas.
 */

const UP = "#26a69a";
const DOWN = "#ef5350";

interface Props {
  tf: ChartTF;
  zoneSel?: ChartTF[];          // selected timeframes (multi-select); undefined = all. Marked levels are always drawn
  candles: Candle[] | undefined;
  snapshot: SignalSnapshot | undefined;
  marked: MarkedLevel[];
  dimmed: boolean; // STALE data: never let a frozen chart look live
  replayTf?: ChartTF | null;
  showHistory?: boolean;        // v5.22: ring past signals too (testing); default = the live signal only
  showChannels?: boolean;       // v5.25.7: draw the visible channels (BREAKOUT / PULLBACK_ENTRY / nearest INSIDE); default on
  showSweeps?: boolean;         // v5.25.7: draw liquidity sweep levels + markers (selected TF and higher); default on
  onShowChannels?: (on: boolean) => void;
  onShowSweeps?: (on: boolean) => void;
  showUnconfirmed?: boolean;    // opt-in preview of UNCONFIRMED channels (default off)
  onShowUnconfirmed?: (on: boolean) => void;
  showIct?: boolean;            // v5.25.8: FVG boxes + BOS tags (selected TF and higher); default on
  onShowIct?: (on: boolean) => void;
}

const TF_S: Record<string, number> = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
function barRange(t: number, tf: string): string {
  const f = (x: number) => new Date(x * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const d = TF_S[tf] ?? 0;
  return d >= 86400 ? new Date(t * 1000).toLocaleDateString([], { day: "2-digit", month: "short" }) : `${f(t)}–${f(t + d)}`;
}

const toBar = (c: Candle) => ({ time: c.t as UTCTimestamp, open: c.o, high: c.h, low: c.l, close: c.c });

function localTime(t: Time, withDate: boolean): string {
  const d = new Date((t as number) * 1000);
  return d.toLocaleString(undefined, withDate
    ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
    : { hour: "2-digit", minute: "2-digit" });
}

function tickLabel(t: Time, type: TickMarkType): string {
  const d = new Date((t as number) * 1000);
  if (type === TickMarkType.Year) return String(d.getFullYear());
  if (type === TickMarkType.Month) return d.toLocaleString(undefined, { month: "short" });
  if (type === TickMarkType.DayOfMonth) return d.toLocaleString(undefined, { day: "numeric", month: "short" });
  return d.toLocaleString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/** Nearest zone fully below and fully above the price (and the zone price is inside, if any). */
/** Chart zone filter: All (null) draws every timeframe; a timeframe draws only its own zones. Marked levels are never filtered. */
export const zoneVisible = (z: Zone, zoneTf?: ChartTF | null): boolean => !zoneTf || z.tf === zoneTf;

export function nearestZones(zones: Zone[], price: number): { below?: Zone; above?: Zone; inside?: Zone } {
  let below: Zone | undefined, above: Zone | undefined, inside: Zone | undefined;
  for (const z of zones) {
    if (z.top < price) { if (!below || z.top > below.top) below = z; }
    else if (z.bottom > price) { if (!above || z.bottom < above.bottom) above = z; }
    else inside = z;
  }
  return { below, above, inside };
}

export function PriceChart({ tf, zoneSel, candles, snapshot, marked, dimmed, replayTf, showHistory = false, showChannels = true, showSweeps = true, showUnconfirmed = false, onShowUnconfirmed, onShowChannels, onShowSweeps, showIct = true, onShowIct }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const zonesRef = useRef<ZonesPrimitive | null>(null);
  const keep = useRef<{ lo: number; hi: number } | null>(null);   // nearest zones that must stay in view
  const applied = useRef<{ tf: ChartTF | null; first: number; len: number }>({ tf: null, first: 0, len: 0 });
  const [hover, setHover] = useState<Candle | null>(null);

  // ---- create once
  useEffect(() => {
    const el = host.current!;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#0b0e14" },
        textColor: "#8b93a7",
        fontFamily: "ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif",
        fontSize: 11,
        attributionLogo: true, // required by the lightweight-charts licence
      },
      grid: { vertLines: { color: "rgba(42,48,62,0.35)" }, horzLines: { color: "rgba(42,48,62,0.35)" } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#1e2430", scaleMargins: { top: 0.06, bottom: 0.06 } },
      timeScale: { borderColor: "#1e2430", rightOffset: 8, barSpacing: 8, timeVisible: true, secondsVisible: false,
        tickMarkFormatter: (t: Time, type: TickMarkType) => tickLabel(t, type) },
      localization: { timeFormatter: (t: Time) => localTime(t, true), priceFormatter: (p: number) => fmtPrice(p) },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: UP, downColor: DOWN, borderUpColor: UP, borderDownColor: DOWN, wickUpColor: UP, wickDownColor: DOWN,
      priceLineVisible: true, priceLineColor: "#d1d4dc",          // the current price line (white, not a zone colour)
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
      // the nearest zone above AND below price always stay in view, however far price has run
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
        const r = original();
        const k = keep.current;
        if (!r || !r.priceRange || !k) return r;
        return { ...r, priceRange: { minValue: Math.min(r.priceRange.minValue, k.lo), maxValue: Math.max(r.priceRange.maxValue, k.hi) } };
      },
    });
    const zones = new ZonesPrimitive();
    series.attachPrimitive(zones);
    chart.subscribeCrosshairMove((p) => {
      const d = p.seriesData.get(series) as { open: number; high: number; low: number; close: number; time: Time } | undefined;
      setHover(d && "open" in d ? { t: d.time as number, o: d.open, h: d.high, l: d.low, c: d.close, closed: true } : null);
    });
    chartRef.current = chart;
    seriesRef.current = series;
    zonesRef.current = zones;
    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  // ---- candles: full reload on TF switch / history change, incremental update on ticks
  useEffect(() => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    if (!candles?.length) {
      series.setData([]);
      applied.current = { tf, first: 0, len: 0 };
      return;
    }
    const a = applied.current;
    const first = candles[0]!.t;
    const incremental = a.tf === tf && a.first === first && candles.length - a.len >= 0 && candles.length - a.len <= 1;
    if (incremental) {
      try {
        if (candles.length === a.len + 1 && candles.length >= 2) series.update(toBar(candles[candles.length - 2]!));
        series.update(toBar(candles[candles.length - 1]!));
      } catch {
        series.setData(candles.map(toBar)); // out-of-order safety net
      }
    } else {
      const tfChanged = a.tf !== tf;
      series.setData(candles.map(toBar));
      if (tfChanged) {
        const n = candles.length;
        chart.timeScale().setVisibleLogicalRange({ from: (n - 140) as Logical, to: (n + 8) as Logical });
      }
    }
    applied.current = { tf, first, len: candles.length };
  }, [candles, tf]);

  // ---- zone bands + marked levels. Only the SELECTED timeframes' zones, and per timeframe only the nearest one above
  // and below price (+ the one price is inside). Anything off-screen gets an edge indicator (see ZonesPrimitive).
  useEffect(() => {
    const price = candles?.[candles.length - 1]?.c;
    const pool = snapshot?.tf_zones?.length ? snapshot.tf_zones : (snapshot?.zones ?? []);
    const zones = chartZones(pool, zoneSel ?? ALL_TFS, price);
    const sr = srFallback(pool, snapshot?.tf_sr ?? [], zoneSel ?? ALL_TFS, price);
    if (price != null) {
      // keep a zone in view only when it is close; a far one gets its edge indicator instead of squashing the candles
      const near = zones.filter((z) => z.bottom - price < 60 && price - z.top < 60);
      const { below, above, inside } = nearestZones(near, price);
      const lo = Math.min(...[below?.bottom, inside?.bottom, price].filter((x): x is number => x != null));
      const hi = Math.max(...[above?.top, inside?.top, price].filter((x): x is number => x != null));
      keep.current = { lo, hi };
    } else {
      keep.current = null;
    }
    // v5.21: a pin on this timeframe OR a lower one rings the chart candle that contains it (a 5m pin -> its 1h candle)
    const sec = TF_S[tf] ?? 3600;
    const byT = new Map((candles ?? []).map((c) => [c.t, c]));
    // v5.22: by default ONLY the live signal is ringed; past ones only with "History (testing)" open
    // a disagreeing / no-trade live read gets a neutral ring (active: false), never a BUY/SELL coloured one
    const ringPool: { ts: number; tf: string; side: "BUY" | "SELL"; counts: boolean; tradeable?: boolean; active?: boolean }[] = [
      ...(snapshot?.live_signals ?? []).slice(0, 1).filter((s) => s.side && s.ts != null && s.tf)
        .map((s) => ({ ts: s.ts!, tf: s.tf!, side: s.side!, counts: !!s.counts, tradeable: s.tradeable,
                       active: liveVerdict(s) === "ACTIVE" })),
      ...(showHistory ? (snapshot?.level_signals ?? []) : []),
    ];
    const rings = ringPool.filter((s) => (TF_S[s.tf] ?? 0) <= sec).flatMap((s) => {
      const t = Math.floor(s.ts / sec) * sec, c = byT.get(t);
      if (!c) return [];
      return [{ ts: t, h: c.h, l: c.l, side: s.side, counts: s.counts, tradeable: s.tradeable, tf: s.tf, active: s.active }];
    });
    const channels = chartChannels(snapshot?.channels, price, showChannels, tf, showUnconfirmed);   // display only: never feeds autoscale / zones / rings
    const sweeps = chartSweepMarks(snapshot?.sweeps, tf, showSweeps);          // display only: context, never a trade / COUNTS slot
    const pools = chartPoolMarks(snapshot?.liquidity_pools, tf, showSweeps);     // resting liquidity follows the Sweeps toggle; display only
    const fvgs = chartFvgMarks(snapshot?.fvgs, tf, showIct), bos = chartBosMarks(snapshot?.bos, tf, showIct);   // context only; never autoscales
    zonesRef.current?.setData({ zones, candles: candles ?? [], marked, price, sr, rings, channels, sweeps, pools, fvgs, bos, chartTf: tf });
    seriesRef.current?.applyOptions({});                      // re-run autoscale with the new nearest zones
  }, [snapshot, candles, marked, zoneSel, tf, showHistory, showChannels, showSweeps, showIct, showUnconfirmed]);

  const last = candles?.[candles.length - 1];
  const show = hover ?? last;

  return (
    <div className="flex h-full w-full flex-col">
      {/* readout ABOVE the canvas (not drawn on it) */}
      <div className="flex h-6 shrink-0 items-center gap-x-3 overflow-hidden px-3 font-mono text-[11px] tabular-nums text-[#8b93a7]">
        {show && (
          <>
            <span className="text-[#d1d4dc]">XAUUSD · {tf}</span>
            <span title="Bar open–close in your local time">{barRange(show.t, tf)}{show === last && !show.closed ? " · forming" : ""}</span>
            <span>O {fmtPrice(show.o)}</span><span>H {fmtPrice(show.h)}</span><span>L {fmtPrice(show.l)}</span>
            <span className={show.c >= show.o ? "text-[#26a69a]" : "text-[#ef5350]"}>C {fmtPrice(show.c)}</span>
          </>
        )}
        <OverlayToggles unconfirmed={showUnconfirmed} onUnconfirmed={onShowUnconfirmed} channels={showChannels} sweeps={showSweeps} ict={showIct} onChannels={onShowChannels} onSweeps={onShowSweeps} onIct={onShowIct} />
      </div>
      <div className="relative min-h-0 flex-1">
        <div ref={host} className={`absolute inset-0 transition-[filter] ${dimmed ? "grayscale opacity-60" : ""}`} />
        {!candles?.length && (
          <div className="absolute inset-0 grid place-items-center text-sm text-[#5d6578]">
            {replayTf && replayTf !== tf ? `The reference replay is ${replayTf} only` : `Loading ${tf} candles…`}
          </div>
        )}
      </div>
    </div>
  );
}
