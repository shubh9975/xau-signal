import {
  channelSignalText, clock, earlyText, lastText, patternText, STATE_TEXT, stateTone, tfLabel, tradeText, zoneBreakText,
} from "../lib/radar";
import type { RadarRow, TfRadar } from "../lib/types";
import { TfChip } from "./TfChip";

const EARLY_MAX = 5;

/** The live status header: WHY a trade is or is not firing, kept visibly apart from the structure moves that are only forming. */
export function StatusStrip({ radar, blocked }: { radar: TfRadar | undefined; blocked?: string | null }) {
  if (!radar?.trade) return null;
  const early = radar.early ?? [];
  const shown = early.slice(0, EARLY_MAX);
  return (
    <section className="rounded-xl border border-line bg-ink-900 px-3 py-2 text-[11px]" aria-label="Live status" data-status-strip>
      <div data-trade-status>
        <span className="text-[10px] font-semibold uppercase tracking-wider text-sub">Trade signal </span>
        <span className={`break-words ${stateTone(radar.trade.state, radar.trade.side)}`}>{tradeText(radar)}</span>
        {blocked && <div data-signals-blocked className="text-gold">New signals blocked: {blocked}</div>}
      </div>
      <div className="mt-1 border-t border-line pt-1" data-early-watch>
        <span className="text-[10px] font-semibold uppercase tracking-wider text-sub">Early watch </span>
        <span className="text-[10px] text-dim">(structure only, not a trade)</span>
        {shown.length ? (
          <div className="mt-0.5 flex flex-wrap gap-1">
            {shown.map((e) => <span key={`${e.tf}-${e.what}-${e.direction}`} data-early={e.tf} className="rounded border border-dashed border-line px-1.5 text-sub">{earlyText(e)}</span>)}
            {early.length > shown.length && <span className="text-dim" title={early.slice(EARLY_MAX).map(earlyText).join(" · ")}>+{early.length - shown.length} more</span>}
          </div>
        ) : <div className="text-dim">No breakout, pullback, retest or forming pattern right now.</div>}
      </div>
    </section>
  );
}

function Line({ label, text, tone = "text-sub" }: { label: string; text: string; tone?: string }) {
  return (
    <div className="flex gap-1.5" data-line={label}>
      <span className="w-12 shrink-0 text-dim">{label}</span>
      <span className={`line-clamp-2 min-w-0 break-words ${tone}`} title={text}>{text}</span>
    </div>
  );
}

function Row({ r, selected }: { r: RadarRow; selected: boolean }) {
  const s = r.signal;
  const chSig = channelSignalText(r.channel);
  return (
    <li data-radar-tf={r.tf} data-selected={selected || undefined} className={`border-t border-line px-3 py-1 ${selected ? "bg-ink-800" : ""}`}>
      <div className="flex items-center gap-2">
        <TfChip tf={r.tf} />
        <span data-signal-state={s.state} className={`font-semibold ${stateTone(s.state, s.side)}`}>{s.side && s.state !== "NOT_RUN" ? `${s.side} · ` : ""}{STATE_TEXT[s.state] ?? s.state}</span>
      </div>
      {s.state !== "NO_READ" && <Line label="signal" text={`${s.reason}${s.next_close ? ` ${clock(s.next_close)}` : ""}${s.detail ? ` · ${s.detail}` : ""}`} tone={s.run ? "text-sub" : "text-dim"} />}
      {s.last && <Line label="" text={lastText(s.last)} tone="text-dim" />}
      {r.patterns.rows.length
        ? r.patterns.rows.map((p) => <Line key={`${p.name}-${p.neckline}`} label="pattern" text={patternText(p)} />)
        : <Line label="pattern" text={r.patterns.run ? "none" : `not run on ${tfLabel(r.tf)}${r.tf === "W1" ? " (W patterns: see Early radar)" : ""}`} tone="text-dim" />}
      {chSig && <Line label="shadow" text={chSig} tone="text-dim" />}
      {r.broken_zone && <Line label="break" text={zoneBreakText(r.broken_zone)} />}
    </li>
  );
}

/** Per-timeframe structure radar 5m .. W (display only). */
export function TfRadarCard({ radar, chartTf }: { radar: TfRadar | undefined; chartTf?: string }) {
  const rows = radar?.rows ?? [];
  return (
    <div className="text-[10px]" data-tf-radar>
      {!rows.length && <div className="px-3 py-2 text-dim">No radar data from the server yet.</div>}
      <ul>{rows.map((r) => <Row key={r.tf} r={r} selected={r.tf === chartTf} />)}</ul>
      {rows.some((r) => r.signal.state === "NO_READ") && <p className="border-t border-line px-3 py-1 text-dim">"no read": price is not at a zone / marked level, or the last read aged out.</p>}
    </div>
  );
}
