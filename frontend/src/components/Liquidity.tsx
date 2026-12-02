import { money } from "../lib/channels";
import { breakName, ICT_TFS, ictColour } from "../lib/ict";
import { poolSide } from "../lib/poolMarks";
import { clock } from "../lib/radar";
import type { Bos, Fvg, LiquidityPool } from "../lib/types";
import { TfChip } from "./TfChip";

const arrow = (up: boolean) => (up ? "↑" : "↓");
const when = (ts: number) => `${new Date(ts * 1000).getDate()}/${new Date(ts * 1000).getMonth() + 1} ${clock(ts)}`;

export const poolLine = (p: LiquidityPool): string =>
  `${arrow(p.type === "high")} ${money(p.level)}${poolSide(p) ? ` · ${p.liquidity === "external" ? "External" : "Internal"}` : ""}${p.touches > 1 ? ` · equal ×${p.touches}` : ""} · ${p.status}`;
export const fvgLine = (g: Fvg): string =>
  `${arrow(g.direction === "bullish")} ${g.direction} ${money(g.bottom)}–${money(g.top)} · ${g.status}${g.status === "open" && g.filled_pct > 0 ? ` (${g.filled_pct}% filled)` : ""}`;
export const bosLine = (b: Bos): string => `${breakName(b)} ${arrow(b.direction === "bullish")} ${b.direction} · broke ${money(b.level)} · ${when(b.break_ts)}`;

export const liquidityBadge = (pools?: LiquidityPool[], fvgs?: Fvg[]): string => {
  const p = (pools ?? []).filter((x) => x.status === "RESTING").length;
  const g = (fvgs ?? []).filter((x) => x.status === "open").length;
  return p || g ? `${p} pools · ${g} open FVG` : "none";
};

function Group({ label, rows }: { label: string; rows: { key: string; text: string; dim: boolean }[] }) {
  return (
    <div className="flex gap-1.5" data-liq-group={label}>
      <span className="w-9 shrink-0 text-dim">{label}</span>
      <ul className="tnum min-w-0 flex-1">
        {rows.length ? rows.map((r) => <li key={r.key} className={r.dim ? "text-dim" : "text-sub"}>{r.text}</li>) : <li className="text-dim">none</li>}
      </ul>
    </div>
  );
}

/** v5.25.8 Liquidity panel: pools (External / Internal), Fair Value Gaps and structure breaks (BOS / CHoCH) per timeframe. Context only. */
export function LiquidityCard({ pools, fvgs, bos, chartTf }: { pools?: LiquidityPool[]; fvgs?: Fvg[]; bos?: Bos[]; chartTf?: string }) {
  return (
    <div className="text-[10px]" data-liquidity>
      <p className="px-3 py-1 text-dim">Context only: never a signal, never the 1/day slot. BOS = break with the trend, CHoCH = against it.</p>
      <ul>
        {ICT_TFS.map((tf) => (
          <li key={tf} data-liq-tf={tf} data-selected={tf === chartTf || undefined} className={`border-t border-line px-3 py-1 ${tf === chartTf ? "bg-ink-800" : ""}`}>
            <div className="flex items-center gap-2">
              <span aria-hidden style={{ color: `rgb(${ictColour(tf).join(",")})` }}>■</span>
              <TfChip tf={tf} />
            </div>
            <Group label="pools" rows={(pools ?? []).filter((p) => p.tf === tf).sort((a, b) => b.level - a.level)
              .map((p) => ({ key: p.id, text: poolLine(p), dim: p.status !== "RESTING" }))} />
            <Group label="FVG" rows={(fvgs ?? []).filter((g) => g.tf === tf).sort((a, b) => (a.status === b.status ? b.top - a.top : a.status === "open" ? -1 : 1))
              .map((g) => ({ key: g.id, text: fvgLine(g), dim: g.status !== "open" }))} />
            <Group label="breaks" rows={(bos ?? []).filter((b) => b.tf === tf).sort((a, b) => b.break_ts - a.break_ts)
              .map((b) => ({ key: b.id, text: bosLine(b), dim: false }))} />
          </li>
        ))}
      </ul>
    </div>
  );
}
