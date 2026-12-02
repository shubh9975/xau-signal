import { useCallback, useEffect, useState } from "react";
import { PriceChart } from "./chart/PriceChart";
import { TradingViewChart } from "./chart/TradingViewChart";
import type { MarkedLevel } from "./chart/ZonesPrimitive";
import { fetchLevels } from "./lib/api";
import { AlertsPanel, AlertToasts } from "./components/Alerts";
import { PatternPopup } from "./components/PatternPopup";
import { ZoneLadder } from "./components/ZoneLadder";
import { ConfigError } from "./components/ConfigError";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Header } from "./components/Header";
import { PerformanceCard } from "./components/Performance";
import { StructureCard } from "./components/Structure";
import { Banners, CandleReadCard, Footer, NewsCard, Toolbar, ZoneList } from "./components/Panels";
import { SignalCard } from "./components/SignalCard";
import { boot, setMode, setTf, shutdown, useStore } from "./lib/store";
import type { ChartTF, ModeName } from "./lib/types";
import { ALL_TFS, toggleSel } from "./lib/zoneFilter";
import { NextZoneCard } from "./components/NextZone";
import { Collapsible } from "./components/Collapsible";
import { SweepsCard } from "./components/Sweeps";
import { LiquidityCard, liquidityBadge } from "./components/Liquidity";
import { PatternsByTfCard } from "./components/PatternsByTf";
import { patternBadge } from "./lib/tfPatterns";
import { ZoneSignalsCard } from "./components/ZoneSignals";
import { ChannelsCard } from "./components/Channels";
import { EarlyRadarCard } from "./components/EarlyRadar";
import { earlyRadarBadge } from "./lib/earlyRadar";
import { StatusStrip, TfRadarCard } from "./components/TfRadar";
import { radarBadge } from "./lib/radar";
import { SignalSummaryCard } from "./components/SignalSummary";
import { channelBadge, channelShadowSignals, hasActiveChannel } from "./lib/channels";
import { panelOpen } from "./lib/panelDefaults";
import { readShowChannels, readShowIct, readShowSweeps, readShowUnconfirmed, writeShowChannels, writeShowIct, writeShowSweeps, writeShowUnconfirmed } from "./lib/channelToggle";

export default function App() {
  useEffect(() => {
    boot();
    return shutdown;
  }, []);

  const mode = useStore((s) => s.mode);
  const tf = useStore((s) => s.tf);
  const snap = useStore((s) => s.snapshots[s.mode]);
  const candles = useStore((s) => s.candles[s.tf]);
  const day = useStore((s) => s.candles.D1);
  const loadState = useStore((s) => s.candleLoad);
  const tick = useStore((s) => s.tick);
  const prevMid = useStore((s) => s.prevMid);
  const feed = useStore((s) => s.feed);
  const conn = useStore((s) => s.conn);
  const nextRetryMs = useStore((s) => s.nextRetryMs);
  const bootError = useStore((s) => s.bootError);
  const replay = useStore((s) => s.replay);
  const alerts = useStore((s) => s.alerts);
  const toasts = useStore((s) => s.toasts);
  const alertPrefs = useStore((s) => s.alertPrefs);
  const [marked, setMarked] = useState<MarkedLevel[]>([]);
  const [markedError, setMarkedError] = useState<string | null>(null);
  const [showChannels, setShowChannels] = useState(readShowChannels);   // v5.25.7 "Show on chart" (default on)
  const onShowChannels = useCallback((on: boolean) => { setShowChannels(on); writeShowChannels(on); }, []);
  const [showUnconfirmed, setShowUnconfirmed] = useState(readShowUnconfirmed);   // preview, default off
  const onShowUnconfirmed = useCallback((on: boolean) => { setShowUnconfirmed(on); writeShowUnconfirmed(on); }, []);
  const [showSweeps, setShowSweeps] = useState(readShowSweeps);          // v5.25.7 sweep levels + markers on the chart (default on)
  const onShowSweeps = useCallback((on: boolean) => { setShowSweeps(on); writeShowSweeps(on); }, []);
  const [showIct, setShowIct] = useState(readShowIct);                  // v5.25.8 FVG boxes + BOS tags on the chart
  const onShowIct = useCallback((on: boolean) => { setShowIct(on); writeShowIct(on); }, []);
  const [showHistory, setShowHistory] = useState(false);          // v5.22: past signals only on request (testing)
  useEffect(() => {
    fetchLevels().then((r) => { setMarked(r.levels); setMarkedError(r.error ?? null); })
      .catch(() => { setMarked([]); setMarkedError("could not load marked levels"); });
  }, []);

  const [view, setView] = useState<"engine" | "tv">(() => {
    try {
      return localStorage.getItem("xau.chartView") === "tv" ? "tv" : "engine";
    } catch {
      return "engine";
    }
  });
  const onView = useCallback((v: "engine" | "tv") => {
    setView(v);
    try {
      localStorage.setItem("xau.chartView", v);
    } catch { /* ignore */ }
  }, []);
  const onMode = useCallback((m: ModeName) => setMode(m), []);
  const [sel, setSel] = useState<ChartTF[]>(ALL_TFS);          // multi-select timeframe filter: All on load (not persisted)
  const onTf = useCallback((t: ChartTF) => {
    setSel((cur) => {
      const next = toggleSel(cur, t);
      if (next.includes(t)) setTf(t);                          // a newly selected timeframe also becomes the candle timeframe
      return next;
    });
  }, []);
  const onAll = useCallback(() => setSel(ALL_TFS), []);

  const status = feed?.status ?? snap?.data_status;
  const ctx = snap?.context;
  const price = tick?.mid ?? candles?.[candles.length - 1]?.c;
  const chActive = hasActiveChannel(snap?.channels) || channelShadowSignals(snap?.channel_signals).length > 0;

  if (feed?.status === "NOT_CONFIGURED") return <ConfigError message={feed.message} />;

  return (
    <div className="flex min-h-full flex-col bg-ink-950 text-txt lg:h-dvh lg:overflow-hidden">
      <ErrorBoundary name="Header">
        <Header tick={tick} prevMid={prevMid} dayCandle={day?.[day.length - 1]} serverPrice={snap?.price} feed={feed} conn={conn} ctx={ctx} replay={replay} />
      </ErrorBoundary>
      <Banners feed={feed} conn={conn} nextRetryMs={nextRetryMs} ctx={ctx} bootError={bootError} />
      <Toolbar mode={mode} tf={tf} onMode={onMode} onTf={onTf} sel={sel} onAll={onAll} view={view} onView={onView} loading={loadState} />

      <ZoneLadder zones={snap?.tf_zones?.length ? snap.tf_zones : snap?.zones} marked={marked} price={price} sel={sel} sr={snap?.tf_sr} live={snap?.live_signals} />

      <main className="grid flex-1 grid-cols-1 lg:min-h-0 lg:grid-cols-[minmax(0,1fr)_380px] lg:grid-rows-[minmax(0,1fr)]">
        {/* phones: "contents" lets card (1) → chart (2) → panels (3) interleave; desktop: one scrolling column */}
        <div className="contents lg:col-start-2 lg:row-start-1 lg:flex lg:min-h-0 lg:flex-col lg:overflow-y-auto lg:border-l lg:border-line scroll-thin">
          <div className="order-1 p-3 pb-0 lg:pb-3">
            <ErrorBoundary name="Live status">
              <div className="mb-3 empty:hidden"><StatusStrip radar={snap?.tf_radar} blocked={feed?.signals_blocked} /></div>
            </ErrorBoundary>
            <ErrorBoundary name="Signal card">
              <SignalCard snap={snap} status={status} />
            </ErrorBoundary>
          </div>
          <aside className="order-3 flex flex-col gap-3 p-3 lg:pt-0">
            <ErrorBoundary name="Live signal">
              <ZoneSignalsCard live={snap?.live_signals} signals={snap?.level_signals} sweeps={snap?.sweeps} patterns={snap?.patterns_by_tf}
                price={price} zones={snap?.tf_zones?.length ? snap.tf_zones : snap?.zones} marked={marked}
                showHistory={showHistory} onHistory={setShowHistory} />
            </ErrorBoundary>
            <ErrorBoundary name="Early radar">
              <Collapsible panel defaultOpen={panelOpen("earlyradar")} title="Early radar" storageKey="earlyradar" hint={earlyRadarBadge(snap?.channels, snap?.patterns_by_tf, price, snap?.potential_patterns, snap?.radar_patterns)}>
                <EarlyRadarCard channels={snap?.channels} patterns={snap?.patterns_by_tf} price={price} potential={snap?.potential_patterns} radar={snap?.radar_patterns} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="By timeframe">
              <Collapsible panel defaultOpen={panelOpen("tfoverview")} title="By timeframe" storageKey="tfoverview" hint={radarBadge(snap?.tf_radar)}>
                <TfRadarCard radar={snap?.tf_radar} chartTf={tf} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Patterns by timeframe">
              <Collapsible panel defaultOpen={panelOpen("tfpatterns")} title="Patterns by timeframe" storageKey="tfpatterns" hint={patternBadge(snap?.patterns_by_tf) || "none"}>
                <PatternsByTfCard patterns={snap?.patterns_by_tf} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Channels">
              {/* open by default while a channel is in BREAKOUT / PULLBACK_ENTRY (remounted so a saved "closed" choice can't hide it) */}
              <Collapsible key={chActive ? "ch-active" : "ch-idle"} panel defaultOpen={chActive} title="Channels"
                storageKey={chActive ? undefined : "channels"} hint={channelBadge(snap?.channels, price, snap?.channel_signals)}>
                <ChannelsCard channels={snap?.channels} signals={snap?.channel_signals} price={price} showOnChart={showChannels} onShowOnChart={onShowChannels} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Liquidity">
              <Collapsible panel defaultOpen={panelOpen("liquidity")} title="Liquidity" storageKey="liquidity" hint={liquidityBadge(snap?.liquidity_pools, snap?.fvgs)}>
                <LiquidityCard pools={snap?.liquidity_pools} fvgs={snap?.fvgs} bos={snap?.bos} chartTf={tf} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Liquidity sweeps">
              <Collapsible panel defaultOpen={panelOpen("sweeps")} title="Liquidity sweeps" storageKey="sweeps">
                <SweepsCard sweeps={snap?.sweeps} tf={tf} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Next zone">
              <Collapsible panel defaultOpen={panelOpen("nextzone")} title="Next zone" storageKey="nextzone">
                <NextZoneCard zones={snap?.tf_zones?.length ? snap.tf_zones : snap?.zones} price={price} marked={marked} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Alerts">
              <Collapsible panel defaultOpen={panelOpen("alerts")} title="Signal alerts" storageKey="alerts">
                <AlertsPanel alerts={alerts} prefs={alertPrefs} patterns={snap?.patterns} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Structure">
              <Collapsible panel defaultOpen={panelOpen("structure")} title="Structure & patterns" storageKey="structure">
                <StructureCard snap={snap} price={price} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Signals and health">
              <Collapsible panel defaultOpen={panelOpen("signalsummary")} title="Signals & health" storageKey="signalsummary" hint="live vs shadow">
                <SignalSummaryCard snap={snap} feed={feed} conn={conn} markedError={markedError} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Performance">
              <Collapsible panel defaultOpen={panelOpen("perf")} title="Performance" storageKey="perf">
                <PerformanceCard />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Candle read">
              <Collapsible panel defaultOpen={panelOpen("candle")} title="Candle read" storageKey="candle">
                <CandleReadCard read={snap?.candle_read} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="Zones">
              <Collapsible panel defaultOpen={panelOpen("zones")} title="Zones" storageKey="zones">
                <ZoneList snap={snap} price={price} />
              </Collapsible>
            </ErrorBoundary>
            <ErrorBoundary name="News">
              <Collapsible panel defaultOpen={panelOpen("news")} title="News" storageKey="news">
                <NewsCard ctx={ctx} />
              </Collapsible>
            </ErrorBoundary>
          </aside>
        </div>
        <section className="relative order-2 flex h-[62vh] min-h-[380px] flex-col lg:col-start-1 lg:row-start-1 lg:h-auto lg:min-h-0" aria-label="Price chart">
          {view !== "tv" && <PatternPopup patterns={snap?.patterns} live={snap?.live_signals} />}
          <div className="relative min-h-0 flex-1">
            <ErrorBoundary name="Chart" className="m-3">
              {view === "tv" ? <TradingViewChart tf={tf} /> : (
                <PriceChart showUnconfirmed={showUnconfirmed} onShowUnconfirmed={onShowUnconfirmed} tf={tf} zoneSel={sel} candles={candles} snapshot={snap} marked={marked} showHistory={showHistory} showChannels={showChannels} showSweeps={showSweeps} onShowChannels={onShowChannels} onShowSweeps={onShowSweeps} showIct={showIct} onShowIct={onShowIct}
                  dimmed={status === "STALE"} replayTf={replay ? "H1" : null} />
              )}
            </ErrorBoundary>
          </div>
        </section>
      </main>
      <Footer text={snap?.disclaimer} />
      <AlertToasts toasts={toasts} />
    </div>
  );
}
