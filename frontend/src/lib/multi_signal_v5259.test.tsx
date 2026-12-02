import { describe, expect, it } from "vitest";
import { MULTI_SIGNAL_TEXT, capLabel } from "./capText";
import { stripStatus } from "../components/ZoneLadder";
import { liveHeadline, statusText } from "./levelSignals";
import { summaryRows } from "./summary";
import type { LiveSignal, LevelSignal } from "./types";

const live = (o: Partial<LiveSignal>): LiveSignal => ({ state: "CONFIRMED", side: "BUY", confidence: 70, conf_label: "MEDIUM", tradeable: true, counts: true, daily_cap: 0, ladder: [], ...o } as LiveSignal);

describe("v5.25.9 no 1 trade/day cap: several qualifying signals on one day", () => {
  it("the header text says multi-signal when the server cap is 0 or unknown; a configured cap still shows", () => {
    expect(capLabel(0)).toBe(MULTI_SIGNAL_TEXT); expect(capLabel(undefined)).toBe(MULTI_SIGNAL_TEXT); expect(capLabel(2)).toBe("2 trade/day");
    expect(stripStatus([live({})])).toContain(MULTI_SIGNAL_TEXT);
    expect(stripStatus([live({})])).not.toMatch(/1 trade\/day/);
    expect(stripStatus([live({ daily_cap: 2 })])).toContain("2 trade/day");
  });
  it("a second counted signal on the same day is an ACTIVE read, not 'NO TRADE · 1 trade/day used'", () => {
    const second = live({ counts: true, tradeable: true });
    expect(liveHeadline(second)).toBe("BUY · 70% MEDIUM");
    expect(stripStatus([second])).not.toMatch(/used/);
  });
  it("the signal row status and the summary note carry no '1 trade' wording", () => {
    expect(statusText({ counts: true, tradeable: true } as LevelSignal)).toBe("COUNTING TRADE");
    expect(summaryRows(undefined)[0]!.note).toContain(MULTI_SIGNAL_TEXT);
  });
});
