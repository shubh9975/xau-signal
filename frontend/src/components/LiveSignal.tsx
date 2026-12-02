import { TfChip } from "./TfChip";
import { AT_ZONE_DEF, ladderSides, ladderText, liveBlockReason, liveHeadline, liveVerdict, liveZoneText, TF_NAME } from "../lib/levelSignals";
import { capLabel } from "../lib/capText";
import { fmtPrice } from "../lib/time";
import { Collapsible } from "./Collapsible";
import { headsUp, headsUpText } from "../lib/tfPatterns";
import type { LiveSignal, TfPatterns } from "../lib/types";

const rowCls = (status: string, side: string | null, sigSide: string | null, active: boolean) =>
  status === "WAITING" || status === "NONE" ? "text-dim"
    : !active ? "text-sub"
      : side === sigSide ? (status === "PIN" ? "font-semibold text-gold" : "text-txt") : "text-bear";

/** v5.22: THE live signal, read on 5m -> 15m -> 30m -> 1h closes. Only an ACTIVE verdict is drawn as a BUY/SELL card
 *  with entry / SL / TP. Disagreeing timeframes or a setup the locked risk rules refuse show as NO TRADE in a
 *  neutral colour with the reason, and no entry line. Paper only: nothing here places an order. */
export function LiveSignalView({ s, compact = false, defaultDetailsOpen = false, patterns }: {
  s: LiveSignal; compact?: boolean; defaultDetailsOpen?: boolean; patterns?: TfPatterns }) {
  const v = liveVerdict(s);
  // a FORMING opposing pattern is a heads-up only when the card actually has a side to oppose: on a WAITING
  // card (no side yet) it fired for a pattern that opposed nothing.
  const hu = s.pattern_conflict || !s.side ? null : headsUp(patterns, s);   // v5.25.6: a FORMING opposing pattern: info only, never blocks
  const active = v === "ACTIVE";
  const shown = active || v === "EXTRA";   // a BUY/SELL card with levels (EXTRA = shadow-tracked)
  const col = shown ? (s.side === "BUY" ? "text-bull" : "text-bear") : v === "WAITING" ? "text-gold" : "text-sub";
  return (
    <div data-verdict={v} className="text-[11px]">
      <div className="flex items-baseline justify-between gap-2">
        {s.side && s.tf && <TfChip tf={s.tf} />}
        <span className={`text-[12px] font-bold ${col}`}>{liveHeadline(s)}</span>
        <span className="shrink-0 font-mono text-dim" title={AT_ZONE_DEF}>{s.at_zone_now ? "at zone" : "left zone"}</span>
      </div>
      {hu && <div data-heads-up className="my-0.5 inline-block rounded border border-line px-1.5 py-0.5 text-[10px] text-dim" title="Not a gate: only a CONFIRMED pattern gates a setup">{headsUpText(hu)}</div>}
      <div className="tnum break-words font-mono text-dim">Zone {liveZoneText(s)}{s.members.length > 1 ? ` (${s.members.length} levels)` : ""}</div>
      {shown && (
        <div className="my-1 h-1 w-full rounded bg-ink-800" aria-label={`confidence ${s.confidence}%`}>
          <div className={`h-1 rounded ${s.side === "BUY" ? "bg-bull" : "bg-bear"}`} style={{ width: `${s.confidence}%` }} />
        </div>
      )}
      <div className="mt-1">
        <Collapsible title="Details: per-timeframe candles and reasons" defaultOpen={defaultDetailsOpen}>
          <div data-details className="space-y-0.5 text-sub">
            {v === "DISAGREE" && <div className="tnum break-words font-mono">{ladderSides(s)}</div>}
            {v === "NO_TRADE" && <div className="break-words">{liveBlockReason(s)}</div>}
            <ul className="tnum font-mono">
              {s.ladder.filter((r) => !compact || r.status !== "WAITING" || r === s.ladder.find((x) => x.status === "WAITING"))
                .map((r) => (
                  <li key={r.tf} data-tf={r.tf} className={`break-words ${rowCls(r.status, r.side, s.side, active)}`}>
                    {ladderText(r)}
                  </li>
                ))}
            </ul>
          </div>
        </Collapsible>
      </div>
      {shown && s.entry != null && (
        <div className="tnum mt-0.5 font-mono text-txt" data-levels>
          <div>{s.side} · {s.trigger_type ?? "Zone"} · Entry {fmtPrice(s.entry)}</div>
          <div>SL {fmtPrice(s.sl!)} (${(s.risk_usd ?? Math.abs(s.entry - s.sl!)).toFixed(2)} risk{s.sl_clamped ? ", clamped" : ""})</div>
          <div>TP1 {fmtPrice(s.tp1!)} (RR {s.rr1!.toFixed(2)}) · TP2 {fmtPrice(s.tp2!)} (RR {s.rr2!.toFixed(2)})</div>
        </div>
      )}
      {v === "ENDED" && (
        <div data-terminal={s.hit ?? s.state} className="tnum mt-0.5 font-mono text-sub">
          <div>Ended, not live: the confirmed {s.side} {s.hit === "TP1" || s.state === "TP1_HIT" ? "reached TP1" : "hit its stop"}. It does not count.</div>
          {s.entry != null && <div>Entry {fmtPrice(s.entry)} · SL {fmtPrice(s.sl!)} · TP1 {fmtPrice(s.tp1!)}. Result is in History / the paper ledger.</div>}
        </div>
      )}
      {shown && s.sl_clamped && s.sl_structural_usd != null && s.sl_structural_usd > (s.risk_usd ?? 0) && (
        <div className="text-sub">Wick stop would need ${s.sl_structural_usd.toFixed(2)}; clamped into the $10–$17 range.</div>
      )}
      {v === "EXTRA" && <div data-rr-badge className="text-gold">{s.rr_warning} · not counted, tracked in the shadow book</div>}
      {active && (
        <div className="text-gold">
          {`Counts (${TF_NAME[s.tf ?? ""] ?? s.tf}) · ${capLabel(s.daily_cap)}`}
        </div>
      )}
    </div>
  );
}
