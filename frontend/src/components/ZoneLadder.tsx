import { useState } from "react";
import { liveHeadline, liveSignal } from "../lib/levelSignals";
import type { LiveSignal } from "../lib/types";
import { distAbove, distBelow, ladderRows, TF_LABEL, type MarkedLike, type Pair, type Rung } from "../lib/ladder";
import { capLabel } from "../lib/capText";
import { fmtPrice } from "../lib/time";
import type { SrLevel, Zone } from "../lib/types";

/** Always-visible zone ladder on the main screen: nearest zone above / below the LIVE price, per timeframe. */
function Cell({ r, price, up }: { r?: Rung; price: number; up: boolean }) {
  if (!r) return <span className="text-dim">{up ? "▲ none above" : "▼ none below"}</span>;
  const d = up ? distAbove(r, price) : distBelow(r, price);
  const tf = r.tfs.map((t) => TF_LABEL[t] ?? t).join("+");
  return (
    <span className="tnum font-mono" title={`${r.role}${r.markedPrices.length && !r.marked ? ` · your marked ${r.markedPrices.map(fmtPrice).join(", ")} inside` : ""}`}>
      <span className={up ? "text-bear" : "text-bull"}>{up ? "▲" : "▼"}</span>{" "}
      <span className="text-txt">{r.bottom === r.top ? fmtPrice(r.top) : `${fmtPrice(r.bottom)}–${fmtPrice(r.top)}`}</span>{" "}
      <span className="text-sub">{r.marked ? "marked" : `${tf} ${r.touches}t`}</span>{" "}
      <span className="text-gold">${d.toFixed(1)}</span>
    </span>
  );
}

/** No 3-touch zone that side on this timeframe: the nearest swing high/low, clearly labeled SR (display only). */
function SrCell({ p, price, up }: { p?: number; price: number; up: boolean }) {
  if (p == null) return <span className="text-dim">{up ? "▲ none above" : "▼ none below"}</span>;
  return (
    <span className="tnum font-mono" title="Swing high/low fallback: display only, not a 3-touch zone, never used for signals">
      <span className={up ? "text-bear" : "text-bull"}>{up ? "▲" : "▼"}</span>{" "}
      <span className="text-txt">{fmtPrice(p)}</span> <span className="text-sub">SR</span>{" "}
      <span className="text-gold">${Math.abs(up ? p - price : price - p).toFixed(1)}</span>
    </span>
  );
}

function Row({ label, pair, price, srAbove, srBelow }: { label: string; pair: Pair; price: number; srAbove?: number; srBelow?: number }) {
  return (
    <div className="grid grid-cols-[2.5rem_1fr_1fr] items-center gap-x-3 text-[11px] leading-5">
      <span className="font-semibold text-sub">{label}</span>
      {pair.inside ? (
        <span className="col-span-2 tnum font-mono text-gold">
          price inside {pair.inside.tfs.map((t) => TF_LABEL[t] ?? t).join("+")} zone {fmtPrice(pair.inside.bottom)}–{fmtPrice(pair.inside.top)}
        </span>
      ) : (
        <>
          {pair.above || srAbove == null ? <Cell r={pair.above} price={price} up /> : <SrCell p={srAbove} price={price} up />}
          {pair.below || srBelow == null ? <Cell r={pair.below} price={price} up={false} /> : <SrCell p={srBelow} price={price} up={false} />}
        </>
      )}
    </div>
  );
}

/** The compact strip's trade-status text: the live verdict + the daily limit (multi-signal by default; "N trade/day" only when a cap is configured). */
export function stripStatus(live: LiveSignal[] | undefined): string {
  const s = liveSignal(live);
  const cap = s?.daily_cap ?? 0;
  const head = s ? liveHeadline(s) : "No live signal";
  if (/trade\/day|daily cap/i.test(head)) return head;            // e.g. "NO TRADE · 1 trade/day used" already says it: once
  return `${head} · ${capLabel(cap)}`;
}

/** v5.25: ONE compact status strip (price · trade status · nearest levels). The per-timeframe ladder, your marked levels
 *  and the legend sit behind "Details". Timeframe toggles stay in the toolbar directly below. */
export function ZoneLadder({ zones, marked, price, sel, sr, live, defaultOpen = false }: { zones: Zone[] | undefined; marked: MarkedLike[]; price: number | undefined; sel?: readonly string[]; sr?: SrLevel[]; live?: LiveSignal[]; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  if (price == null || !isFinite(price)) {
    return <div className="border-b border-line bg-ink-900 px-4 py-2 text-[11px] text-dim">Waiting for a live price…</div>;
  }
  const { rows, sentence } = ladderRows(zones ?? [], marked, price, sel, sr);
  return (
    <section className="border-b border-line bg-ink-900 px-4 py-1.5" aria-label="Status strip" data-status-strip>
      <div className="flex flex-wrap items-baseline gap-x-3 text-[11px]">
        <span className="tnum font-mono text-[13px] font-semibold text-txt">{fmtPrice(price)}</span>
        <span className="font-semibold text-sub" data-strip-status>{stripStatus(live)}</span>
        <span className="text-gold">{sentence}</span>
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="ml-auto text-dim underline decoration-dotted">
          {open ? "▾ Hide details" : `▸ Details${marked.length ? ` · ${marked.length} marked` : ""}`}
        </button>
      </div>
      {open && (
        <div data-strip-details className="mt-1">
          <div className="grid gap-x-6 gap-y-0 md:grid-cols-2 xl:grid-cols-3">
            {rows.map((r) => <Row key={r.label} label={r.label} pair={r.pair} price={price} srAbove={r.srAbove} srBelow={r.srBelow} />)}
          </div>
          {marked.length > 0 && (
            <div className="mt-1 flex flex-wrap items-baseline gap-x-3 text-[11px]" aria-label="Your marked levels">
              <span className="font-semibold uppercase tracking-wider text-gold">Your marked</span>
              {[...marked].sort((a, b) => Math.abs(a.top - price) - Math.abs(b.top - price)).map((m) => (
                <span key={`${m.tf}-${m.top}-${m.bottom}`} className="tnum font-mono text-gold">
                  {fmtPrice(m.top)} <span className="text-sub">({TF_LABEL[m.tf] ?? m.tf}, ${Math.abs(m.top - price).toFixed(0)} {m.top >= price ? "above" : "below"})</span>
                </span>
              ))}
            </div>
          )}
          <div className="mt-0.5 text-[10px] text-dim">▲ next zone above (nearest resistance) · ▼ previous zone below (nearest support) · 3-touch zones + your marked levels · same area on two timeframes shown once</div>
        </div>
      )}
    </section>
  );
}
