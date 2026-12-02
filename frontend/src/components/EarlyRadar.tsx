import { money, tfName } from "../lib/channels";
import { earlyRadar, NO_PATTERN_TFS, type EarlyItem } from "../lib/earlyRadar";
import type { Channel, PotentialPatterns, EarlyPatterns, TfPatterns } from "../lib/types";
import { whenText } from "../lib/patternTimes";
import { TfChip } from "./TfChip";

function Item({ i }: { i: EarlyItem }) {
  return (
    <li data-early-item={`${i.tf}-${i.kind}`} data-early-testing={i.testing || undefined} className="break-words">
      <div><span className="font-semibold text-sub">{i.name}</span> <span className={i.direction === "Bullish" || i.direction === "Rising" ? "text-bull" : i.direction === "Mixed" ? "text-dim" : "text-bear"}>{i.direction}</span>
        {" "}<span data-early-stage className="rounded border border-dashed border-line px-1 text-[10px] text-dim">{i.stage}</span> <span className="text-dim">{i.touches}</span></div>
      {i.levels.map((l) => (
        <div key={l.label} className="tnum text-dim">{l.label} {money(l.price)}{l.atrs != null && <> · {l.atrs.toFixed(2)} ATR from price</>}</div>
      ))}
      {i.when && <div data-pattern-when className="tnum text-dim">{whenText(i.when)}</div>}
      {i.note && <div className="text-[10px] text-dim">{i.note}</div>}
    </li>
  );
}

/** Developing structures on every timeframe, independent of the chart timeframe. Structure only, never a trade. */
export function EarlyRadarCard({ channels, patterns, price, potential, radar }: { channels: Channel[] | undefined; patterns: TfPatterns | undefined; price: number | null | undefined; potential?: PotentialPatterns; radar?: EarlyPatterns }) {
  if (!channels && !patterns && !potential && !radar) return <div className="px-3 py-2 text-[11px] text-dim">No radar data from the server yet.</div>;
  return (
    <div className="text-[11px]" data-early-radar>
      <ul>
        {earlyRadar(channels, patterns, price, potential, radar).map((r) => (
          <li key={r.tf} data-early-tf={r.tf} className="flex gap-2 border-t border-line px-3 py-1">
            <TfChip tf={r.tf} />
            {r.items.length ? <ul className="min-w-0 flex-1 space-y-1">{r.items.map((i, k) => <Item key={k} i={i} />)}</ul>
              : <span className="text-dim">none{!radar && NO_PATTERN_TFS.includes(r.tf) ? ` (chart patterns are not detected on ${tfName(r.tf)})` : ""}</span>}
          </li>
        ))}
      </ul>
      <p className="border-t border-line px-3 py-1 text-[10px] text-dim">Structure only, never a trade. Neckline watch = no candle has closed beyond the neckline; "last leg forming" = the pattern's last swing is still in progress and may never complete. Testing peak 2 / bottom 2 = price is back within 0.5 ATR of a confirmed swing while the second one is not confirmed: a scenario, not a pattern yet. There is no 2-touch channel stage: a channel needs 3 touches per line (5m fallback: 2).</p>
    </div>
  );
}
