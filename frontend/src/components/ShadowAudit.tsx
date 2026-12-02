import { useEffect, useState } from "react";
import { fetchPerformance, type PaperTradeView } from "../lib/api";
import { outcomeLabel, shadowCandleTime, shadowResultText, shadowZoneText } from "../lib/shadow";
import { TF_NAME } from "../lib/levelSignals";
import { fmtPrice } from "../lib/time";

const outTone = (t: PaperTradeView) => t.open ? "text-gold" : t.status === "SL" ? "text-bear" : t.status === "EXP" ? "text-sub" : "text-bull";

/** Extra / shadow audit list: newest first, straight from the paper ledger (shadow book only). Check each row against
 *  TradingView. These trades are NOT in COUNTS stats and never use the 1/day slot. Paper only. */
export function ShadowAudit() {
  const [rows, setRows] = useState<PaperTradeView[] | null>(null);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const load = () => fetchPerformance("journal", 0, "shadow")
      .then((d) => { if (live) { setRows(d.shadow_trades ?? []); setTotal(d.shadow_total ?? 0); setErr(null); } })
      .catch((e) => { if (live) setErr(String(e.message ?? e)); });
    load();
    const t = setInterval(load, 30000);
    return () => { live = false; clearInterval(t); };
  }, []);
  return (
    <div className="mt-2 border-t border-line pt-2" data-shadow-audit>
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-sub">
        Extra / shadow trades <span className="font-normal normal-case text-dim">(audit vs TradingView · not counted in COUNTS · paper)</span>
      </h3>
      {err && <div className="text-bear">Could not load shadow trades: {err}</div>}
      {rows && <div className="text-dim" data-shadow-count>Showing {rows.length} most recent of {total} shadow trades</div>}
      {rows && rows.length === 0 && <div className="text-dim">No shadow trades yet.</div>}
      <ul className="tnum mt-1 max-h-72 divide-y divide-line overflow-y-auto font-mono">
        {(rows ?? []).map((t) => (
          <li key={t.id} className="py-1" data-shadow-row={t.id}>
            <div>
              <span className={t.side === "BUY" ? "text-bull" : "text-bear"}>{t.side}</span> {TF_NAME[t.tf] ?? t.tf} {shadowCandleTime(t)} · {shadowZoneText(t)}
              <span className={`float-right font-semibold ${outTone(t)}`}>{outcomeLabel(t)}</span>
            </div>
            <div className="text-dim">Entry {fmtPrice(t.entry)} · SL {fmtPrice(t.sl)} · TP1 {fmtPrice(t.tp1)} · TP2 {fmtPrice(t.tp2)}</div>
            {t.rr_warning && <div className="text-gold">{t.rr_warning}</div>}
            <div className={t.open ? "text-dim" : t.r > 0 ? "text-bull" : t.r < 0 ? "text-bear" : "text-dim"}>{shadowResultText(t)}</div>
          </li>
        ))}
      </ul>
    </div>
  );
}
