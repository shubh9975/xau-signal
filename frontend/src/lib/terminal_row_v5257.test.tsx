import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { liveHeadline, liveVerdict, endedText } from "./levelSignals";
import { LiveSignalView } from "../components/LiveSignal";
import { ZoneSignalsCard } from "../components/ZoneSignals";
import type { LiveSignal } from "./types";

const base = {
  id: "live-x", area_id: "a", zone_top: 3672.568, zone_bottom: 3672.568, zone_tf: "H1", source: "MARKED", members: [{ source: "MARKED", tf: "H1", top: 3672.568, bottom: 3672.568 }],
  first_touch_ts: 1, last_touch_ts: 1, at_zone_now: false, ladder: [], conflict: false, side: "SELL", confidence: 70, conf_label: "HIGH",
  tf: "M5", ts: 1, close_ts: 2, entry: 3669, sl: 3679, tp1: 3649, tp2: 3629, rr1: 2, rr2: 4, tradeable: true, counts: false,
} as const;
const sig = (o: object) => ({ ...base, ...o } as unknown as LiveSignal);
const SL = sig({ state: "SL_HIT", terminal: true, hit: "SL", hit_ts: 1_800_000_300, hit_price: 3679 });
const TP = sig({ state: "TP1_HIT", terminal: true, hit: "TP1", hit_ts: 1_800_000_300, hit_price: 3649 });

describe("v5.25.7 F7 terminal SL_HIT / TP1_HIT rows", () => {
  it("the verdict is ENDED (never ACTIVE / NO_TRADE), whatever the other flags say", () => {
    expect(liveVerdict(SL)).toBe("ENDED");
    expect(liveVerdict(TP)).toBe("ENDED");
    expect(liveVerdict(sig({ state: "CONFIRMED", counts: true }))).toBe("ACTIVE");          // a live one is unchanged
  });
  it("the headline names the hit and its price", () => {
    expect(liveHeadline(SL)).toMatch(/^SELL · SL HIT 3,679\.00/);
    expect(liveHeadline(TP)).toMatch(/^SELL · TP1 HIT 3,649\.00/);
    expect(endedText(TP)).not.toContain("SL HIT");
  });
  it("the card says it ended and does not draw a live BUY/SELL level block or a counts line", () => {
    const h = renderToStaticMarkup(<LiveSignalView s={SL} />);
    expect(h).toContain('data-verdict="ENDED"');
    expect(h).toContain('data-terminal="SL"');
    expect(h).toContain("hit its stop");
    expect(h).not.toContain("data-levels");
    expect(h).not.toContain("Counts as today");
    expect(renderToStaticMarkup(<LiveSignalView s={TP} />)).toContain("reached TP1");
  });
  it("the Zone signals card shows the terminal row instead of the empty 'No live signal' card", () => {
    const h = renderToStaticMarkup(<ZoneSignalsCard live={[SL]} signals={[]} showHistory={false} onHistory={() => undefined} />);
    expect(h).toContain('data-verdict="ENDED"');
    expect(h).not.toContain("data-live-empty");
  });
});
