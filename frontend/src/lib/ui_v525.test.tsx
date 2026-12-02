import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Collapsible, toggleOpen } from "../components/Collapsible";
import { Header } from "../components/Header";
import { LiveSignalView } from "../components/LiveSignal";
import { PatternPopup, popupPatterns, PatternLines } from "../components/PatternPopup";
import { SweepTag } from "../components/Sweeps";
import { ZoneSignalsCard } from "../components/ZoneSignals";
import { stripStatus, ZoneLadder } from "../components/ZoneLadder";
import { invalidCount, visiblePatterns } from "./patterns";
import { sweepWatch } from "./sweeps";
import type { LadderRow, LevelSignal, LiveSignal, Pattern, Sweep } from "./types";

const pat = (type: string, tf: string, status: string, note?: string) => ({ type, tf, status, neckline: 3600, note, direction: "SELL" }) as unknown as Pattern;
const PATS = [pat("DOUBLE_TOP", "M15", "FORMING"), pat("HEAD_SHOULDERS", "H1", "CONFIRMED"), pat("DOUBLE_BOTTOM", "M5", "FALSE", "price broke the structure")];

const row = (tf: string, over: Partial<LadderRow> = {}): LadderRow => ({
  tf, status: "PIN", side: "SELL", upper_pct: 72, body_pct: 18, lower_pct: 10, ...over }) as unknown as LadderRow;
const LIVE: LiveSignal = {
  id: "l1", area_id: "a", zone_top: 3640, zone_bottom: 3631, zone_tf: "H1", source: "ZONE", members: [], first_touch_ts: 1, last_touch_ts: 2,
  at_zone_now: true, ladder: [row("M5"), row("M15"), row("H1", { status: "WAITING", side: null })], conflict: false, state: "CONFIRMED",
  side: "SELL", confidence: 70, conf_label: "HIGH", tf: "M15", ts: 900, tradeable: true, counts: true, daily_cap: 1,
  entry: 3629, sl: 3643, tp1: 3600, tp2: 3580, rr1: 2.1, rr2: 3, trigger_type: "Pin-Candle",
} as unknown as LiveSignal;
const SW = (o: Partial<Sweep> = {}): Sweep => ({
  id: "sweep-bearish-M15-1", kind: "liquidity_sweep", type: "bearish", tf: "M15", bias: "SELL", side_liquidity: "buy-side (swing high)",
  level: 3633, pivot_ts: 1, sweep_ts: 900, confirm_ts: 900, confirm_close_ts: 1800, extreme: 3635, penetration: 2, penetration_atr: 0.4,
  tolerance: 2.5, bars_to_confirm: 1, age_bars: 0, expires_in_bars: 24, status: "active", role: "context", counts: false, creates_trade: false,
  zone_id: null, zone_tf: null, zone_top: null, zone_bottom: null, marked_level: null, confluence: false, note: "", ...o });

describe("invalid patterns are hidden by default, never deleted", () => {
  it("only FORMING and CONFIRMED show; the toggle brings FALSE back", () => {
    expect(visiblePatterns(PATS).map((p) => p.status)).toEqual(["FORMING", "CONFIRMED"]);
    expect(visiblePatterns(PATS, true).map((p) => p.status)).toEqual(["FORMING", "CONFIRMED", "FALSE"]);
    expect(invalidCount(PATS)).toBe(1);
    expect(popupPatterns(PATS).some((p) => p.status === "FALSE")).toBe(false);
    expect(popupPatterns(PATS, 3, true).some((p) => p.status === "FALSE")).toBe(true);
    expect(PATS).toHaveLength(3);                                           // nothing was deleted
  });
  it("the dock shows no invalidated line by default but offers 'Show invalid (1)'", () => {
    const html = renderToStaticMarkup(<PatternPopup patterns={PATS} live={[LIVE]} defaultOpen />);
    expect(html).not.toContain("Invalidated");
    expect(html).not.toContain("price broke the structure");
    expect(html).toContain("Show invalid (1)");
    expect(renderToStaticMarkup(<PatternLines pats={visiblePatterns(PATS, true)} />)).toContain("price broke the structure");
  });
});

describe("Details sections expand without truncation", () => {
  it("closed: the verdict is shown, the per-timeframe lines are not; open: full lines, no truncate class, no ellipsis", () => {
    const closed = renderToStaticMarkup(<LiveSignalView s={LIVE} />);
    expect(closed).toContain("Details");
    expect(closed).not.toContain("wick↑72%");
    const open = renderToStaticMarkup(<LiveSignalView s={LIVE} defaultDetailsOpen />);
    expect(open).toContain("wick↑72% body 18% wick↓10%");
    expect(open).not.toContain("truncate");
    expect(open).not.toContain("…");
  });
  it("a NO TRADE reason moves into Details, the headline stays primary", () => {
    const nt = { ...LIVE, counts: false } as LiveSignal;
    expect(renderToStaticMarkup(<LiveSignalView s={nt} />)).toContain("NO TRADE");
    const html = renderToStaticMarkup(<LiveSignalView s={nt} defaultDetailsOpen />);
    expect(html).toContain("data-details");
  });
});

describe("collapsible panels", () => {
  it("toggle is a pure flip; closed panels render no children, open panels do", () => {
    expect(toggleOpen(true)).toBe(false);
    expect(toggleOpen(false)).toBe(true);
    const closed = renderToStaticMarkup(<Collapsible panel title="News"><p>BODY</p></Collapsible>);
    expect(closed).toContain('aria-expanded="false"');
    expect(closed).not.toContain("BODY");
    const open = renderToStaticMarkup(<Collapsible panel defaultOpen title="News"><p>BODY</p></Collapsible>);
    expect(open).toContain('aria-expanded="true"');
    expect(open).toContain("BODY");
  });
});

describe("compact status strip and docked overlay", () => {
  it("one strip: price + verdict + 1 trade/day; ladder detail only behind the toggle", () => {
    expect(stripStatus([LIVE])).toContain("1 trade/day");
    expect(stripStatus(undefined)).toBe("No live signal · multi-signal · quality-gated");   // v5.25.9: no cap by default
    const collapsed = renderToStaticMarkup(<ZoneLadder zones={[]} marked={[{ tf: "H1", top: 3500, bottom: 3500, label: "marked" }]} price={3608.95} live={[LIVE]} />);
    expect(collapsed).toContain("3,608.95");
    expect(collapsed).toContain("1 trade/day");
    expect(collapsed).not.toContain("Price is running");
    expect(collapsed).not.toContain("Your marked");
    expect(renderToStaticMarkup(<ZoneLadder zones={[]} marked={[{ tf: "H1", top: 3500, bottom: 3500, label: "marked" }]} price={3608.95} defaultOpen />)).toContain("Your marked");
  });
  it("the status overlay is docked in the flow: no absolute / floating positioning over the chart", () => {
    const html = renderToStaticMarkup(<PatternPopup patterns={PATS} live={[LIVE]} defaultOpen />);
    expect(html).toContain("data-dock");
    expect(html).not.toContain("absolute");
    expect(html).not.toContain("pointer-events-none");
  });
});

describe("liquidity sweeps in the signal flow (context only)", () => {
  it("shows a sweep-confirmed badge when a same-TF, same-side sweep led to the live pin", () => {
    const html = renderToStaticMarkup(<SweepTag sweeps={[SW()]} live={[LIVE]} />);
    expect(html).toContain("data-sweep-badge");
    expect(html).toContain("Sweep-confirmed");
    expect(html).toContain("context only");
  });
  it("no badge when the sweep is another timeframe, the other side, or not behind the pin", () => {
    for (const w of [SW({ tf: "H1" }), SW({ bias: "BUY", type: "bullish" }), SW({ sweep_ts: 5000, confirm_ts: 5000 })])
      expect(renderToStaticMarkup(<SweepTag sweeps={[w]} live={[LIVE]} />)).not.toContain("data-sweep-badge");
  });
  it("a sweep at a zone with no signal is a passive watch line, never a trade", () => {
    const w = SW({ confluence: true, zone_id: "z1", zone_tf: "H1", zone_top: 3640, zone_bottom: 3631 });
    const html = renderToStaticMarkup(<SweepTag sweeps={[w]} live={undefined} />);
    expect(html).toContain("data-sweep-watch");
    expect(html).toContain("waiting for a rejection candle");
    expect(sweepWatch([SW()], null)).toEqual([]);                          // a sweep alone (no zone) is not a watch
    expect(html).not.toContain("Entry");
  });
  it("a history pin row carries the sweep badge when sweep_context is present", () => {
    const sig = { id: "x", side: "SELL", source: "ZONE", zone_top: 3640, zone_bottom: 3631, zone_tf: "H1", tf: "M15", ts: 900, close_ts: 1800, h: 1, l: 1,
      kind: "REJECTION_CLOSE", strength: 2, entry: 1, sl: 2, tp1: 3, tp2: 4, rr1: 2, rr2: 3, note: "", counts: false,
      sweep_context: { id: "s", level: 3633, type: "bearish" } } as unknown as LevelSignal;
    const withCtx = renderToStaticMarkup(<ZoneSignalsCard live={undefined} signals={[sig]} showHistory onHistory={() => {}} />);
    expect(withCtx).toContain("data-sweep-badge");
    const { sweep_context: _drop, ...plain } = sig;
    expect(renderToStaticMarkup(<ZoneSignalsCard live={undefined} signals={[plain as LevelSignal]} showHistory onHistory={() => {}} />)).not.toContain("data-sweep-badge");
  });
});

describe("version", () => {
  it("the header shows the backend app_version", () => {
    const feed = { status: "LIVE", app_version: "5.25" } as never;
    const html = renderToStaticMarkup(<Header tick={null} prevMid={null} dayCandle={undefined} feed={feed} conn="open" ctx={undefined} replay={null} />);
    expect(html).toContain("v5.25");
  });
});

import { biasStyle, stateBanner } from "../components/SignalCard";
import { CAP_USED_BANNER, capUsedConfirmed } from "./levelSignals";

describe("v5.25.1 clarity fixes", () => {
  const CAPPED = { ...LIVE, counts: false, tradeable: true } as LiveSignal;
  it("confirmation seen + daily cap used: the banner says so (shadow only) and never 'waiting for a rejection candle'", () => {
    expect(capUsedConfirmed([CAPPED])).toBe(true);
    const b = stateBanner("AT_ZONE_AWAITING_CONFIRMATION", "z1", [CAPPED]);
    expect(b?.text).toBe("Confirmation seen, no trade: daily cap used (shadow only)");
    expect(b?.text).toBe(CAP_USED_BANNER);
    expect(b?.text).not.toMatch(/waiting for a rejection candle/i);
  });
  it("genuinely not confirmed yet (or a COUNTS trade, a risk refusal, a disagreement) keeps the normal waiting banner", () => {
    const waiting = { ...LIVE, state: "WAITING", side: null } as unknown as LiveSignal;
    expect(stateBanner("AT_ZONE_AWAITING_CONFIRMATION", "z1", [waiting])).toBeNull();
    expect(stateBanner("AT_ZONE_AWAITING_CONFIRMATION", "z1", undefined)).toBeNull();
    expect(stateBanner("AT_ZONE_AWAITING_CONFIRMATION", "z1", [LIVE])).toBeNull();                       // it COUNTS: not capped
    expect(capUsedConfirmed([{ ...LIVE, tradeable: false, counts: false } as LiveSignal])).toBe(false);  // risk-refused, not cap
    expect(stateBanner("AT_ZONE_AWAITING_CONFIRMATION", "neck-1", [CAPPED])).toBeNull();                 // neckline flow untouched
  });
  it("near-50% market bias is muted and labelled weak; a real bias keeps the big red / green", () => {
    for (const c of [45, 50, 55]) {
      const w = biasStyle("BEARISH", c);
      expect(w.weak).toBe(true);
      expect(w.tone).toBe("text-sub");
      expect(w.tone).not.toMatch(/bear|bull/);
      expect(w.label).toBe("Weak bearish bias");
      expect(w.size).not.toContain("28px");
    }
    expect(biasStyle("BULLISH", 44).weak).toBe(false);
    expect(biasStyle("BULLISH", 56)).toMatchObject({ weak: false, tone: "text-bull", label: "BULLISH" });
    expect(biasStyle("BEARISH", 72)).toMatchObject({ tone: "text-bear", label: "BEARISH" });
    expect(biasStyle("NEUTRAL", 50).label).toBe("NEUTRAL");
  });
  it("the status strip says '1 trade/day' exactly once", () => {
    const count = (t: string) => (t.match(/1 trade\/day/g) ?? []).length;
    expect(stripStatus([CAPPED])).toBe("NO TRADE · 1 trade/day used");
    expect(count(stripStatus([CAPPED]))).toBe(1);
    expect(count(stripStatus(undefined))).toBe(0);                    // v5.25.9: no cap known = multi-signal wording, not "1 trade/day"
    expect(count(stripStatus([LIVE]))).toBe(1);
    const html = renderToStaticMarkup(<ZoneLadder zones={[]} marked={[]} price={3608.95} live={[CAPPED]} />);
    expect((html.match(/1 trade\/day/g) ?? []).length).toBe(1);
  });
});
