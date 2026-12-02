import {
  brokenLine, channelShadowSignals, channelSummary, channelView, expiryText, hiddenFooter, lineDistanceText, money, nearestLineAtr, shadowBadgeText, tfName,
} from "../lib/channels";
import type { Channel, ChannelSignal } from "../lib/types";

const STATUS_TEXT: Record<string, string> = { PULLBACK_ENTRY: "PULLBACK ENTRY", BREAKOUT: "BREAKOUT", INSIDE: "INSIDE" };

/** v5.25.8: the channel's origin timeframe, leading each row so timeframes are easy to tell apart. */
const TfChip = ({ tf }: { tf: string }) => (
  <span data-channel-tf={tf} className="tnum w-8 shrink-0 rounded border border-line bg-ink-800 text-center text-[10px] font-semibold text-txt">{tfName(tf)}</span>
);

function ActiveRow({ c, price }: { c: Channel; price: number | null | undefined }) {
  const b = c.breakout;
  const line = brokenLine(c);
  const bull = b?.direction === "BULLISH";
  return (
    <li className="rounded-md border border-line px-2.5 py-1.5" data-channel={c.id} data-status={c.status}>
      <div className="flex items-center gap-2 font-medium text-txt">
        <TfChip tf={c.tf} />
        <span className={bull ? "text-bull" : "text-bear"} aria-hidden>{bull ? "▲" : "▼"}</span>
        <span>{tfName(c.tf)} channel {b ? `${b.direction.toLowerCase()} breakout` : ""}</span>
        <span className="ml-auto rounded bg-ink-800 px-1.5 text-[10px] text-sub" data-channel-status>{STATUS_TEXT[c.status] ?? c.status}</span>
      </div>
      <div className="tnum mt-0.5 text-[11px] text-sub">
        Broken {b?.trendline ?? ""} line {money(line.value_now)}
        {price != null && <> · {lineDistanceText(line.value_now, price)}</>}
        {b && <> · closed {money(b.close)}</>}
      </div>
      <div className="mt-0.5 text-[10px] text-dim">
        {c.status === "PULLBACK_ENTRY"
          ? <span data-channel-expiry>pullback entry fired</span>
          : expiryText(c) && <span data-channel-expiry>{expiryText(c)} for a pullback</span>} · width ${money(c.width)} · {c.touches} touches{c.relaxed && <span data-channel-relaxed> · 5m 2-touch rule</span>}
      </div>
    </li>
  );
}

function InsideRow({ c, price }: { c: Channel; price: number | null | undefined }) {
  const atrs = nearestLineAtr(c, price);
  return (
    <li className="rounded-md border border-dashed border-line px-2.5 py-1.5 text-sub" data-channel={c.id} data-status={c.status}>
      <div className="flex items-center gap-2 font-medium">
        <TfChip tf={c.tf} />
        <span>{tfName(c.tf)} channel</span>
        <span className="ml-auto rounded bg-ink-800 px-1.5 text-[10px] text-dim">INSIDE</span>
      </div>
      <div className="tnum mt-0.5 text-[11px]">
        Upper {money(c.upper.value_now)}{price != null && <> ({lineDistanceText(c.upper.value_now, price)})</>} · Lower {money(c.lower.value_now)}
        {price != null && <> ({lineDistanceText(c.lower.value_now, price)})</>}
      </div>
      <div className="mt-0.5 text-[10px] text-dim">width ${money(c.width)} · {c.upper.touches.length}+{c.lower.touches.length} touches{atrs != null && <span data-channel-atr> · nearest line {atrs.toFixed(2)} ATR away</span>}{c.relaxed && <span data-channel-relaxed> · 5m 2-touch rule</span>}</div>
    </li>
  );
}

/** A channel breakout shadow signal: paper-tracked in the SHADOW book, never COUNTS, never the 1/day slot. */
export function ChannelShadowRow({ s }: { s: ChannelSignal }) {
  const ch = s.channel;
  const bull = ch?.direction === "BULLISH";
  return (
    <li className="rounded-md border border-dashed border-line bg-ink-800/40 px-2.5 py-1.5" data-channel-signal={s.id}>
      <div className="flex flex-wrap items-center gap-2">
        <span data-shadow-badge className="rounded border border-dashed border-line px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-sub">
          {shadowBadgeText(s)}
        </span>
        <span className={`text-[11px] font-medium ${bull ? "text-bull" : "text-bear"}`}>{s.side} · {ch?.direction?.toLowerCase()}</span>
        {s.tradeable === false && <span className="text-[10px] text-dim" data-channel-blocked>not tradeable</span>}
        {s.backfill && <span className="text-[10px] text-dim" data-channel-backfill={s.backfill}>{s.backfill === "pre_invalidation" ? "pre-invalidation" : "pre-expiry"} (backfilled)</span>}
      </div>
      <div className="tnum mt-1 grid grid-cols-2 gap-x-3 text-[11px] text-sub">
        <span>Broken line {ch ? money(ch.line_at_entry) : "-"}</span>
        <span>Entry {money(s.entry)}</span>
        <span>SL {money(s.sl)} (${money(s.risk_usd ?? Math.abs(s.entry - s.sl))})</span>
        <span>TP1 {money(s.tp1)} ({s.rr1}R){s.tp1_projected ? " · projected, no zone" : ""}</span>
        <span>TP2 {money(s.tp2)} (measured move)</span>
        <span>{tfName(s.tf)} confirm</span>
      </div>
      {(s.rr_warning || s.blocked) && <div className="mt-0.5 text-[10px] text-dim">{s.rr_warning || s.blocked}</div>}
      <div className="mt-0.5 text-[10px] text-dim">shadow only · does not use the 1/day COUNTS trade</div>
    </li>
  );
}

/** Status rows only, one per timeframe, including channels the chart or the sections above do not show. */
function TfSummary({ channels, price }: { channels: Channel[]; price: number | null | undefined }) {
  return (
    <div data-channel-summary>
      <div className="mb-1 text-[10px] uppercase tracking-wider text-dim">By timeframe · status</div>
      <table className="tnum w-full text-left text-[11px]">
        <thead className="text-[10px] text-dim">
          <tr><th className="font-normal">TF</th><th className="font-normal">State</th><th className="font-normal">Direction</th>
            <th className="font-normal">Touches</th><th className="text-right font-normal">Nearest line</th></tr>
        </thead>
        <tbody>
          {channelSummary(channels, price).map((r) => (
            <tr key={r.tf} data-summary-tf={r.tf} data-summary-status={r.status ?? "NONE"}
              className={`border-t border-line ${r.status === "INSIDE" || r.status === "BREAKOUT" || r.status === "PULLBACK_ENTRY" ? "text-sub" : "text-dim"}`}>
              <td className="font-semibold">{tfName(r.tf)}</td>
              <td>{r.status ? STATUS_TEXT[r.status] ?? r.status : "none"}</td>
              <td>{r.direction ?? "-"}</td>
              <td>{r.touches ? `${r.touches[0]}+${r.touches[1]}` : "-"}</td>
              <td className="text-right">{r.atrs == null ? "-" : `${r.atrs.toFixed(2)} ATR`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** CHANNELS (5m .. W): active breakout setups first, then the INSIDE channel of each timeframe. Display only. */
export function ChannelsCard({ channels, signals, price, showOnChart = true, onShowOnChart }: {
  channels: Channel[] | undefined; signals: ChannelSignal[] | undefined; price: number | null | undefined;
  showOnChart?: boolean; onShowOnChart?: (on: boolean) => void;
}) {
  const v = channelView(channels, price);
  const shadow = channelShadowSignals(signals);
  const footer = hiddenFooter(v);
  const none = !v.active.length && !v.inside.length && !shadow.length;
  return (
    <section className="space-y-2 px-4 py-3 text-xs" aria-label="Channels" data-channels>
      {onShowOnChart && (
        <label className="flex items-center gap-2 text-[11px] text-sub" data-channel-toggle>
          <input type="checkbox" checked={showOnChart} onChange={(e) => onShowOnChart(e.target.checked)} />
          Show on chart <span className="text-[10px] text-dim">(sloping lines, behind the candles; chart timeframe and higher)</span>
        </label>
      )}
      {shadow.length > 0 && <ul className="space-y-1.5">{shadow.map((s) => <ChannelShadowRow key={s.id} s={s} />)}</ul>}
      {none && <div className="text-dim">No channel to show on any timeframe.</div>}
      {v.active.length > 0 && (
        <div><div className="mb-1 text-[10px] uppercase tracking-wider text-dim">Active setups</div>
          <ul className="space-y-1.5">{v.active.map((c) => <ActiveRow key={c.id} c={c} price={price} />)}</ul></div>
      )}
      {v.inside.length > 0 && (
        <div><div className="mb-1 text-[10px] uppercase tracking-wider text-dim">Price inside a channel</div>
          <ul className="space-y-1.5">{v.inside.map((c) => <InsideRow key={c.id} c={c} price={price} />)}</ul></div>
      )}
      {channels && <TfSummary channels={channels} price={price} />}
      {footer && <div className="text-[10px] text-dim" data-channel-footer>{footer}</div>}
    </section>
  );
}
