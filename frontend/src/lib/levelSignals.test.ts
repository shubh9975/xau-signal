import { describe, expect, it } from "vitest";
import { alertSignals, allSignals, ladderSides, ladderText, liveBlockReason, liveHeadline, liveSignal, liveVerdict, signalStatus, statusShort, statusText, historyDetail, kindText, AT_ZONE_DEF, strengthText, zoneText } from "./levelSignals";
import type { LadderRow, LiveSignal, Pattern } from "./types";
import { placeLabel, POPUP_RESERVE, ringStyle } from "../chart/ZonesPrimitive";
import { popupPatterns } from "../components/PatternPopup";
import type { LevelSignal } from "./types";

const S = (over: Partial<LevelSignal>): LevelSignal => ({
  id: "x", side: "BUY", source: "MARKED", zone_top: 3532.107, zone_bottom: 3532.107, zone_tf: "H1", tf: "H1",
  ts: 1795400000, close_ts: 1795403600, h: 3540, l: 3530, kind: "REJECTION_CLOSE", strength: 4,
  entry: 3539, sl: 3529, tp1: 3560, tp2: 3580, rr1: 2.1, rr2: 4, note: "", counts: true, ...over,
});

describe("zone confirmation signals", () => {
  it("only the signal that counts toward the UTC day's trade is an alert", () => {
    const list = [S({ id: "a" }), S({ id: "b", counts: false })];
    expect(alertSignals(list).map((s) => s.id)).toEqual(["a"]);
    expect(alertSignals(undefined)).toEqual([]);
  });
  it("v5.20: lists EVERY confirmed signal and marks counting / extra / no trade (arrow candle Nov 19 20:00 UTC)", () => {
    const arrow = S({ id: "SELL-H1-arrow", side: "SELL", zone_top: 3672.568, zone_bottom: 3672.568, ts: 1795118400,
      close_ts: 1795122000, entry: 3659.27, sl: 3674.03, tp1: 3657.97, rr1: 0.09, counts: false, tradeable: false,
      blocked: "Next opposing zone gives only 0.1:1 (minimum 2:1, R4). No trade." });
    const counting = S({ id: "BUY-H1-c", ts: 1795147200, close_ts: 1795150800, counts: true, tradeable: true });
    const extra = S({ id: "BUY-M5-e", tf: "M5", strength: 1, ts: 1795150800, close_ts: 1795151100, counts: false, tradeable: true });
    const all = allSignals([arrow, counting, extra]);
    expect(all.map((s) => s.id)).toEqual(["BUY-M5-e", "BUY-H1-c", "SELL-H1-arrow"]);       // newest first, none hidden
    expect(all.map(signalStatus)).toEqual(["EXTRA", "COUNTING", "NO_TRADE"]);
    expect(statusText(arrow)).toContain("NO TRADE");
    expect(statusText(arrow)).toContain("R4");
    expect(statusText(counting)).toContain("COUNTING TRADE");
    expect(statusShort(extra)).toBe("extra");
    expect(zoneText(arrow)).toBe("marked 3672.568");
    expect(signalStatus(S({ tradeable: undefined, counts: true }))).toBe("COUNTING");      // v5.19 payloads still read
  });
  it("v5.22: ring style (v5.25.8 adds a timeframe tag only); no-trade / disagreeing rings are neutral grey and dashed", () => {
    const base = { ts: 1, h: 2, l: 1, side: "BUY" as const };
    expect(ringStyle({ ...base, counts: true, tradeable: true })).toEqual({ width: 3, dash: [], neutral: false });
    expect(ringStyle({ ...base, counts: false, tradeable: false })).toEqual({ width: 2, dash: [4, 3], neutral: true });
    expect(ringStyle({ ...base, counts: true, tradeable: true, active: false })).toEqual({ width: 2, dash: [4, 3], neutral: true });
  });
  it("v5.22: labels avoid candles, other labels and the pop-up corner", () => {
    const W = 800, H = 500;
    const reserve = { x: W - POPUP_RESERVE.w, y: 0, w: POPUP_RESERVE.w, h: POPUP_RESERVE.h };
    const candle = { x: 96, y: 90, w: 8, h: 40 };                            // a wick right where the label wants to go
    const cands = [100, 136, 172].map((x) => ({ x, y: 100, w: 120, h: 15 }));
    expect(placeLabel(cands, [candle, reserve], W, H)?.x).toBe(136);         // stepped right, clear of the wick
    expect(placeLabel([{ x: 600, y: 20, w: 120, h: 15 }], [reserve], W, H)).toBeNull();   // never under the pop-up
    expect(placeLabel([{ x: 750, y: 300, w: 120, h: 15 }], [], W, H)).toBeNull();          // never off the pane
  });
  it("v5.22: 5m SELL vs 1h BUY or a refused stop is NO TRADE, never an active BUY card", () => {
    const row = (o: Partial<LadderRow>): LadderRow => ({ tf: "M5", status: "WAITING", side: null, kind: null, ts: null, next_close: null, ...o });
    const base: LiveSignal = {
      id: "l", area_id: "a", zone_top: 3532.107, zone_bottom: 3532.107, zone_tf: "H1", source: "MARKED", members: [],
      first_touch_ts: 0, last_touch_ts: 0, at_zone_now: true, conflict: true, state: "CONFLICT", side: "BUY",
      confidence: 70, conf_label: "MEDIUM", tradeable: false, blocked: "Stop beyond the rejection wick needs $27.82, above the $17 maximum. Trade skipped.",
      ladder: [row({ tf: "M5", status: "CLOSE", side: "SELL", ts: 1 }), row({ tf: "M15", status: "PIN", side: "BUY", ts: 1 })],
    };
    expect(liveVerdict(base)).toBe("DISAGREE");
    expect(liveHeadline(base)).toBe("NO TRADE · timeframes disagree");
    expect(liveHeadline(base)).not.toMatch(/^BUY/);
    expect(ladderSides(base)).toBe("5m SELL · 15m BUY");
    const agree = { ...base, conflict: false, state: "CONFIRMED" as const, ladder: [row({ tf: "M15", status: "PIN", side: "BUY", ts: 1 })] };
    expect(liveVerdict(agree)).toBe("NO_TRADE");                              // stop > $17: refused by the locked rules
    expect(liveHeadline(agree)).toBe("NO TRADE · risk rules");
    expect(liveVerdict({ ...agree, tradeable: true })).toBe("ACTIVE");
    expect(liveHeadline({ ...agree, tradeable: true })).toBe("BUY · 70% MEDIUM");
  });
  it("v5.23: a second confirmed signal on the same UTC day is NO TRADE (max 1 trade/day), never an active card", () => {
    const row = (o: Partial<LadderRow>): LadderRow => ({ tf: "M5", status: "WAITING", side: null, kind: null, ts: null, next_close: null, ...o });
    const s2: LiveSignal = {
      id: "l2", area_id: "a", zone_top: 3532.107, zone_bottom: 3532.107, zone_tf: "H1", source: "MARKED", members: [],
      first_touch_ts: 0, last_touch_ts: 0, at_zone_now: true, conflict: false, state: "CONFIRMED", side: "SELL",
      confidence: 60, conf_label: "MEDIUM", tradeable: true, counts: false, blocked: null,
      ladder: [row({ tf: "M15", status: "PIN", side: "SELL", ts: 1 })],
    };
    expect(liveVerdict(s2)).toBe("NO_TRADE");
    expect(liveHeadline(s2)).toBe("NO TRADE · 1 trade/day used");
    expect(liveBlockReason(s2)).toMatch(/1 trade per UTC day/);
    expect(liveVerdict({ ...s2, counts: true })).toBe("ACTIVE");
  });
  it("v5.23.3: the pop-up lists each (type, TF) once, at most 3 — a 15m pattern is never hidden behind the same type on another TF", () => {
    const p = (type: string, tf: string) => ({ type, tf, neckline: 1 }) as unknown as Pattern;
    expect(popupPatterns([p("DOUBLE_TOP", "M15"), p("DOUBLE_TOP", "M5"), p("HS", "H1"), p("X", "M5")]).map((x) => x.tf)).toEqual(["M15", "M5", "H1"]);
    expect(popupPatterns([p("DOUBLE_TOP", "M15"), p("DOUBLE_TOP", "M15")]).length).toBe(1);   // exact duplicate still once
  });
  it("v5.22: ONE live signal with the 5m -> 1h ladder in words and wick/body %", () => {
    const row = (o: Partial<LadderRow>): LadderRow => ({ tf: "M5", status: "WAITING", side: null, kind: null, ts: null, next_close: null, ...o });
    const live: LiveSignal = {
      id: "l", area_id: "a", zone_top: 3672.568, zone_bottom: 3672.568, zone_tf: "H1", source: "MARKED", members: [],
      first_touch_ts: 0, last_touch_ts: 0, at_zone_now: true, conflict: false, state: "CONFIRMED", side: "SELL",
      confidence: 55, conf_label: "MEDIUM", ladder: [
        row({ tf: "M5", status: "CLOSE", side: "SELL", ts: 1, upper_pct: 6, body_pct: 82, lower_pct: 12 }),
        row({ tf: "M15", status: "PIN", side: "SELL", ts: 1, upper_pct: 81, body_pct: 6, lower_pct: 13 }),
        row({ tf: "M30" }),
      ],
    };
    expect(liveSignal([live, { ...live, id: "x" }])?.id).toBe("l");
    expect(liveSignal([])).toBeNull();
    expect(liveHeadline(live)).toBe("SELL · 55% MEDIUM");
    expect(ladderText(live.ladder[0]!)).toBe("5m: SELL close below · wick↑6% body 82% wick↓12%");
    expect(ladderText(live.ladder[1]!)).toBe("15m: SELL selling PIN · wick↑81% body 6% wick↓13%");
    expect(ladderText(live.ladder[2]!)).toBe("30m: waiting");
    expect(liveHeadline({ ...live, state: "WAITING", side: null, waiting_for: "M15", waiting_until: null })).toBe("At zone, waiting for 15m close");
  });
  it("names the level and ranks the timeframe (1h strongest, 5m faster)", () => {
    expect(zoneText(S({}))).toBe("marked 3532.107");
    expect(zoneText(S({ source: "ZONE", zone_bottom: 3841.13, zone_top: 3853.62, zone_tf: "H1" }))).toBe("3841.13–3853.62 1h");
    expect(strengthText(S({ strength: 4 }))).toContain("1h");
    expect(strengthText(S({ strength: 1 }))).toBe("faster signal");
  });
});

describe("v5.24.1 polish", () => {
  it("statusText separates sub-2:1 warnings from daily-cap extras; history shows levels + warning; pin label", () => {
    const warn = S({ id: "w", counts: false, tradeable: false, extra: true, rr_warning: "RR 1.2:1 (<2:1 target)", entry: 100, sl: 88, tp1: 114.4 });
    const capped = S({ id: "c", counts: false, tradeable: true });
    expect(statusText(warn)).toContain("RR 1.2:1");
    expect(statusText(capped)).toContain("1 trade/day already used");
    expect(historyDetail(warn)).toBe("Entry 100.00 SL 88.00 TP1 114.40 · RR 1.2:1 (<2:1 target)");
    expect(historyDetail(capped)).not.toContain("RR");
    expect(kindText(S({ kind: "REJECTION_CLOSE" }))).toBe("pin (wick ≥50%)");
    expect(AT_ZONE_DEF).toContain("0.15 × ATR");
  });
});

describe("v5.25.7 review: pattern-conflict and stale live reads", () => {
  const row = (o: Partial<LadderRow>): LadderRow => ({ tf: "M5", status: "PIN", side: "BUY", kind: null, ts: 1, next_close: null, ...o });
  const live = (o: Partial<LiveSignal>): LiveSignal => ({
    id: "l", area_id: "a", zone_top: 3618.41, zone_bottom: 3601.01, zone_tf: "H1", source: "ZONE", members: [],
    first_touch_ts: 0, last_touch_ts: 0, at_zone_now: true, conflict: false, state: "CONFIRMED", side: "BUY",
    confidence: 70, conf_label: "MEDIUM", tradeable: true, counts: false,
    ladder: [row({})], ...o,
  });
  it("a pattern-conflict row is NO TRADE even though it now carries extra/class extra like a scan row", () => {
    const s = live({ extra: true, class: "extra", tradeable: false,
      rr_warning: "Pattern conflict: CONFIRMED H1 Double Top (neckline 3620.56) opposes this BUY.",
      pattern_conflict: "CONFIRMED H1 Double Top (neckline 3620.56) opposes this BUY." });
    expect(liveVerdict(s)).toBe("NO_TRADE");
    expect(liveHeadline(s)).toBe("NO TRADE · pattern conflict");
  });
  it("a stale live read shows the gate reason and the headline says stale, never the cap text", () => {
    const s = live({ gate: "Stale: 5m confirmation is 2h old (limit 1h)" });
    expect(liveBlockReason(s)).toBe("Stale: 5m confirmation is 2h old (limit 1h)");
    expect(liveHeadline(s)).toBe("NO TRADE · stale confirmation");
    expect(liveVerdict(s)).toBe("NO_TRADE");
  });
});
