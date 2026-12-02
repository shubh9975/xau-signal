import { useCallback, useEffect, useState } from "react";
import { capLabel } from "../lib/capText";
import { fetchPerformance, startBacktest, type PerfBucket, type Performance } from "../lib/api";
import { fmtPrice } from "../lib/time";
import { ClosedMarketRows } from "./ClosedMarketRows";

const PERIODS: [number, string][] = [[1, "24h"], [7, "7d"], [30, "30d"], [0, "All"]];
const MODE_TXT: Record<string, string> = { scalp: "Scalping", intraday: "Intraday", swing: "Swing" };

const r = (v: number | null | undefined) => (v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(2)}R`);
const pct = (v: number | null | undefined) => (v == null ? "–" : `${v.toFixed(0)}%`);
const tone = (v: number | null | undefined) => (v == null ? "text-sub" : v > 0 ? "text-bull" : v < 0 ? "text-bear" : "text-sub");

function Row({ label, b }: { label: string; b: PerfBucket }) {
  return (
    <tr className="border-t border-line">
      <td className="py-1 pr-2 text-sub">{label}</td>
      <td className="tnum text-right">{b.closed}{b.open ? <span className="text-dim">+{b.open}</span> : null}</td>
      <td className="tnum text-right">{pct(b.win_rate)}</td>
      <td className={`tnum text-right ${tone(b.avg_r)}`}>{r(b.avg_r)}</td>
      <td className={`tnum text-right ${tone(b.total_r)}`}>{b.closed ? `${b.total_r > 0 ? "+" : ""}${b.total_r.toFixed(1)}` : "–"}</td>
    </tr>
  );
}

/** Success rate of the app: forward test (paper journal) or a backtest on real history. */
export function PerformanceCard() {
  const [source, setSource] = useState<"journal" | "backtest">("journal");
  const [days, setDays] = useState(7);
  const [data, setData] = useState<Performance | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [book, setBook] = useState<"counts" | "shadow">("counts");

  const load = useCallback(() => {
    fetchPerformance(source, days, book).then((d) => { setData(d); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  }, [source, days, book]);

  useEffect(() => { load(); }, [load]);
  const running = data?.job.state === "running";
  useEffect(() => {                                   // poll while a backtest runs; journal refreshes every minute
    const t = setInterval(load, running ? 4000 : 60000);
    return () => clearInterval(t);
  }, [load, running]);

  const run = async () => {
    try {
      setSource("backtest");
      await startBacktest(3);
      load();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const o = data?.overall;
  return (
    <section className="rounded-xl border border-line bg-ink-900">
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-xs font-medium uppercase tracking-wider text-sub">Performance</h2>
        <div className="flex gap-1 text-[10px]">
          {(["journal", "backtest"] as const).map((s) => (
            <button key={s} type="button" onClick={() => setSource(s)}
              className={`rounded px-2 py-0.5 ${source === s ? "bg-gold/15 text-gold" : "text-sub hover:text-txt"}`}>
              {s === "journal" ? "Live paper" : "Backtest"}
            </button>
          ))}
        </div>
      </header>
      <div className="px-4 py-3 text-xs">
        <div className="mb-2 flex gap-1 text-[10px]">
          {PERIODS.map(([d, l]) => (
            <button key={d} type="button" onClick={() => setDays(d)}
              className={`rounded border px-2 py-0.5 ${days === d ? "border-gold/50 text-gold" : "border-line text-sub hover:text-txt"}`}>{l}</button>
          ))}
        </div>
        {source === "journal" && (
          <div className="mb-2 flex items-center gap-1 text-[10px]">
            {(["counts", "shadow"] as const).map((b) => (
              <button key={b} type="button" onClick={() => setBook(b)}
                className={`rounded border px-2 py-0.5 ${book === b ? "border-gold/50 text-gold" : "border-line text-sub hover:text-txt"}`}>
                {b === "counts" ? "COUNTS" : `Extra / shadow${data?.shadow ? ` (${data.shadow.signals})` : ""}`}
              </button>
            ))}
            <span className="ml-auto text-dim">{capLabel(data?.daily_cap)}</span>
          </div>
        )}
        {err && <p className="mb-2 text-[11px] text-bear">{err}</p>}
        {o && (
          <div className="grid grid-cols-4 gap-2 text-center">
            <div><div className="tnum text-base text-txt">{o.signals}</div><div className="text-[10px] text-dim">signals</div></div>
            <div><div className="tnum text-base text-txt">{pct(o.win_rate)}</div><div className="text-[10px] text-dim">win rate</div></div>
            <div><div className={`tnum text-base ${tone(o.avg_r)}`}>{r(o.avg_r)}</div><div className="text-[10px] text-dim">avg / trade</div></div>
            <div><div className={`tnum text-base ${tone(o.total_r)}`}>{o.closed ? `${o.total_r > 0 ? "+" : ""}${o.total_r.toFixed(1)}R` : "–"}</div><div className="text-[10px] text-dim">total</div></div>
          </div>
        )}
        {o && o.total_usd != null && o.closed > 0 && (
          <p className="tnum mt-2 text-[10px] text-sub" data-usd>
            <span className={tone(o.total_usd)}>{o.total_usd > 0 ? "+" : ""}${o.total_usd.toFixed(2)} ({o.total_pips} pips)</span>
            {` · max DD $${Math.abs(o.max_dd_usd ?? 0).toFixed(2)} · avg MFE $${(o.avg_mfe_usd ?? 0).toFixed(2)} · best MFE $${(o.max_mfe_usd ?? 0).toFixed(2)} (per oz)`}
          </p>
        )}
        {data?.active && data.active.length > 0 && (
          <ul className="mt-2 divide-y divide-line text-[10px]" data-active-trades>
            {data.active.map((t) => (
              <li key={t.id} className="tnum py-1 font-mono">
                <span className={t.side === "BUY" ? "text-bull" : "text-bear"}>{t.side}</span> {t.trigger_type} · in {fmtPrice(t.entry)} · SL {fmtPrice(t.sl)} (${t.risk_usd.toFixed(2)})
                · TP1 {fmtPrice(t.tp1)} ({t.rr1.toFixed(1)}R) · TP2 {fmtPrice(t.tp2)} ({t.rr2.toFixed(1)}R)
                <div className="text-dim">MFE ${t.mfe_usd.toFixed(2)} ({t.mfe_pips} pips) · PnL <span className={tone(t.pnl_usd)}>${t.pnl_usd.toFixed(2)} ({t.pnl_pips} pips, {r(t.r)})</span>{t.rr_warning ? ` · ${t.rr_warning}` : ""}</div>
              </li>
            ))}
          </ul>
        )}
        {o && (
          <p className="mt-2 text-[10px] text-dim">
            TP1 {o.outcomes.TP1 ?? 0} · TP2 {o.outcomes.TP2 ?? 0} · SL {o.outcomes.SL ?? 0} · expired {o.outcomes.EXP ?? 0} · max drawdown {o.max_dd_r.toFixed(1)}R
            {o.closed > 0 && o.closed < 30 ? " · under 30 trades: mostly luck so far" : ""}
          </p>
        )}
        {source === "backtest" && (
          <div className="mt-2 flex items-center justify-between gap-2">
            <span className="min-w-0 truncate text-[10px] text-dim">
              {running ? data?.job.message : data?.job.state === "error" ? <span className="text-bear">{data.job.message}</span>
                : data?.meta.data || "No backtest yet"}
            </span>
            <button type="button" disabled={running} onClick={run}
              className="shrink-0 rounded border border-gold/50 px-2 py-0.5 text-[10px] text-gold disabled:opacity-50">
              {running ? "Running…" : "Run 3-month backtest"}
            </button>
          </div>
        )}
        {source === "journal" && o && !o.signals && (
          <p className="mt-2 text-[11px] text-sub">No finished paper trades yet. Every signal is logged here when it hits TP or SL.</p>
        )}
        {data && o && o.signals > 0 && (
          <button type="button" onClick={() => setOpen(!open)} className="mt-2 text-[10px] text-sub underline hover:text-txt">
            {open ? "Hide details" : "Show details (by mode, trigger, rule, recent trades)"}
          </button>
        )}
        {source === "journal" && <ClosedMarketRows report={data?.closed_market} />}
        {open && data && (
          <div className="mt-2 space-y-3">
            <table className="w-full text-[11px]">
              <thead className="text-[10px] text-dim"><tr><th className="text-left">by mode</th><th className="text-right">trades</th><th className="text-right">win</th><th className="text-right">avg</th><th className="text-right">R</th></tr></thead>
              <tbody>{Object.entries(data.by_mode).map(([m, b]) => <Row key={m} label={MODE_TXT[m] ?? m} b={b} />)}</tbody>
            </table>
            <table className="w-full text-[11px]">
              <thead className="text-[10px] text-dim"><tr><th className="text-left">by trigger</th><th className="text-right">trades</th><th className="text-right">win</th><th className="text-right">avg</th><th className="text-right">R</th></tr></thead>
              <tbody>{Object.entries(data.by_trigger).map(([k, b]) => <Row key={k} label={k === "ENGULFING" ? "Engulfing" : k === "NECKLINE_RETEST" ? "Neckline pullback" : k === "FULL_CANDLE" ? "Full candle" : "Rejection + close"} b={b} />)}</tbody>
            </table>
            {Object.keys(data.by_tag).length > 0 && (
              <table className="w-full text-[11px]">
                <thead className="text-[10px] text-dim"><tr><th className="text-left">rule present</th><th className="text-right">trades</th><th className="text-right">win</th><th className="text-right">avg</th><th className="text-right">vs without</th></tr></thead>
                <tbody>
                  {Object.entries(data.by_tag).map(([k, v]) => (
                    <tr key={k} className="border-t border-line">
                      <td className="py-1 pr-2 text-sub">{k}</td>
                      <td className="tnum text-right">{v.with.closed}</td>
                      <td className="tnum text-right">{pct(v.with.win_rate)}</td>
                      <td className={`tnum text-right ${tone(v.with.avg_r)}`}>{r(v.with.avg_r)}</td>
                      <td className={`tnum text-right ${tone(v.without.avg_r)}`}>{r(v.without.avg_r)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <ul className="scroll-thin max-h-56 divide-y divide-line overflow-y-auto">
              {data.recent.map((t) => (
                <li key={`${t.ts}-${t.mode}`} className="tnum flex items-center justify-between gap-2 py-1 text-[10px]">
                  <span className="text-dim">{new Date(t.ts * 1000).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
                  <span className={t.side === "BUY" ? "text-bull" : "text-bear"}>{t.side}</span>
                  <span className="text-sub">{MODE_TXT[t.mode] ?? t.mode}</span>
                  <span className="font-mono">{fmtPrice(t.entry)}</span>
                  <span className="text-sub">{t.outcome}</span>
                  <span className={tone(t.r)}>{t.outcome === "OPEN" ? "" : r(t.r)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
