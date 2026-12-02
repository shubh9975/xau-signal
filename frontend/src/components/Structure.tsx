import { useState } from "react";
import { patternWhenText } from "../lib/patternTimes";
import { invalidCount, lifecycleLabel, PATTERN_NAME, patternState, visiblePatterns } from "../lib/patterns";
import { fmtPrice } from "../lib/time";
import { TF_NAME } from "../lib/levelSignals";
import type { Pattern, SignalSnapshot, Zone } from "../lib/types";

const STATE_COLOUR: Record<"FORMING" | "CONFIRMED" | "FALSE", string> = {
  FORMING: "text-gold", CONFIRMED: "text-info", FALSE: "text-bear",
};
const TYPES: Pattern["type"][] = ["DOUBLE_TOP", "DOUBLE_BOTTOM", "HEAD_SHOULDERS", "INV_HEAD_SHOULDERS"];

function zoneTxt(z: Zone, price: number) {
  const d = price > z.top ? price - z.top : z.bottom - price;
  return `${fmtPrice(z.bottom)} – ${fmtPrice(z.top)} · ${z.tf} · ${z.touches} touches${z.style === "dashed" ? " (forming)" : ""} · $${d.toFixed(1)} away`;
}

/** Nearest support / resistance and the status of every chart pattern the notes use (P1–P4, RBS/SBR). */
export function StructureCard({ snap, price }: { snap: SignalSnapshot | undefined; price: number | undefined }) {
  const [showInvalid, setShowInvalid] = useState(false);
  if (!snap || price == null) return null;
  const live = snap.zones.filter((z) => z.state !== "RETIRED");
  const sup = live.filter((z) => z.top < price).sort((a, b) => b.top - a.top)[0];
  const res = live.filter((z) => z.bottom > price).sort((a, b) => a.bottom - b.bottom)[0];
  const inside = live.find((z) => z.bottom <= price && price <= z.top);
  const rbs = live.filter((z) => z.flipped && z.role === "SUPPORT");
  const sbr = live.filter((z) => z.flipped && z.role === "RESISTANCE");
  const tfs = [...new Set(snap.zones.map((z) => z.tf))].join(", ");
  return (
    <section className="rounded-xl border border-line bg-ink-900">
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-xs font-medium uppercase tracking-wider text-sub">Structure & patterns</h2>
        <span className="text-[10px] text-dim">{tfs}</span>
      </header>
      <div className="space-y-1.5 px-4 py-3 text-[11px]">
        <div><span className="text-bear">Resistance above </span><span className="tnum text-txt">{res ? zoneTxt(res, price) : "none marked"}</span></div>
        {inside && <div><span className="text-gold">Price inside </span><span className="tnum text-txt">{fmtPrice(inside.bottom)} – {fmtPrice(inside.top)} · {inside.tf}</span></div>}
        <div><span className="text-bull">Support below </span><span className="tnum text-txt">{sup ? zoneTxt(sup, price) : "none: no 3-touch support below price"}</span></div>
        {(snap.pending_levels ?? []).map((lv) => (
          <div key={`${lv.tf}${lv.bottom}${lv.kind}`} className="text-dim">
            Level {lv.bottom.toLocaleString(undefined, { minimumFractionDigits: 2 })}–{lv.top.toLocaleString(undefined, { minimumFractionDigits: 2 })} · {lv.tf} · {lv.touches} touches ({lv.kind === "SUPPORT" ? "support" : "resistance"}): <span className="text-gold">waiting for its 3rd touch</span>, not a zone, no setup
          </div>
        ))}
      </div>
      <ul className="divide-y divide-line border-t border-line text-[11px]">
        {TYPES.map((t) => {
          const ps = visiblePatterns(snap.patterns, showInvalid).filter((p) => p.type === t);
          return (
            <li key={t} className="px-4 py-1.5">
              <div className="flex justify-between">
                <span className="text-sub">{PATTERN_NAME[t]}</span>
                {!ps.length && <span className="text-dim">not forming</span>}
              </div>
              {ps.map((p: Pattern) => {
                const lc = lifecycleLabel(p);
                return (
                  <div key={`${p.tf}${p.status}`} className="tnum flex flex-col gap-0.5 py-0.5">
                    <div className="flex justify-between gap-2">
                      <span className={STATE_COLOUR[lc]}>
                        {TF_NAME[p.tf] ?? p.tf} · {lc}{lc === "CONFIRMED" ? ": see Signal Alerts" : ""}
                      </span>
                      <span className="shrink-0 text-dim">neck {fmtPrice(p.neckline)}{p.at_zone ? " · at zone" : ""}</span>
                    </div>
                    <div className="text-dim">{patternState(p)}</div>
                    <div data-pattern-when className="text-dim">{patternWhenText({ tf: p.tf, stage: p.status, swing_ts: p.pivot_ts, break_ts: p.break_ts })}</div>
                  </div>
                );
              })}
            </li>
          );
        })}
        {([["RBS (resistance → support)", rbs], ["SBR (support → resistance)", sbr]] as [string, Zone[]][]).map(([label, zs]) => (
          <li key={label} className="px-4 py-1.5">
            <div className="flex justify-between">
              <span className="text-sub">{label}</span>
              {!zs.length && <span className="text-dim">none</span>}
            </div>
            {zs.slice(0, 3).map((z) => (
              <div key={z.id} className="tnum flex justify-between gap-2">
                <span className={z.state === "RETESTED" ? "text-bull" : "text-gold"}>
                  {z.tf} {fmtPrice(z.bottom)} – {fmtPrice(z.top)}
                </span>
                <span className="shrink-0 text-dim">{z.state === "RETESTED" ? "being retested" : "broken: wait for retest"}</span>
              </div>
            ))}
          </li>
        ))}
      </ul>
      {(invalidCount(snap.patterns) > 0 || showInvalid) && (
        <button type="button" data-show-invalid onClick={() => setShowInvalid((v) => !v)} className="m-3 text-[11px] text-dim underline decoration-dotted">
          {showInvalid ? "Hide invalid patterns" : `Show invalid (${invalidCount(snap.patterns)})`}
        </button>
      )}
    </section>
  );
}
