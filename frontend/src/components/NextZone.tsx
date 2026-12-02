import { TF_LABEL, type MarkedLike } from "../lib/ladder";
import { fmtPrice } from "../lib/time";
import { ALL_TFS, nextZones } from "../lib/zoneFilter";
import type { Zone } from "../lib/types";

/** Right-panel "Next zone": the nearest zone above and below the LIVE price among the selected timeframes. Read-only. */
function Line({ z, price, up }: { z: Zone | undefined; price: number; up: boolean }) {
  if (!z) return <div className="text-dim">{up ? "Next above: no zone on any timeframe" : "Next below: no zone on any timeframe"}</div>;
  const away = up ? z.bottom - price : price - z.top;
  return (
    <div className="tnum font-mono leading-5">
      <span className={up ? "text-bear" : "text-bull"}>{up ? "▲ Next above" : "▼ Next below"}:</span>{" "}
      <span className="text-txt">{fmtPrice(z.bottom)}–{fmtPrice(z.top)}</span>
      <span className="text-sub"> · {TF_LABEL[z.tf] ?? z.tf} · </span>
      <span className="text-gold">${away.toFixed(0)} away</span>
      <span className="text-sub"> · </span>
      <span className={up ? "text-bear" : "text-bull"}>{up ? "Resistance" : "Support"}</span>
      <span className="text-sub">{up ? " — bearish if price rejects here" : " — bullish if price holds here"}</span>
    </div>
  );
}

export function NextZoneCard({ zones, price, marked }: { zones: Zone[] | undefined; price: number | undefined; marked?: MarkedLike[] }) {
  if (price == null || !isFinite(price)) return null;
  // ALWAYS across all timeframes: the timeframe filter never hides the zone the market is sitting next to
  const { above, below } = nextZones(zones ?? [], ALL_TFS, price);
  const mAbove = (marked ?? []).filter((m) => m.top > price).sort((a, b) => a.top - b.top)[0];
  const mBelow = (marked ?? []).filter((m) => m.top < price).sort((a, b) => b.top - a.top)[0];
  return (
    <section className="rounded-xl border border-line bg-ink-900 p-3 text-[11px]" aria-label="Next zone">
      <h2 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-sub">Next zone <span className="font-normal normal-case text-dim">(all timeframes)</span></h2>
      <Line z={above} price={price} up />
      <Line z={below} price={price} up={false} />
      {(mAbove || mBelow) && (
        <div className="tnum mt-1 font-mono text-gold">
          your marked: {mAbove ? `${fmtPrice(mAbove.top)} ($${(mAbove.top - price).toFixed(0)} above)` : ""}
          {mAbove && mBelow ? " · " : ""}{mBelow ? `${fmtPrice(mBelow.top)} ($${(price - mBelow.top).toFixed(0)} below)` : ""}
        </div>
      )}
    </section>
  );
}
