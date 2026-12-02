import type { ClosedMarketReport, PerfBucket } from "../lib/api";
import { shadowCandleTime } from "../lib/shadow";
import { fmtR, fmtWin } from "../lib/summary";
import { TF_NAME } from "../lib/levelSignals";
import { fmtPrice } from "../lib/time";

const line = (label: string, b: PerfBucket) =>
  `${label}: ${b.signals} ${b.signals === 1 ? "row" : "rows"} · ${b.closed} closed · win ${fmtWin(b.win_rate)} · total ${fmtR(b.closed ? b.total_r : null)}`;

/** Rows left out of the stats because their signal candle lay in closed market hours. Shown for all time; the ledger is unchanged. */
export function ClosedMarketRows({ report }: { report: ClosedMarketReport | undefined }) {
  if (!report?.total) return null;
  return (
    <div className="mt-2 border-t border-line pt-2 text-[10px]" data-closed-market>
      <h3 className="font-semibold uppercase tracking-wider text-sub">
        Closed-market rows <span className="font-normal normal-case text-dim">(excluded from all stats above · all time)</span>
      </h3>
      <div className="tnum text-dim" data-closed-market-counts>{line("COUNTS book", report.counts)}</div>
      <div className="tnum text-dim" data-closed-market-shadow>{line("Shadow book", report.shadow)}</div>
      <details>
        <summary className="cursor-pointer text-sub">Show {report.total} excluded</summary>
        <ul className="tnum mt-1 max-h-56 divide-y divide-line overflow-y-auto font-mono">
          {report.trades.map((t) => (
            <li key={t.id} className="py-0.5" data-closed-market-row={t.id}>
              {t.book === "counts" ? "COUNTS" : "shadow"} · <span className={t.side === "BUY" ? "text-bull" : "text-bear"}>{t.side}</span>{" "}
              {TF_NAME[t.tf] ?? t.tf} {shadowCandleTime(t)} · in {fmtPrice(t.entry)} · {t.open ? "open" : `${t.status} ${fmtR(t.r)}`}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
