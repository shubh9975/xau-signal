import { TF_NAME } from "../lib/levelSignals";
import { patternWhenText } from "../lib/patternTimes";
import { neckDistanceText, PATTERN_TF_ORDER } from "../lib/tfPatterns";
import type { TfPattern, TfPatterns } from "../lib/types";

const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function Chip({ p }: { p: TfPattern }) {
  const confirmed = p.status === "CONFIRMED";
  return (
    <li data-pattern={`${p.tf}-${p.type}`} data-status={p.status} className="break-words">
      <span className="font-semibold text-sub">{p.name}</span>{" "}
      <span className="font-mono text-dim">{p.bias === "BEARISH" ? "▼ bearish" : "▲ bullish"}</span>{" "}
      <span data-badge className={`rounded px-1 text-[10px] ${confirmed ? "bg-gold/20 text-gold" : "border border-line text-dim"}`}>{p.status}</span>
      {p.gating_active && <span data-gating className="ml-1 rounded border border-line px-1 text-[10px] text-sub" title="This confirmed pattern is currently demoting an opposing setup to shadow">gating</span>}
      <div className="tnum font-mono text-dim">
        neckline {money(p.neckline)} · {neckDistanceText(p)}
        {p.near_zone && <> · near {TF_NAME[p.near_zone.tf] ?? p.near_zone.tf} zone {money(p.near_zone.bottom)}–{money(p.near_zone.top)}</>}
        {p.status === "FORMING" && p.needs_close && <> · needs {p.needs_close}</>}
      </div>
      <div data-pattern-when className="tnum font-mono text-dim">{patternWhenText({ tf: p.tf, stage: p.status, swing_ts: p.swing_ts, break_ts: p.break_ts })}</div>
      <div className="tnum font-mono text-dim">{Object.entries(p.extremes).map(([k, v]) => `${k} ${money(v)}`).join(" · ")}</div>
    </li>
  );
}

/** v5.25.6: every detected FORMING / CONFIRMED pattern per timeframe. Display only: nothing here creates or changes a signal. */
export function PatternsByTfCard({ patterns }: { patterns: TfPatterns | undefined }) {
  return (
    <div className="space-y-1.5 p-3 text-[11px]" data-patterns-by-tf>
      {PATTERN_TF_ORDER.map((tf) => {
        const rows = patterns?.[tf] ?? [];
        return (
          <div key={tf} data-tf={tf} className="flex gap-2">
            <span className="w-8 shrink-0 font-mono text-sub">{TF_NAME[tf] ?? tf}</span>
            {rows.length ? <ul className="min-w-0 flex-1 space-y-1">{rows.map((p) => <Chip key={`${p.type}-${p.neckline}`} p={p} />)}</ul>
              : <span className="text-dim">None</span>}
          </div>
        );
      })}
      <div className="text-dim">Confirmed = a closed candle beyond the neckline (a wick never counts). Only a CONFIRMED pattern can gate a setup.</div>
    </div>
  );
}
