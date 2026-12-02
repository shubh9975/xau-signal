import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import appSrc from "../App.tsx?raw";
import casesRaw from "../../../backend/tests/fixtures/live_verdict_cases.json?raw";
import { liveHeadline, liveVerdict } from "./levelSignals";
import { earlyText, radarBadge, tradeText, zoneBreakText } from "./radar";
import { StatusStrip, TfRadarCard } from "../components/TfRadar";
import type { LiveSignal, RadarRow, TfRadar } from "./types";

const TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"];
const LABEL = ["5m", "15m", "30m", "1h", "4h", "D", "W"];
const CH: RadarRow["channel"] = { state: "NONE", direction: null, line: null, distance: null, at_line: false, upper: null, lower: null,
  bars_since_breakout: null, expiry_bars_left: null, signal: null };
const ROW = (tf: string, o: Partial<RadarRow> = {}): RadarRow => ({ tf, signal: { run: true, state: "NO_READ", side: null, reason: "no live read", detail: null, next_close: null, last: null },
  patterns: { run: true, rows: [] }, channel: CH, broken_zone: null, ...o });
const WHY = "pattern conflict: Double Top H1 confirmed, neckline 3,640.00";
const RADAR: TfRadar = {
  trade: { state: "NO_TRADE", tf: "M5", side: "BUY", reason: "NO TRADE · pattern conflict", detail: WHY, waiting_for: null, waiting_until: null },
  early: [{ tf: "M5", kind: "breakout", what: "channel breakout", direction: "UP" }, { tf: "M15", kind: "pullback", what: "channel pullback (shadow only)", direction: "DOWN" }],
  rows: TFS.map((tf) => ROW(tf)),
};

describe("v5.25.8 live card and radar agree on the verdict", () => {
  const cases = JSON.parse(casesRaw) as { name: string; signal: LiveSignal; verdict: string }[];
  it.each(cases.map((c) => [c.name, c] as const))("%s", (_n, c) => {
    expect(liveVerdict(c.signal)).toBe(c.verdict);
    if (c.name === "pattern conflict beats extra") expect(liveHeadline(c.signal)).toBe("NO TRADE · pattern conflict");
  });
});

describe("v5.25.8 live status header", () => {
  it("keeps why-no-trade apart from the early-watch moves", () => {
    const html = renderToStaticMarkup(<StatusStrip radar={RADAR} />);
    const trade = html.slice(html.indexOf("data-trade-status"), html.indexOf("data-early-watch"));
    const early = html.slice(html.indexOf("data-early-watch"));
    expect(trade).toContain("5m BUY · NO TRADE · pattern conflict"); expect(trade).toContain("Double Top H1");
    expect(trade).not.toContain("channel breakout");
    expect(early).toContain("not a trade"); expect(early).toContain("5m channel breakout ↑"); expect(early).toContain("15m channel pullback (shadow only) ↓");
    expect(early).not.toContain("pattern conflict");
  });
  it("waiting, quiet, data block and old server", () => {
    const waiting = { trade: { ...RADAR.trade!, state: "WAITING" as const, tf: null, side: null, detail: null, waiting_for: "M15", waiting_until: null }, early: [] };
    expect(tradeText(waiting)).toBe("Waiting for a rejection candle · 15m close");
    const html = renderToStaticMarkup(<StatusStrip radar={waiting} blocked="data is stale" />);
    expect(html).toContain("No breakout, pullback, retest or forming pattern"); expect(html).toContain("New signals blocked: data is stale");
    expect(renderToStaticMarkup(<StatusStrip radar={undefined} />)).toBe("");
    expect(radarBadge(RADAR)).toBe("2 early"); expect(radarBadge(undefined)).toBe("quiet");
    expect(earlyText({ tf: "D1", kind: "retest", what: "retesting a broken zone", direction: null })).toBe("D retesting a broken zone");
  });
});

describe("v5.25.8 per-timeframe radar rows", () => {
  it("shows 5m .. W with the chart timeframe highlighted", () => {
    const html = renderToStaticMarkup(<TfRadarCard radar={RADAR} chartTf="H4" />);
    for (let i = 0; i < TFS.length; i++) { expect(html).toContain(`data-radar-tf="${TFS[i]}"`); expect(html).toContain(`>${LABEL[i]}<`); }
    expect(html).toMatch(/data-radar-tf="H4" data-selected="true"/); expect(html).not.toContain('data-radar-tf="M1"');
    expect(renderToStaticMarkup(<TfRadarCard radar={{}} />)).toContain("No radar data");
  });
  it("signal block reason, last signal, pattern, channel and broken zone on one timeframe", () => {
    const r = ROW("M5", {
      signal: { run: true, state: "NO_TRADE", side: "BUY", reason: "NO TRADE · pattern conflict", detail: WHY, next_close: null,
        last: { side: "SELL", close_ts: 1, status: "not counted", reason: "1 trade per UTC day already used" } },
      patterns: { run: true, rows: [{ name: "Double Top", bias: "BEARISH", status: "FORMING", neckline: 3690, at_neckline: false, break_ts: null,
        gating_active: false, gating_signals: 0, needs_close: "5m close below 3,689.50" }] },
      channel: { ...CH, state: "BREAKOUT", direction: "BULLISH", line: 3699, distance: 1, at_line: true, expiry_bars_left: 10,
        signal: { side: "BUY", close_ts: 1, tradeable: false, reason: "projected TP1", backfill: null } },
      broken_zone: { direction: "DOWN", bottom: 3590, top: 3600, retested: false, at_now: true, distance: 0, context_only: true },
    });
    const html = renderToStaticMarkup(<TfRadarCard radar={{ rows: [r] }} />);
    for (const t of ["BUY · NO TRADE", WHY, "1 trade per UTC day already used", "Double Top ▼ forming", "needs 5m close below",
      "not tradeable: projected TP1", "never counts", "price retesting now", "context only"]) expect(html).toContain(t);
  });
  it("says not run where the engine does not look, and has no channel state line (the Channels panel owns it)", () => {
    const html = renderToStaticMarkup(<TfRadarCard radar={{ rows: [ROW("W1", { signal: { run: false, state: "NOT_RUN", side: null, reason: "not run: candle signals are read on 5m, 15m, 30m and 1h only", detail: null, next_close: null, last: null }, patterns: { run: false, rows: [] } })] }} />);
    expect(html).toContain("not run: candle signals"); expect(html).toContain("not run on W");
    expect(html).not.toContain('data-line="channel"');
    expect(zoneBreakText({ direction: "UP", bottom: 1, top: 2, retested: true, at_now: false, distance: 5, context_only: false })).toContain("retested · $5.00 away");
  });
  it("is mounted in the app and adds nothing to the chart", () => {
    expect(appSrc).toContain("<TfRadarCard radar={snap?.tf_radar} chartTf={tf} />");
    expect(appSrc).toContain("<StatusStrip radar={snap?.tf_radar} blocked={feed?.signals_blocked} />");
  });
});
