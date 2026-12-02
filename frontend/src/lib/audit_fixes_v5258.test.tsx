import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { healthLines, m1Line } from "./summary";
import { liveVerdict } from "./levelSignals";
import { SignalSummaryView } from "../components/SignalSummary";
import type { FeedStatus, LiveSignal, SignalSnapshot } from "./types";

const FEED = (m1?: Partial<NonNullable<FeedStatus["m1_backfill"]>> | null) => ({ status: "LIVE", streaming: false, age_s: 1, reconnects: 0,
  m1_backfill: m1 === undefined ? undefined : m1 === null ? null : { calls: 0, bars_fetched: 0, last_bars: 0, errors: 0, skipped_low_credits: 0,
    skipped_not_at_zone: 9, last_fetch_ts: null, ...m1 } }) as unknown as FeedStatus;
const SNAP = { generated_at: 10_000, engine_ms: {}, data_status: "LIVE" } as unknown as SignalSnapshot;

describe("audit fix: m1_backfill stats in Signals & health", () => {
  it("no line when the server has no M1 backfill", () => {
    expect(m1Line(FEED(null), 10_000)).toBeNull();
    expect(m1Line(FEED(), 10_000)).toBeNull();
    expect(healthLines(FEED(null), "open", SNAP).some((l) => l.label === "M1 backfill")).toBe(false);
  });
  it("says when nothing was fetched yet, then the fetch count and its age", () => {
    expect(m1Line(FEED({}), 10_000)).toMatchObject({ value: "no fetch yet (only when price is at a zone)", tone: "dim" });
    expect(m1Line(FEED({ calls: 3, bars_fetched: 360, last_bars: 120, last_fetch_ts: 9_400 }), 10_000)!.value)
      .toBe("3 fetches · 360 bars · last 10 min ago (120 bars)");
  });
  it("errors and credit skips are flagged, and the panel renders the line", () => {
    expect(m1Line(FEED({ errors: 2, skipped_low_credits: 5 }), 10_000)).toMatchObject({ tone: "warn" });
    const html = renderToStaticMarkup(<SignalSummaryView data={null} feed={FEED({ errors: 2 })} conn="open" snap={SNAP} />);
    expect(html).toContain("M1 backfill");
    expect(html).toContain("2 errors");
  });
});

describe("audit fix: a marked-levels problem is visible", () => {
  it("shows the server's error, and nothing when the file is fine", () => {
    const html = (markedError: string | null) => renderToStaticMarkup(
      <SignalSummaryView data={null} feed={FEED(null)} conn="open" snap={SNAP} markedError={markedError} />);
    expect(html("marked_levels.json is not valid JSON")).toContain("marked_levels.json is not valid JSON");
    expect(html(null)).not.toContain("Marked levels");
  });
});

describe("audit fix: a live CONFLICT read never looks like a trade", () => {
  it("stays DISAGREE with counts false", () => {
    const s = { state: "CONFLICT", side: "BUY", conflict: true, tradeable: true, counts: false, ladder: [] } as unknown as LiveSignal;
    expect(liveVerdict(s)).toBe("DISAGREE");
  });
});
