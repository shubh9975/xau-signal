import { useState } from "react";
import { invalidCount, lifecycleLabel, PATTERN_NAME, popupState, visiblePatterns } from "../lib/patterns";
import { patternWhenText } from "../lib/patternTimes";
import { fmtPrice } from "../lib/time";
import { liveHeadline, liveSignal, TF_NAME } from "../lib/levelSignals";
import type { LiveSignal, Pattern } from "../lib/types";
import { LiveSignalView } from "./LiveSignal";

/** Patterns for the dock: one line per (TYPE, TF), at most 3. v5.25: FALSE / invalidated patterns are hidden unless
 *  `showInvalid` (they are never deleted). A 15m pattern is never hidden behind the same type on another TF. */
export function popupPatterns(patterns: Pattern[] | undefined, max = 3, showInvalid = false): Pattern[] {
  const seen = new Set<string>();
  return visiblePatterns(patterns, showInvalid).filter((p) => {
    const k = `${p.type}|${p.tf}`;
    return seen.has(k) ? false : (seen.add(k), true);
  }).slice(0, max);
}

export function PatternLines({ pats }: { pats: Pattern[] }) {
  return (
    <ul className="tnum font-mono text-[11px]" data-pattern-lines>
      {pats.map((p) => {
        const lc = lifecycleLabel(p);
        return (
          <li key={`${p.type}-${p.tf}-${p.neckline}-${p.status}`} className="flex flex-col gap-0.5 py-0.5" data-lifecycle={lc}>
            <div className="flex flex-wrap gap-x-2">
              <span className="text-txt">{PATTERN_NAME[p.type]} {TF_NAME[p.tf] ?? p.tf}</span>
              <span className={`${lc === "CONFIRMED" ? "text-info" : lc === "FALSE" ? "text-bear" : "text-gold"}`}>{lc} · {popupState(p)}</span>
              <span className="ml-auto shrink-0 text-dim">NL {fmtPrice(p.neckline)}</span>
            </div>
            <div data-pattern-when className="text-dim">{patternWhenText({ tf: p.tf, stage: p.status, swing_ts: p.pivot_ts, break_ts: p.break_ts })}</div>
            {lc === "FORMING" && p.needs_close && <div className="break-words text-dim">needs {p.needs_close}</div>}
            {lc === "FALSE" && p.note && <div className="break-words text-dim">{p.note}</div>}
          </li>
        );
      })}
    </ul>
  );
}

/** v5.25: DOCKED above the chart (no longer a floating box over the candles). One headline row (the verdict) is always
 *  visible; the per-timeframe lines and the patterns open with the toggle. Invalid patterns: "Show invalid" toggle. */
export function PatternPopup({ patterns, live, defaultOpen = false }: { patterns: Pattern[] | undefined; live?: LiveSignal[]; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const [showInvalid, setShowInvalid] = useState(false);
  const s = liveSignal(live);
  const pats = popupPatterns(patterns, 3, showInvalid);
  const bad = invalidCount(patterns);
  if (!pats.length && !s && !bad) return null;
  return (
    <aside aria-label="Live signal and patterns" data-dock className="shrink-0 border-b border-line bg-ink-900 px-3 py-1.5 text-[11px]">
      <div className="flex flex-wrap items-center gap-x-3">
        <span className="font-bold text-txt" data-dock-headline>{s ? liveHeadline(s) : "No live signal"}</span>
        <span className="text-dim">{pats.length} pattern{pats.length === 1 ? "" : "s"}</span>
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="ml-auto text-dim underline decoration-dotted">
          {open ? "▾ Hide details" : "▸ Details"}
        </button>
      </div>
      {open && (
        <div className="mt-1 max-h-64 overflow-y-auto" data-dock-body>
          {s && <LiveSignalView s={s} compact />}
          {pats.length > 0 && <div className={s ? "mt-1.5 border-t border-line pt-1.5" : ""}><PatternLines pats={pats} /></div>}
          {(bad > 0 || showInvalid) && (
            <button type="button" data-show-invalid onClick={() => setShowInvalid((v) => !v)} className="mt-1 text-dim underline decoration-dotted">
              {showInvalid ? "Hide invalid patterns" : `Show invalid (${bad})`}
            </button>
          )}
        </div>
      )}
    </aside>
  );
}
