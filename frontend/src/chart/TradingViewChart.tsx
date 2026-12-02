import { useEffect, useRef, useState } from "react";
import type { ChartTF } from "../lib/types";

const INTERVAL: Record<string, string> = { M5: "5", M15: "15", M30: "30", H1: "60", H4: "240", D1: "D", W1: "W" };
const LOAD_TIMEOUT_MS = 15000;

/** Free TradingView Advanced Chart widget (OANDA:XAUUSD): live candles for WATCHING ONLY.
 *  TradingView offers no data access: the app cannot read these candles and the signal engine never takes a
 *  price from this widget (it reads Twelve Data closed 5m bars). Nothing here scrapes TradingView. */
export function TradingViewChart({ tf, symbol = "OANDA:XAUUSD" }: { tf: ChartTF; symbol?: string }) {
  const host = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ok" | "failed">("loading");
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    setState("loading");
    el.innerHTML = '<div class="tradingview-widget-container__widget" style="height:100%;width:100%"></div>';
    const s = document.createElement("script");
    s.src = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
    s.type = "text/javascript";
    s.async = true;
    s.onerror = () => setState("failed");
    s.innerHTML = JSON.stringify({
      autosize: true, symbol, interval: INTERVAL[tf] ?? "15",
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "Etc/UTC",
      theme: "dark", style: "1", locale: "en", backgroundColor: "#0b0e14", gridColor: "rgba(42,48,62,0.35)",
      allow_symbol_change: false, hide_side_toolbar: true, hide_top_toolbar: true, hide_legend: true,
      hide_volume: true, studies: [], withdateranges: false, details: false, hotlist: false, calendar: false,
      save_image: false,
      support_host: "https://www.tradingview.com",
    });
    el.appendChild(s);
    // the widget injects an iframe once it loads; none after the timeout (blocked, offline) → say so
    const seen = () => !!el.querySelector("iframe");
    const poll = setInterval(() => { if (seen()) { setState("ok"); clearInterval(poll); } }, 500);
    const timer = setTimeout(() => {
      clearInterval(poll);
      setState(seen() ? "ok" : "failed");
    }, LOAD_TIMEOUT_MS);
    return () => { clearInterval(poll); clearTimeout(timer); el.innerHTML = ""; };
  }, [tf, symbol]);
  return (
    <>
      <div ref={host} className="tradingview-widget-container absolute inset-0" />
      <div className="pointer-events-none absolute left-2 top-2 z-10 rounded-md border border-gold/40 bg-ink-950/85 px-2 py-1 text-[11px] text-gold">
        TradingView {symbol} · WATCHING ONLY · not the signal feed (signals use Twelve Data closed 5m bars)
      </div>
      {state !== "ok" && (
        <div className="absolute inset-0 z-0 flex items-center justify-center p-6 text-center text-sm" role="status">
          {state === "loading" ? (
            <span className="text-dim">Loading the TradingView chart…</span>
          ) : (
            <div className="max-w-md rounded-lg border border-bear/40 bg-bear/10 p-4 text-[#ffb4b2]">
              The TradingView chart could not load (offline, or blocked by an ad/privacy blocker). This does not
              affect signals: they come from Twelve Data. Switch to "Zone chart", or allow s3.tradingview.com and reload.
            </div>
          )}
        </div>
      )}
    </>
  );
}
