import { useEffect } from "react";
import type { ConnState } from "../lib/ws";
import { isAllSel } from "../lib/zoneFilter";
import { TF_LABEL } from "../lib/ladder";import { fmtAgo, fmtPrice, fmtTime } from "../lib/time";
import {
  CHART_TFS, MODE_EXEC_TF, MODE_LABEL, MODES, type CandleRead, type ChartTF, type Context, type FeedStatus,
  type ModeName, type SignalSnapshot, type Zone,
} from "../lib/types";

// ---------------------------------------------------------------- banners
export function Banners({ feed, conn, nextRetryMs, ctx, bootError }: {
  feed: FeedStatus | null; conn: ConnState; nextRetryMs: number | null; ctx: Context | undefined; bootError: string | null;
}) {
  const out: { tone: "bad" | "warn" | "info"; text: string }[] = [];
  if (feed?.status === "NOT_CONFIGURED") return null;          // full-screen stop instead; nothing to reconnect to
  if (feed?.demo_reason) out.push({ tone: "bad", text: `NOT LIVE: ${feed.demo_reason}` });
  if (bootError) out.push({ tone: "bad", text: `${bootError}. Retrying automatically…` });
  if (conn === "unauthorized") out.push({ tone: "warn", text: "Please sign in to receive live signals." });
  else if (conn === "payment_required") out.push({ tone: "warn", text: "Your subscription is not active. Renew to receive live signals." });
  else if (conn === "offline") out.push({ tone: "bad", text: "You are offline. The terminal will reconnect as soon as your connection returns." });
  else if (conn === "reconnecting")
    out.push({ tone: "warn", text: `Live stream interrupted. Reconnecting${nextRetryMs ? ` in ${Math.ceil(nextRetryMs / 1000)}s` : "…"}` });
  const cr = feed?.credits;
  if (cr && cr.budget > 0 && cr.used >= cr.budget)
    out.push({ tone: "bad", text: `Twelve Data daily budget used up (${cr.used}/${cr.budget}). No new prices until 05:30 IST (00:00 UTC); new entries are blocked and the chart is not current.` });
  else if (cr && cr.budget > 0 && cr.used >= 0.8 * cr.budget)
    out.push({ tone: "warn", text: `Twelve Data budget: ${cr.used}/${cr.budget} calls used today. Data stops at ${cr.budget} until 05:30 IST.` });
  if (feed?.status === "STALE")
    out.push({ tone: "bad", text: feed.last_tick_ts == null && feed.message
      ? `${feed.message} No chart is shown until real bars arrive.`
      : `No live price (last tick ${fmtAgo(feed.last_tick_ts)}). Setups are paused until the feed recovers.` });
  else if (feed?.status === "DEGRADED") out.push({ tone: "warn", text: feed.message || "Price feed degraded." });
  if (feed?.signals_blocked && feed.status !== "STALE" && feed.status !== "MARKET_CLOSED")
    out.push({ tone: "warn", text: `New signals blocked: ${feed.signals_blocked}` });
  else if (feed?.status === "MARKET_CLOSED") out.push({ tone: "info", text: "Gold market is closed. Showing the last session's analysis." });
  if (ctx && !ctx.news_source)
    out.push({ tone: "warn", text: "News embargo OFF: no news API key set (NEWS_PROVIDER + key in backend/.env). Entries are NOT paused around CPI/NFP/FOMC." });
  const nr = ctx?.news_risk;
  if (nr && nr.level !== "NONE" && nr.event) {
    const when = nr.in_minutes == null ? "" : nr.in_minutes >= 0 ? ` in ${nr.in_minutes} min` : ` ${-nr.in_minutes} min ago`;
    out.push({
      tone: nr.level === "HIGH" ? "bad" : "warn",
      text: `${nr.level === "HIGH" ? "High" : "Medium"}-impact USD news: ${nr.event}${when}. Gold volatility can spike.${nr.entries_blocked ? " New entries are paused." : ""}`,
    });
  }
  if (!out.length) return null;
  const tone = { bad: "border-bear/40 bg-bear/10 text-[#ffb4b2]", warn: "border-gold/40 bg-gold/10 text-gold", info: "border-line-strong bg-ink-850 text-sub" };
  return (
    <div className="space-y-px" role="status">
      {out.map((b, i) => (
        <div key={i} className={`border-b px-4 py-1.5 text-xs ${tone[b.tone]}`}>{b.text}</div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- toolbar
export function Toolbar({ mode, tf, onMode, onTf, sel, onAll, view, onView, loading }: {
  mode: ModeName; tf: ChartTF; onMode: (m: ModeName) => void; onTf: (t: ChartTF) => void;
  sel: ChartTF[]; onAll: () => void;     // multi-select timeframe filter (chart zones + ladder); onTf toggles one
  view: "engine" | "tv"; onView: (v: "engine" | "tv") => void; loading: Partial<Record<ChartTF, string>>;
}) {
  // keyboard: 1–7 = timeframes, s/i/w = modes
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement)?.tagName === "INPUT") return;
      const n = Number(e.key);
      if (n >= 1 && n <= CHART_TFS.length) onTf(CHART_TFS[n - 1]!);
      else if (e.key === "s") onMode("scalp");
      else if (e.key === "i") onMode("intraday");
      else if (e.key === "w") onMode("swing");
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onMode, onTf]);

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-ink-950 px-4 py-2">
      <div role="tablist" aria-label="Signal mode" className="flex rounded-lg border border-line bg-ink-900 p-0.5">
        {MODES.map((m) => (
          <button key={m} role="tab" aria-selected={m === mode} type="button" onClick={() => onMode(m)}
            className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${m === mode ? "bg-ink-800 text-txt shadow-sm" : "text-sub hover:text-txt"}`}>
            {MODE_LABEL[m]} <span className="text-dim">{MODE_EXEC_TF[m]}</span>
          </button>
        ))}
      </div>
      <span className="-mr-2 text-[10px] font-semibold uppercase tracking-wider text-sub">Zones</span>
      <div role="tablist" aria-label="Zone timeframes" className="flex rounded-lg border border-line bg-ink-900 p-0.5">
        <button role="tab" aria-selected={isAllSel(sel)} type="button" onClick={onAll}
          title="All: select every timeframe. Timeframe buttons are toggles: pick one or several (at least one stays selected)"
          className={`rounded-md px-2.5 py-1 font-mono text-xs transition-colors ${isAllSel(sel) ? "bg-gold/15 text-gold" : "text-sub hover:text-txt"}`}>
          All
        </button>
        {CHART_TFS.map((t, i) => (
          <button key={t} role="tab" aria-selected={!isAllSel(sel) && sel.includes(t)} type="button" onClick={() => onTf(t)} title={`${t} (key ${i + 1})`}
            className={`relative rounded-md px-2.5 py-1 font-mono text-xs transition-colors ${sel.includes(t) ? (isAllSel(sel) ? "bg-ink-800 text-txt" : "bg-gold/15 text-gold") : "text-sub hover:text-txt"} ${t === tf ? "underline decoration-dotted underline-offset-4" : ""}`}>
            {t === "D1" ? "D" : t === "W1" ? "W" : t.replace("M", "").replace("H", "") + (t.startsWith("H") ? "h" : "m")}
            {loading[t] === "loading" && t === tf && <span className="absolute right-0.5 top-0.5 h-1 w-1 rounded-full bg-gold pulse-dot" />}
          </button>
        ))}
      </div>
      <span className="tnum font-mono text-[11px] text-sub" title="Candles = the timeframe of the candles on the chart. Zones = which timeframes' zones are drawn (the nearest zone above and below price is always drawn).">
        Candles <span className="text-txt">{TF_LABEL[tf] ?? tf}</span> · Zones{" "}
        <span className="text-gold">{isAllSel(sel) ? "All" : sel.map((t) => TF_LABEL[t] ?? t).join("+")}</span>
      </span>
      <div className="ml-auto flex rounded-lg border border-line bg-ink-900 p-0.5 text-xs">
        {(["engine", "tv"] as const).map((v) => (
          <button key={v} type="button" onClick={() => onView(v)}
            className={`rounded-md px-2.5 py-1 ${view === v ? "bg-gold/15 text-gold" : "text-sub hover:text-txt"}`}
            title={v === "tv" ? "TradingView OANDA:XAUUSD live chart: WATCHING ONLY. The app cannot read it; signals come from Twelve Data closed 5m bars." : "Your zones on the engine's candles (Twelve Data)"}>
            {v === "engine" ? "Zone chart" : "TradingView · watch only"}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- zone list
const STATE_TXT: Record<Zone["state"], string> = { FORMING: "forming", VALID: "valid", BROKEN: "broken", RETESTED: "retested", RETIRED: "retired" };

export function ZoneList({ snap, price }: { snap: SignalSnapshot | undefined; price: number | undefined }) {
  if (!snap) return null;
  const zones = [...snap.zones].sort((a, b) => b.mid - a.mid);
  return (
    <section className="rounded-xl border border-line bg-ink-900">
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-xs font-medium uppercase tracking-wider text-sub">Zones</h2>
        <span className="text-[10px] text-dim">{zones.length} marked · dashed = forming</span>
      </header>
      <ul className="scroll-thin max-h-72 divide-y divide-line overflow-y-auto">
        {zones.map((z) => {
          const sel = z.id === snap.refined_zone_id;
          const col = z.state === "BROKEN" ? "#788296" : z.role === "SUPPORT" ? "#26a69a" : z.role === "RESISTANCE" ? "#ef5350" : "#e8b84a";
          const dist = price != null ? (price > z.top ? price - z.top : price < z.bottom ? z.bottom - price : 0) : null;
          return (
            <li key={z.id} className={`flex items-center gap-3 px-4 py-2 text-xs ${sel ? "bg-gold/5" : ""}`}>
              <span className="h-6 w-1.5 shrink-0 rounded-sm" style={{
                background: z.style === "dashed" ? "transparent" : col,
                border: `1.5px ${z.state === "BROKEN" ? "dotted" : z.style === "dashed" ? "dashed" : "solid"} ${col}`,
              }} />
              <div className="min-w-0 flex-1">
                <div className="tnum font-mono text-[12px] text-txt">{fmtPrice(z.bottom)} – {fmtPrice(z.top)}</div>
                <div className="text-[10px] text-dim">
                  {z.tf} · {z.role === "IN_ZONE" ? "price inside" : z.role.toLowerCase()} · {z.touches} touches{z.pokes ? ` · ${z.pokes} poke` : ""} · {STATE_TXT[z.state]}
                  {z.nest_depth > 1 ? ` · ${z.nest_depth} shells` : ""}
                </div>
              </div>
              <div className="text-right">
                <div className="tnum text-[11px] text-sub">{dist == null ? "" : dist === 0 ? "in zone" : `$${dist.toFixed(1)}`}</div>
                <div className="h-1 w-12 overflow-hidden rounded bg-ink-800" title={`strength ${z.strength}`}>
                  <div className="h-full rounded" style={{ width: `${z.strength}%`, background: col }} />
                </div>
              </div>
            </li>
          );
        })}
        {!zones.length && <li className="px-4 py-3 text-xs text-sub">No zones near price yet.</li>}
      </ul>
    </section>
  );
}

// ---------------------------------------------------------------- candle read + news
export function CandleReadCard({ read }: { read: CandleRead | null | undefined }) {
  if (!read) return null;
  return (
    <section className="rounded-xl border border-line bg-ink-900 px-4 py-3" title="PDF rule C3: lower wick + green body = buyers, upper wick + red body = sellers">
      <div className="mb-2 flex items-center justify-between text-xs">
        <span className="font-medium uppercase tracking-wider text-sub">Last {read.tf} candle</span>
        <span className={read.control === "BUY" ? "text-bull" : read.control === "SELL" ? "text-bear" : "text-sub"}>
          {read.control === "NEUTRAL" ? "neutral" : `${read.control === "BUY" ? "buyers" : "sellers"} in control`}
        </span>
      </div>
      <div className="flex h-2 overflow-hidden rounded-full bg-ink-800">
        <div className="bg-bull" style={{ width: `${read.buy_pct}%` }} />
        <div className="bg-bear" style={{ width: `${read.sell_pct}%` }} />
      </div>
      <div className="tnum mt-1.5 flex justify-between text-[11px]">
        <span className="text-bull">{read.buy_pct.toFixed(0)}% buyers</span>
        <span className="text-dim">wick {read.upper_pct.toFixed(0)} / body {read.body_pct.toFixed(0)} / wick {read.lower_pct.toFixed(0)}</span>
        <span className="text-bear">{read.sell_pct.toFixed(0)}% sellers</span>
      </div>
    </section>
  );
}

export function NewsCard({ ctx }: { ctx: Context | undefined }) {
  if (!ctx) return null;
  return (
    <section className="rounded-xl border border-line bg-ink-900">
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <h2 className="text-xs font-medium uppercase tracking-wider text-sub">USD news</h2>
        <span className="text-[10px] text-dim">{ctx.news_source ? `via ${ctx.news_source.toUpperCase()}` : "calendar not connected"}</span>
      </header>
      <ul className="divide-y divide-line">
        {ctx.upcoming.slice(0, 5).map((e) => (
          <li key={`${e.ts}-${e.title}`} className="flex items-center gap-3 px-4 py-2 text-xs">
            <span className={`rounded px-1.5 py-px text-[9px] font-bold ${e.impact === "HIGH" ? "bg-bear/20 text-bear" : "bg-gold/15 text-gold"}`}>{e.impact}</span>
            <span className="min-w-0 flex-1 truncate text-txt">{e.title}</span>
            <span className="tnum shrink-0 text-dim">{fmtTime(e.ts, true)}</span>
          </li>
        ))}
        {!ctx.upcoming.length && <li className="px-4 py-3 text-xs text-sub">No high or medium-impact USD events in the next week.</li>}
      </ul>
    </section>
  );
}

export function Footer({ text }: { text: string | undefined }) {
  return (
    <footer className="border-t border-line bg-ink-950 px-4 py-3 text-center text-[11px] leading-relaxed text-dim">
      {text ?? "Algorithmic market analysis for educational purposes only. Not financial advice. Trading gold carries a high risk of loss."}
      <span className="mx-1">·</span>Charts by <a className="underline hover:text-sub" href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView</a>
    </footer>
  );
}
