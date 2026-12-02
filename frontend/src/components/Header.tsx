import { useEffect, useRef, useState } from "react";
import type { ConnState } from "../lib/ws";
import { fmtAgo, fmtPrice } from "../lib/time";
import type { Candle, Context, FeedStatus, TickMsg } from "../lib/types";

const SESSIONS: { key: "ASIAN" | "LONDON" | "NEW_YORK"; label: string }[] = [
  { key: "ASIAN", label: "Asia" },
  { key: "LONDON", label: "London" },
  { key: "NEW_YORK", label: "New York" },
];

const SRC: Record<string, string> = {
  twelvedata_bars: "5m BARS", twelvedata_ws: "WS", oanda_stream: "STREAM", twelvedata_poll: "REST", mock: "DEMO",
};

/** Seconds since the newest tick, re-rendered every second so the age is always honest. */
function useTickAge(ts: number | null): number | null {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  return ts == null ? null : Math.max(0, now - ts);
}

function ageTxt(s: number): string {
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s ago` : `${Math.floor(s / 3600)}h ago`;
}

function StatusPill({ feed, conn, tickTs }: { feed: FeedStatus | null; conn: ConnState; tickTs: number | null }) {
  const age = useTickAge(tickTs);
  let label: string = feed?.status ?? "STARTING";
  let tone = "text-sub border-line-strong";
  const live = conn === "open" && (label === "LIVE" || label === "DEGRADED");
  if (live && age != null && feed?.poll?.forming) {
    // Basic plan, live candles by REST polling (NOT a WebSocket): one poll ≈ every 150 s. tickTs = when the last
    // poll was received, so this age is the honest age of the forming candle. Server blocks entries past 330 s.
    const ok = age <= 330;
    const tone2 = !ok ? "text-bear border-bear/50 bg-bear/10" : age > 180 ? "text-gold border-gold/50 bg-gold/10" : "text-bull border-bull/50 bg-bull/10";
    return (
      <span className={`tnum inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wider ${tone2}`}
        title={`Twelve Data Basic: REST poll every ~${Math.round(feed.poll.every_s)} s (1 credit each), not a stream. The forming 5m/15m candles are refreshed by each poll. Last poll took ${feed.poll.last_ms != null ? Math.round(feed.poll.last_ms) + " ms" : "—"}.`}>
        <span className="h-1.5 w-1.5 rounded-full bg-current" />
        {`REST POLL · tick ${new Date((tickTs ?? 0) * 1000).toLocaleTimeString()} · ${ageTxt(age)}`}
        {ok ? "" : " · STALE: signals blocked"}
      </span>
    );
  }
  if (live && age != null && feed?.bar_mode) {
    // closed-bar mode: freshness = the newest official 5m bar (next one due ≤ 5 min after the last).
    // tickTs is the bar's final replay tick (close − 1 s); the server blocks new entries past 5 min + 60 s.
    const closeAge = Math.max(0, age - 1);
    const ok = closeAge <= 360;
    return (
      <span className={`tnum inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wider ${
        ok ? "text-bull border-bull/50 bg-bull/10" : "text-bear border-bear/50 bg-bear/10"}`}
        title="Free plan: signals run on Twelve Data's official CLOSED 5m bars, fetched seconds after each close. The forming candle only updates when a bar closes; use the TradingView view to watch live.">
        <span className="h-1.5 w-1.5 rounded-full bg-current" />
        {`5m BARS (REST) · last close ${new Date(((tickTs ?? 0) + 1) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · ${ageTxt(closeAge)}`}
        {ok ? "" : " · STALE: signals blocked"}
      </span>
    );
  }
  if (live && age != null) {
    const src = SRC[feed?.source ?? ""] ?? (feed?.streaming ? "STREAM" : "REST");
    const delayed = !feed?.streaming || age > 30;
    label = `${src} · ${ageTxt(age)}${delayed ? " · DELAYED" : ""}`;
    tone = age <= 10 && feed?.streaming ? "text-bull border-bull/50 bg-bull/10"
      : age <= 60 ? "text-gold border-gold/50 bg-gold/10" : "text-bear border-bear/50 bg-bear/10";
    return (
      <span className={`tnum inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wider ${tone}`}
        title={`${feed?.source} · last tick ${new Date((tickTs ?? 0) * 1000).toLocaleTimeString()}${feed?.streaming ? " · streaming" : " · REST polling: candles update only when a poll arrives"}`}>
        <span className={`h-1.5 w-1.5 rounded-full bg-current ${!delayed ? "pulse-dot" : ""}`} />
        {label}
      </span>
    );
  }
  if (conn === "unauthorized" || conn === "payment_required") {
    label = conn === "unauthorized" ? "SIGN IN" : "SUBSCRIBE";
    tone = "text-gold border-gold/50 bg-gold/10";
  } else if (conn === "offline") {
    label = "OFFLINE";
    tone = "text-bear border-bear/50 bg-bear/10";
  } else if (conn !== "open") {
    label = "RECONNECTING";
    tone = "text-gold border-gold/50 bg-gold/10";
  } else if (label === "LIVE") tone = "text-bull border-bull/50 bg-bull/10";
  else if (label === "DEGRADED") tone = "text-gold border-gold/50 bg-gold/10";
  else if (label === "STALE") tone = "text-bear border-bear/50 bg-bear/10";
  else if (label === "MARKET_CLOSED") {
    label = "MARKET CLOSED";
    tone = "text-sub border-line-strong bg-ink-800";
  }
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wider ${tone}`}
      title={feed ? `${feed.source ?? "—"} · last tick ${fmtAgo(feed.last_tick_ts)}${feed.message ? ` · ${feed.message}` : ""}` : undefined}>
      <span className={`h-1.5 w-1.5 rounded-full bg-current ${label === "LIVE" ? "pulse-dot" : ""}`} />
      {label}
    </span>
  );
}

export function Header({ tick, prevMid, dayCandle, serverPrice, feed, conn, ctx, replay }: {
  tick: TickMsg | null; prevMid: number | null; dayCandle: Candle | undefined;
  serverPrice?: { mid: number; ts?: number | null } | null;
  feed: FeedStatus | null; conn: ConnState; ctx: Context | undefined; replay: string | null;
}) {
  const [flash, setFlash] = useState("");
  const key = useRef(0);
  useEffect(() => {
    if (tick && prevMid != null && tick.mid !== prevMid) {
      key.current++;
      setFlash(tick.mid > prevMid ? "flash-up" : "flash-down");
    }
  }, [tick, prevMid]);
  // live tick → else the engine's own latest price (newest closed 5m bar). Never an old daily candle.
  const mid = tick?.mid ?? (serverPrice?.mid ? serverPrice.mid : undefined);
  // day change only against TODAY's daily candle (UTC day), never yesterday's
  const today = dayCandle && Math.floor(dayCandle.t / 86400) === Math.floor(Date.now() / 86400000) ? dayCandle : undefined;
  const chg = mid != null && today ? mid - today.o : null;
  const pct = chg != null && today ? (chg / today.o) * 100 : null;
  const spread = tick?.bid != null && tick.ask != null ? tick.ask - tick.bid : null;

  return (
    <header className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-ink-950 px-4 py-2.5">
      <div className="flex items-center gap-2">
        <svg viewBox="0 0 32 32" className="h-6 w-6" aria-hidden>
          <rect width="32" height="32" rx="7" fill="#141924" />
          <path d="M7 21h18M9 21l3-9h8l3 9" stroke="#e8b84a" strokeWidth="2.4" fill="none" strokeLinejoin="round" />
        </svg>
        <div className="leading-tight">
          <div className="text-sm font-semibold tracking-tight">XAU/USD</div>
          <div className="text-[10px] text-dim">Signal Terminal <span data-app-version className="font-mono">{feed?.app_version ? `v${feed.app_version}` : ""}</span></div>
        </div>
      </div>

      <div className="flex items-baseline gap-3">
        <span key={key.current} className={`tnum font-mono text-2xl font-semibold ${flash}`} aria-live="polite">
          {fmtPrice(mid)}
        </span>
        {chg != null && pct != null && (
          <span className={`tnum font-mono text-xs ${chg >= 0 ? "text-bull" : "text-bear"}`}>
            {chg >= 0 ? "+" : ""}{chg.toFixed(2)} ({pct >= 0 ? "+" : ""}{pct.toFixed(2)}%)
          </span>
        )}
        {spread != null && <span className="tnum hidden font-mono text-[11px] text-dim sm:inline">spread {spread.toFixed(2)}</span>}
      </div>

      <div className="flex items-center gap-2">
        {replay ? (
          <span className="rounded-full border border-label/60 bg-label/10 px-2 py-0.5 text-[10px] font-semibold tracking-wider text-label"
            title="Static reconstruction of the reference chart for review. Not live data.">REFERENCE REPLAY</span>
        ) : <StatusPill feed={feed} conn={conn} tickTs={Math.max(tick?.rx ?? tick?.ts ?? 0, feed?.last_tick_ts ?? 0) || null} />}
        {!replay && (tick?.rx ?? tick?.ts ?? feed?.last_tick_ts) && (
          <span className="tnum hidden font-mono text-[10px] text-dim md:inline" title="Time of the last price tick (your local time)">
            tick {new Date(((tick?.rx ?? tick?.ts ?? feed?.last_tick_ts) as number) * 1000).toLocaleTimeString()}
          </span>
        )}
        {feed?.is_mock && !replay && (
          <span className="rounded-full border border-info/50 bg-info/10 px-2 py-0.5 text-[10px] font-semibold tracking-wider text-info"
            title={feed.demo_reason ?? "Synthetic market data for testing. Not real prices."}>DEMO DATA · NOT LIVE</span>
        )}
        <span className="font-mono text-[10px] text-dim" title="App build: check this matches the zip you unzipped">
          v{feed?.app_version ?? "?"}
        </span>
      </div>

      <div className="ml-auto flex items-center gap-1.5" aria-label="Trading sessions">
        {SESSIONS.map((s) => {
          const on = ctx?.sessions.includes(s.key);
          return (
            <span key={s.key} className={`rounded-md border px-2 py-0.5 text-[11px] ${on ? "border-gold/50 bg-gold/10 text-gold" : "border-line text-dim"}`}>
              {s.label}
            </span>
          );
        })}
      </div>
    </header>
  );
}
