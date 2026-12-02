import { liveEmptyReason, type Band } from "../lib/liveEmpty";
import { allSignals, AT_ZONE_DEF, candleTime, historyDetail, liveSignal, statusShort, TF_NAME, zoneText } from "../lib/levelSignals";
import type { LevelSignal, LiveSignal, TfPatterns, Zone } from "../lib/types";
import { LiveSignalView } from "./LiveSignal";
import { ShadowAudit } from "./ShadowAudit";
import { SweepTag } from "./Sweeps";
import { sweepConfirmedText } from "../lib/sweeps";
import type { Sweep } from "../lib/types";

/** v5.22 Live signal card: ONE signal, at the area the market is visiting, read on 5m -> 15m -> 30m -> 1h closes.
 *  Past pins are kept only behind the closed "History (testing)" toggle. Paper trading: nothing places an order. */
export function ZoneSignalsCard({ live, signals, sweeps, patterns, showHistory, onHistory, price, zones, marked, nowS }: {
  live: LiveSignal[] | undefined; signals: LevelSignal[] | undefined; sweeps?: Sweep[]; patterns?: TfPatterns; showHistory: boolean; onHistory: (v: boolean) => void;
  price?: number | null; zones?: Zone[]; marked?: Band[]; nowS?: number;   // v5.25.7: lets the empty card say WHY (display only)
}) {
  const s = liveSignal(live);
  const hist = allSignals(signals);
  return (
    <section className="rounded-xl border border-line bg-ink-900 p-3 text-[11px]" aria-label="Live signal">
      <h2 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-sub">
        Live signal <span className="font-normal normal-case text-dim">(5m → 15m → 30m → 1h closes at the zone · paper)</span>
      </h2>
      {s ? <LiveSignalView s={s} patterns={patterns} /> : <EmptyLive why={liveEmptyReason(price, zones, marked, signals, nowS ?? Math.floor(Date.now() / 1000))} />}
      <div className="mt-1.5"><SweepTag sweeps={sweeps} live={live} /></div>
      <button type="button" onClick={() => onHistory(!showHistory)} className="mt-2 text-dim underline decoration-dotted">
        {showHistory ? "▾" : "▸"} History (testing, {hist.length})
      </button>
      {showHistory && (
        <ul className="tnum mt-1 max-h-60 overflow-y-auto font-mono text-dim">
          {hist.map((h) => (
            <li key={h.id} className="break-words" title={historyDetail(h)}>
              {h.side} {TF_NAME[h.tf] ?? h.tf} {candleTime(h)} {zoneText(h)} · {statusShort(h)}
              <div className="pl-3 text-[10px]">{historyDetail(h)}</div>
              {h.sweep_context && <div data-sweep-badge className="pl-3 text-[10px]" style={{ color: "#a78bfa" }}>{sweepConfirmedText(h.sweep_context, h.tf)}</div>}
            </li>
          ))}
        </ul>
      )}
      {showHistory && <ShadowAudit />}
    </section>
  );
}

/** v5.25.7 three-state empty card: no area / waiting / resolved-stale. */
function EmptyLive({ why }: { why: ReturnType<typeof liveEmptyReason> }) {
  return (
    <div className="text-dim" title={AT_ZONE_DEF} data-live-empty={why.kind}>
      <span className="font-semibold text-sub">No live signal · {why.title}.</span> {why.detail}
    </div>
  );
}
