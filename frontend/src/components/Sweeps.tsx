import { liveSignal } from "../lib/levelSignals";
import { groupSweeps, sweepBehind, sweepConfirmedText, sweepWatch, sweepContext, sweepDetail, SWEEP_COLOUR, sweepTitle } from "../lib/sweeps";
import type { LiveSignal, Sweep } from "../lib/types";

function Row({ s, dim }: { s: Sweep; dim?: boolean }) {
  return (
    <li className={`rounded-md border border-dashed px-2.5 py-1.5 ${dim ? "border-line text-sub" : "text-txt"}`}
      style={dim ? undefined : { borderColor: SWEEP_COLOUR }} data-sweep={s.id}>
      <div className="flex items-center gap-2 font-medium">
        <span style={{ color: SWEEP_COLOUR }} aria-hidden>{s.type === "bearish" ? "▼" : "▲"}</span>
        <span>{sweepTitle(s)}</span>
        <span className="ml-auto rounded bg-ink-800 px-1.5 text-[10px] text-dim">{s.tf}</span>
      </div>
      <div className="tnum mt-0.5 text-[11px] text-sub">{sweepDetail(s)}</div>
      <div className="mt-0.5 text-[10px] text-dim">{sweepContext(s)}</div>
    </li>
  );
}

/** Liquidity sweeps on every timeframe: the selected timeframe first, then higher-TF context, then lower TFs.
 *  Context only: a sweep never creates a trade, never takes the COUNTS slot (it needs the full zone + pin + SL + RR gate). */
export function SweepsCard({ sweeps, tf }: { sweeps: Sweep[] | undefined; tf: string }) {
  const g = groupSweeps(sweeps, tf);
  const none = !g.selected.length && !g.higher.length && !g.lower.length;
  return (
    <section className="rounded-xl border border-line bg-ink-900" aria-label="Liquidity sweeps" data-sweeps>
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-xs font-medium uppercase tracking-wider text-sub">Liquidity sweeps</h2>
        <span className="text-[10px] text-dim">context only · all timeframes</span>
      </header>
      <div className="space-y-2 px-4 py-3 text-xs">
        {none && <div className="text-dim">No active sweep on any timeframe.</div>}
        {g.selected.length > 0 && (
          <div><div className="mb-1 text-[10px] uppercase tracking-wider text-dim">{tf} (selected)</div>
            <ul className="space-y-1.5">{g.selected.map((s) => <Row key={s.id} s={s} />)}</ul></div>
        )}
        {g.higher.length > 0 && (
          <div><div className="mb-1 text-[10px] uppercase tracking-wider text-dim">Higher timeframes (context)</div>
            <ul className="space-y-1.5">{g.higher.map((s) => <Row key={s.id} s={s} dim />)}</ul></div>
        )}
        {g.lower.length > 0 && (
          <div><div className="mb-1 text-[10px] uppercase tracking-wider text-dim">Lower timeframes</div>
            <ul className="space-y-1.5">{g.lower.map((s) => <Row key={s.id} s={s} dim />)}</ul></div>
        )}
      </div>
    </section>
  );
}

/** Where signals are viewed: a "Sweep-confirmed" badge when a sweep led to the live pin, plus passive watch lines for a
 *  sweep sitting at a zone / marked level. Display only: it never creates, changes or counts a trade. */
export function SweepTag({ sweeps, live }: { sweeps: Sweep[] | undefined; live: LiveSignal[] | undefined }) {
  const s = liveSignal(live);
  const behind = sweepBehind(s, sweeps);
  const watch = sweepWatch(sweeps, s);
  if (!behind && !watch.length) return null;
  return (
    <div className="space-y-1 text-[11px]" data-sweep-tag>
      {behind && (
        <div data-sweep-badge className="inline-flex rounded border border-dashed px-1.5 py-0.5" style={{ borderColor: SWEEP_COLOUR, color: SWEEP_COLOUR }}>
          {sweepConfirmedText(behind, behind.tf)}
        </div>
      )}
      {watch.map((w) => <div key={w} data-sweep-watch className="text-sub"><span style={{ color: SWEEP_COLOUR }}>◌</span> {w}</div>)}
    </div>
  );
}
