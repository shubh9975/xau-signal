import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { engineMs, fmtR, fmtWin, healthLines, patternConflictBlocks, summaryRows } from "./summary";
import { SignalSummaryView } from "../components/SignalSummary";
import type { PerfBucket, PerfSummary, Performance } from "./api";
import type { FeedStatus, SignalSnapshot } from "./types";

const B = (o: Partial<PerfBucket> = {}): PerfBucket => ({ signals: 0, closed: 0, open: 0, wins: 0, win_rate: null, avg_r: null, total_r: 0, max_dd_r: 0, outcomes: {}, ...o });
const SUM: PerfSummary = { days: 7,
  live: B({ signals: 4, closed: 3, open: 1, wins: 2, win_rate: 66.7, avg_r: 1.667, total_r: 5 }),
  shadow_channel: B({ signals: 3, closed: 2, open: 1, wins: 1, win_rate: 50, avg_r: 1, total_r: 2 }),
  shadow_other: B({ signals: 6, closed: 5, wins: 1, win_rate: 20, avg_r: -0.4, total_r: -2 }) };
const PERF = { summary: SUM, daily_cap: 1 } as unknown as Performance;
const FEED = { status: "LIVE", source: "twelvedata_bars_poll", streaming: false, age_s: 12.4, reconnects: 2, rejected_ticks: 0, message: "", is_mock: false,
  last_tick_ts: 1, app_version: "5.25.7", credits: { used: 120, budget: 800 } } as unknown as FeedStatus;
const SNAP = (o: Partial<SignalSnapshot> = {}): SignalSnapshot => ({ engine_ms: { timeframes: 6.5, mode: 3.25 }, level_signals: [], live_signals: [], channel_signals: [],
  data_status: "LIVE", ...o }) as unknown as SignalSnapshot;

describe("v5.25.7 signal summary rows: live and shadow channel never mixed", () => {
  it("three separate books with their own counts, win rate and avg R", () => {
    const rows = summaryRows(SUM);
    expect(rows.map((r) => r.key)).toEqual(["live", "shadow_channel", "shadow_other"]);
    const [live, ch, oth] = rows;
    expect([live!.signals, live!.closed, live!.winRate, live!.avgR]).toEqual([4, 3, 66.7, 1.667]);
    expect([ch!.signals, ch!.closed, ch!.winRate, ch!.avgR]).toEqual([3, 2, 50, 1]);
    expect([oth!.signals, oth!.closed, oth!.winRate, oth!.avgR]).toEqual([6, 5, 20, -0.4]);
    expect(live!.label).toBe("Live · COUNTS"); expect(ch!.label).toBe("Shadow · channel breakout");
    expect(live!.note).toContain("multi-signal · quality-gated"); expect(summaryRows(SUM, 1)[0]!.note).toContain("1 trade/day");   // v5.25.9: no cap by default
    expect(ch!.note).toContain("never COUNTS");
  });
  it("no data yet: zero rows with dashes, never NaN", () => {
    const rows = summaryRows(undefined);
    expect(rows.every((r) => r.signals === 0 && r.closed === 0 && r.winRate === null && r.avgR === null)).toBe(true);
    expect(fmtWin(null)).toBe("–"); expect(fmtR(null)).toBe("–"); expect(fmtWin(66.7)).toBe("67%"); expect(fmtR(1.667)).toBe("+1.67R"); expect(fmtR(-0.4)).toBe("-0.40R");
  });
});

describe("v5.25.7 health lines", () => {
  it("version, data feed, WebSocket, engine time, pattern-conflict count, credits", () => {
    const sn = SNAP({ level_signals: [{ id: "a", pattern_conflict: "pattern conflict: Double Top" }] as never,
      channel_signals: [{ id: "c1", pattern_conflict: "pattern conflict: Double Top" }, { id: "c2", pattern_conflict: null }] as never });
    const h = Object.fromEntries(healthLines(FEED, "open", sn).map((l) => [l.label, l]));
    expect(h["App version"]!.value).toBe("v5.25.7");
    expect(h["Data feed"]!.value).toBe("LIVE · REST polling · last tick 12s ago"); expect(h["Data feed"]!.tone).toBe("ok");
    expect(h["Browser link (WebSocket)"]!.value).toBe("connected · 2 reconnects"); expect(h["Browser link (WebSocket)"]!.tone).toBe("ok");
    expect(h["Last engine pass"]!.value).toBe("9.8 ms"); expect(h["Last engine pass"]!.tone).toBe("ok");
    expect(h["Pattern-conflict blocks"]!.value).toBe("2 now (1 channel)");
    expect(h["Data credits today"]!.value).toBe("120 / 800");
  });
  it("bad states are flagged: stale feed, offline socket, slow engine pass", () => {
    const h = (feed: FeedStatus | null, conn: Parameters<typeof healthLines>[1], sn: SignalSnapshot) =>
      Object.fromEntries(healthLines(feed, conn, sn).map((l) => [l.label, l]));
    const bad = h({ ...FEED, status: "STALE" } as FeedStatus, "offline", SNAP({ engine_ms: { timeframes: 40, mode: 20 } }));
    expect(bad["Data feed"]!.tone).toBe("bad"); expect(bad["Browser link (WebSocket)"]!.tone).toBe("bad"); expect(bad["Last engine pass"]!.tone).toBe("warn");
    expect(h({ ...FEED, status: "DEGRADED" } as FeedStatus, "reconnecting", SNAP())["Browser link (WebSocket)"]!.tone).toBe("warn");
    const none = h(null, "connecting", SNAP({ engine_ms: {} }));
    expect(none["Last engine pass"]!.value).toBe("–"); expect(none["App version"]!.value).toBe("v?"); expect(none["Data feed"]!.value).toBe("LIVE");
  });
  it("engineMs sums the engine's two timers; pattern-conflict blocks are unique by id across zone / live / channel signals", () => {
    expect(engineMs(SNAP())).toBe(9.8); expect(engineMs(SNAP({ engine_ms: {} }))).toBeNull(); expect(engineMs(undefined)).toBeNull();
    const dup = { id: "x", pattern_conflict: "c" };
    expect(patternConflictBlocks({ level_signals: [dup] as never, live_signals: [dup] as never, channel_signals: [{ id: "y", pattern_conflict: "c" }] as never }))
      .toEqual({ total: 2, channel: 1 });
    expect(patternConflictBlocks(undefined)).toEqual({ total: 0, channel: 0 });
  });
});

describe("v5.25.7 summary panel rendering", () => {
  it("renders Live and Shadow channel as separate rows plus the health list", () => {
    const html = renderToStaticMarkup(<SignalSummaryView data={PERF} feed={FEED} conn="open" snap={SNAP()} />);
    const live = html.slice(html.indexOf('data-book="live"'), html.indexOf('data-book="shadow_channel"'));
    const ch = html.slice(html.indexOf('data-book="shadow_channel"'), html.indexOf('data-book="shadow_other"'));
    expect(live).toContain("Live · COUNTS"); expect(live).toContain("67%"); expect(live).toContain("+1.67R"); expect(live).not.toContain("50%");
    expect(ch).toContain("Shadow · channel breakout"); expect(ch).toContain("50%"); expect(ch).toContain("+1.00R"); expect(ch).not.toContain("67%");
    expect(html).toContain("(1 open)"); expect(html).toContain("shadow results never change the Live win rate");
    expect(html).toContain("v5.25.7"); expect(html).toContain("connected"); expect(html).toContain("9.8 ms");
  });
  it("empty ledger and load error", () => {
    const html = renderToStaticMarkup(<SignalSummaryView data={null} feed={null} conn="connecting" snap={undefined} err="boom" />);
    expect(html).toContain("boom"); expect((html.match(/data-win="true">–</g) ?? []).length).toBe(3); expect(html).not.toContain("NaN");
  });
});
