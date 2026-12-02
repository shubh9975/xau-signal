import { useEffect } from "react";
import { dismissToast, setAlertPrefs, setMode } from "../lib/store";
import { fmtPrice, fmtTime, ordinal } from "../lib/time";
import { isConfirmed, PATTERN_NAME, patternState } from "../lib/patterns";
import { MODE_LABEL, type Pattern, type SignalAlert } from "../lib/types";
import { TF_NAME } from "../lib/levelSignals";
import { TfChip } from "./TfChip";

const STATUS: Record<SignalAlert["status"], { text: string; tone: string }> = {
  ACTIVE: { text: "New signal", tone: "border-info/60" },
  TP1_HIT: { text: "TP1 reached", tone: "border-bull/60" },
  TP2_HIT: { text: "TP2 reached", tone: "border-bull/60" },
  STOPPED: { text: "Stopped out", tone: "border-bear/60" },
  INVALIDATED: { text: "Invalidated", tone: "border-bear/60" },
};

function Toast({ a }: { a: SignalAlert }) {
  useEffect(() => {
    const t = setTimeout(() => dismissToast(a.id), a.event === "NEW" ? 20000 : 8000);
    return () => clearTimeout(t);
  }, [a.id, a.event]);
  const buy = a.side === "BUY";
  const st = STATUS[a.status];
  return (
    <div role="alert" className={`pointer-events-auto w-[320px] overflow-hidden rounded-xl border bg-ink-900/95 shadow-2xl backdrop-blur ${st.tone}`}>
      <button type="button" onClick={() => { setMode(a.mode); dismissToast(a.id); }} className="block w-full px-4 py-3 text-left hover:bg-ink-850">
        <div className="flex items-center justify-between">
          <span className={`text-sm font-bold ${buy ? "text-bull" : "text-bear"}`}>
            {a.side} XAUUSD <TfChip tf={a.tf} />{a.test && <span className="ml-2 rounded bg-info/20 px-1.5 py-px text-[10px] text-info">TEST</span>}
          </span>
          <span className="text-[10px] uppercase tracking-wider text-sub">{st.text} · {MODE_LABEL[a.mode]}</span>
        </div>
        {a.event === "NEW" ? (
          <>
            <div className="tnum mt-1.5 grid grid-cols-3 gap-2 font-mono text-xs">
              <span><span className="text-dim">Entry </span>{fmtPrice(a.entry)}</span>
              <span className="text-bear"><span className="text-dim">SL </span>{fmtPrice(a.sl)}</span>
              <span className="text-bull"><span className="text-dim">TP1 </span>{fmtPrice(a.tp1)}</span>
            </div>
            <div className="mt-1.5 text-[11px] text-sub">
              {a.kind === "NECKLINE_RETEST"
                ? <>Neckline pullback {fmtPrice((a.zone_bottom + a.zone_top) / 2)} · 5m + 15m closed beyond · R:R {a.rr_tp1.toFixed(1)}</>
                : <>{a.zone_touch_n > 0 ? `${ordinal(a.zone_touch_n)} touch of ` : ""}{TF_NAME[a.zone_tf] ?? a.zone_tf} zone {fmtPrice(a.zone_bottom)}–{fmtPrice(a.zone_top)} ·{" "}
                  {a.kind === "ENGULFING" ? "engulfing" : a.kind === "FULL_CANDLE" ? "full-bodied candle" : `${Math.round(a.rejection_wick_pct)}% wick`} + clean close · R:R {a.rr_tp1.toFixed(1)}</>}
            </div>
          </>
        ) : (
          <div className="mt-1 text-xs text-sub">Entry {fmtPrice(a.entry)} · {fmtTime(a.created_at)}</div>
        )}
      </button>
      <button type="button" aria-label="Dismiss" onClick={() => dismissToast(a.id)}
        className="w-full border-t border-line py-1 text-[10px] text-dim hover:text-sub">Dismiss</button>
    </div>
  );
}

export function AlertToasts({ toasts }: { toasts: SignalAlert[] }) {
  if (!toasts.length) return null;
  return (
    <div className="pointer-events-none fixed right-3 top-3 z-50 flex flex-col gap-2" aria-live="assertive">
      {toasts.map((a) => <Toast key={`${a.id}:${a.status}`} a={a} />)}
    </div>
  );
}

export function AlertsPanel({ alerts, prefs, patterns }: {
  alerts: SignalAlert[]; prefs: { browser: boolean; sound: boolean }; patterns?: Pattern[];
}) {
  const canNotify = typeof Notification !== "undefined";
  const confirmed = (patterns ?? []).filter(isConfirmed);
  return (
    <section className="rounded-xl border border-line bg-ink-900">
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-xs font-medium uppercase tracking-wider text-sub">Signal alerts</h2>
        <div className="flex gap-1.5">
          {canNotify && (
            <button type="button" onClick={() => void setAlertPrefs({ browser: !prefs.browser })}
              className={`rounded border px-2 py-0.5 text-[10px] ${prefs.browser ? "border-gold/50 bg-gold/10 text-gold" : "border-line text-sub hover:text-txt"}`}>
              {prefs.browser ? "Notifications on" : "Enable notifications"}
            </button>
          )}
          <button type="button" onClick={() => void setAlertPrefs({ sound: !prefs.sound })}
            className={`rounded border px-2 py-0.5 text-[10px] ${prefs.sound ? "border-gold/50 bg-gold/10 text-gold" : "border-line text-sub hover:text-txt"}`}>
            Sound {prefs.sound ? "on" : "off"}
          </button>
        </div>
      </header>
      <ul className="scroll-thin max-h-56 divide-y divide-line overflow-y-auto">
        {confirmed.map((p) => {
          const sell = p.direction === "SELL";
          return (
            <li key={`pat-${p.type}-${p.tf}`} className="px-4 py-2 text-xs" data-testid="pattern-alert">
              <div className="flex items-center gap-3">
                <span className={`w-9 shrink-0 font-bold ${sell ? "text-bear" : "text-bull"}`}>{sell ? "SELL" : "BUY"}</span>
                <span className="min-w-0 flex-1 text-txt">{PATTERN_NAME[p.type]} <TfChip tf={p.tf} /></span>
                <span className="tnum shrink-0 text-[10px] text-sub">neckline <span className="font-mono text-txt">{fmtPrice(p.neckline)}</span></span>
              </div>
              <div className="mt-0.5 pl-12 text-[10px] text-sub">
                {patternState(p)}{p.break_ts ? ` · broke ${fmtTime(p.break_ts, true)}` : ""}
              </div>
            </li>
          );
        })}
        {alerts.map((a) => (
          <li key={a.id}>
            <button type="button" onClick={() => setMode(a.mode)} className="flex w-full items-center gap-3 px-4 py-2 text-left text-xs hover:bg-ink-850">
              <span className={`w-9 shrink-0 font-bold ${a.side === "BUY" ? "text-bull" : "text-bear"}`}>{a.side}</span>
              {a.test && <span className="rounded bg-info/20 px-1 text-[9px] text-info">TEST</span>}
              <span className="tnum min-w-0 flex-1 font-mono text-txt">{fmtPrice(a.entry)}
                <span className="ml-2 font-sans text-[10px] text-dim">{MODE_LABEL[a.mode]} · {TF_NAME[a.tf] ?? a.tf}</span></span>
              <span className="shrink-0 text-[10px] text-sub">{STATUS[a.status].text}</span>
              <span className="tnum shrink-0 text-[10px] text-dim">{fmtTime(a.confirm_ts)}</span>
            </button>
          </li>
        ))}
        {!alerts.length && !confirmed.length && <li className="px-4 py-3 text-xs text-sub">No signals yet. Alerts appear here the moment a 3rd-touch reaction confirms.</li>}
      </ul>
    </section>
  );
}
