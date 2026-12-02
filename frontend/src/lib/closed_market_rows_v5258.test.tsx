import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ClosedMarketRows } from "../components/ClosedMarketRows";
import { SignalSummaryView } from "../components/SignalSummary";
import perfSrc from "../components/Performance.tsx?raw";
import type { ClosedMarketReport, PaperTradeView, PerfBucket, Performance } from "./api";

const B = (o: Partial<PerfBucket> = {}): PerfBucket => ({ signals: 0, closed: 0, open: 0, wins: 0, win_rate: null, avg_r: null, total_r: 0, max_dd_r: 0, outcomes: {}, ...o });
const T = (id: string, book: "counts" | "shadow") => ({ id, book, side: "SELL", tf: "M15", trigger_type: "Zone", status: "SL", open: false, opened_ts: 1795307400,
  entry: 3537.33, r: -1 }) as unknown as PaperTradeView;
const REPORT: ClosedMarketReport = { total: 2, counts: B({ signals: 1, closed: 1, win_rate: 0, total_r: -1 }), shadow: B({ signals: 1, closed: 1, win_rate: 0, total_r: -1 }),
  trades: [T("a", "counts"), T("b", "shadow")] };

describe("closed-market rows are shown separately", () => {
  it("lists both books with their own figures and every excluded row", () => {
    const h = renderToStaticMarkup(<ClosedMarketRows report={REPORT} />);
    expect(h).toContain("excluded from all stats above");
    expect(h).toContain("COUNTS book: 1 row · 1 closed · win 0% · total -1.00R");
    expect(h).toContain("Show 2 excluded");
    expect(h.split("data-closed-market-row=").length - 1).toBe(2);
  });
  it("shows nothing when there are none or an older server sends no block", () => {
    expect(renderToStaticMarkup(<ClosedMarketRows report={undefined} />)).toBe("");
    expect(renderToStaticMarkup(<ClosedMarketRows report={{ ...REPORT, total: 0, trades: [] }} />)).toBe("");
  });
  it("is mounted in the Performance panel and noted in Signals & health", () => {
    expect(perfSrc).toContain("<ClosedMarketRows report={data?.closed_market} />");
    const h = renderToStaticMarkup(<SignalSummaryView data={{ closed_market: REPORT } as unknown as Performance} feed={null} conn="open" snap={undefined} />);
    expect(h).toContain("2 closed-market rows (1 COUNTS, 1 shadow) are not in these figures");
  });
});
