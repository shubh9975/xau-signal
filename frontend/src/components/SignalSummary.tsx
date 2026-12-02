import { Fragment, useCallback, useEffect, useState } from "react";
import { fetchPerformance, type Performance } from "../lib/api";
import { channelTfRows, fmtR, fmtWin, healthLines, summaryRows, type HealthLine } from "../lib/summary";
import type { FeedStatus, SignalSnapshot } from "../lib/types";
import type { ConnState } from "../lib/ws";

const PERIODS: [number, string][] = [[1, "24h"], [7, "7d"], [30, "30d"], [0, "All"]];
const TONE: Record<HealthLine["tone"], string> = { ok: "text-bull", warn: "text-gold", bad: "text-bear", dim: "text-sub" };
const rTone = (v: number | null) => (v == null ? "text-sub" : v > 0 ? "text-bull" : v < 0 ? "text-bear" : "text-sub");

/** Pure view (exported for tests): the three books side by side, Live COUNTS never merged with Shadow channel_breakout. */
export function SignalSummaryView({ data, feed, conn, snap, err, markedError }: {
  data: Performance | null; feed: FeedStatus | null; conn: ConnState; snap: SignalSnapshot | undefined; err?: string | null; markedError?: string | null;
}) {
  const rows = summaryRows(data?.summary, data?.daily_cap ?? 0);
  const health = healthLines(feed, conn, snap, undefined, markedError);
  const byTf = channelTfRows(data?.summary);
  return (
    <div className="space-y-3 px-4 py-3 text-xs" data-signal-summary>
      {err && <p className="text-[11px] text-bear">{err}</p>}
      <table className="w-full text-[11px]">
        <thead className="text-[10px] text-dim">
          <tr><th className="text-left font-normal">book</th><th className="text-right font-normal">signals</th><th className="text-right font-normal">closed</th>
            <th className="text-right font-normal">win rate</th><th className="text-right font-normal">avg R</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <Fragment key={r.key}>
            <tr className={`border-t border-line ${r.key === "live" ? "" : "text-sub"}`} data-book={r.key}>
              <td className="py-1 pr-2">
                <div className={r.key === "live" ? "font-medium text-txt" : ""}>{r.label}</div>
                <div className="text-[10px] text-dim">{r.note}</div>
              </td>
              <td className="tnum text-right">{r.signals}{r.open ? <span className="text-dim"> ({r.open} open)</span> : null}</td>
              <td className="tnum text-right">{r.closed}</td>
              <td className="tnum text-right" data-win>{fmtWin(r.winRate)}</td>
              <td className={`tnum text-right ${rTone(r.avgR)}`}>{fmtR(r.avgR)}</td>
            </tr>
            {r.key === "shadow_channel" && byTf.map((t) => (
              <tr key={t.tf} className={`text-[10px] ${t.signals ? "text-sub" : "text-dim"}`} data-channel-tf-row={t.tf}>
                <td className="py-0.5 pl-3">{t.label} channel</td>
                <td className="tnum text-right">{t.signals}{t.open ? <span className="text-dim"> ({t.open} open)</span> : null}</td>
                <td className="tnum text-right">{t.closed}</td>
                <td className="tnum text-right">{fmtWin(t.winRate)}</td>
                <td className={`tnum text-right ${rTone(t.avgR)}`}>{fmtR(t.avgR)}</td>
              </tr>
            ))}
            </Fragment>
          ))}
        </tbody>
      </table>
      <p className="text-[10px] text-dim">Live and shadow are separate ledgers: shadow results never change the Live win rate or the daily slot.</p>
      {data?.closed_market?.total ? (
        <p className="text-[10px] text-dim" data-closed-market-note>
          {data.closed_market.total} closed-market rows ({data.closed_market.counts.signals} COUNTS, {data.closed_market.shadow.signals} shadow) are not in these figures: see Performance.
        </p>
      ) : null}
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11px]" data-health>
        {health.map((h) => (
          <div key={h.label} className="contents">
            <dt className="text-dim">{h.label}</dt>
            <dd className={`tnum ${TONE[h.tone]}`}>{h.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Signals & health panel: loads /performance (journal) and shows the summary + live app health. Refreshes every minute. */
export function SignalSummaryCard({ snap, feed, conn, markedError }: {
  snap: SignalSnapshot | undefined; feed: FeedStatus | null; conn: ConnState; markedError?: string | null;
}) {
  const [days, setDays] = useState(7);
  const [data, setData] = useState<Performance | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    fetchPerformance("journal", days, "counts").then((d) => { setData(d); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  }, [days]);
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);
  return (
    <section aria-label="Signals and health" data-signals-health>
      <div className="flex gap-1 px-4 pt-3 text-[10px]">
        {PERIODS.map(([d, l]) => (
          <button key={d} type="button" onClick={() => setDays(d)}
            className={`rounded border px-2 py-0.5 ${days === d ? "border-gold/50 text-gold" : "border-line text-sub hover:text-txt"}`}>{l}</button>
        ))}
      </div>
      <SignalSummaryView data={data} feed={feed} conn={conn} snap={snap} err={err} markedError={markedError} />
    </section>
  );
}
