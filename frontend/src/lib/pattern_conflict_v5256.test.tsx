import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { liveBlockReason, liveHeadline, liveVerdict } from "./levelSignals";
import { LiveSignalView } from "../components/LiveSignal";
import type { LiveSignal } from "./types";

const NOTE = "pattern conflict: Double Top H1 confirmed, neckline 3,640.00";
const buy = (o: Partial<LiveSignal> = {}): LiveSignal => ({
  id: "live-area-3601.01-3618.41-1", area_id: "area-3601.01-3618.41", zone_top: 3618.409, zone_bottom: 3601.008, zone_tf: "H1", source: "ZONE",
  members: [{ source: "ZONE", tf: "H1", top: 3618.409, bottom: 3601.008 }], first_touch_ts: 1, last_touch_ts: 2, at_zone_now: true,
  ladder: [{ tf: "M5", status: "PIN", side: "BUY", kind: "REJECTION_CLOSE", ts: 1, next_close: null }], conflict: false, state: "CONFIRMED",
  side: "BUY", confidence: 50, conf_label: "MEDIUM", tf: "M5", entry: 3620, sl: 3605.2, tp1: 3650, tp2: 3680, rr1: 2.0, rr2: 4.0,
  tradeable: true, blocked: null, counts: true, extra: false, class: "counts", rr_warning: null, ...o });

describe("v5.25.6 pattern conflict on the LIVE SIGNAL card", () => {
  it("a normal confirmed BUY is still an ACTIVE BUY card with its levels", () => {
    expect(liveVerdict(buy())).toBe("ACTIVE");
    expect(liveHeadline(buy())).toBe("BUY · 50% MEDIUM");
    expect(renderToStaticMarkup(<LiveSignalView s={buy()} />)).toContain("Entry");
  });
  it("the same BUY with a pattern conflict is NO TRADE: no BUY card, no entry / SL / TP, the note is the reason", () => {
    const s = buy({ tradeable: false, counts: false, class: "no_trade", blocked: NOTE, rr_warning: NOTE, pattern_conflict: NOTE });
    expect(liveVerdict(s)).toBe("NO_TRADE");
    expect(liveHeadline(s)).toBe("NO TRADE · pattern conflict");
    expect(liveBlockReason(s)).toBe(NOTE);
    const html = renderToStaticMarkup(<LiveSignalView s={s} defaultDetailsOpen />);
    expect(html).toContain('data-verdict="NO_TRADE"');
    expect(html).toContain(NOTE);
    expect(html).not.toContain("Entry ");
    expect(html).not.toContain("data-levels");
    expect(html).not.toContain("text-bull");
  });
  it("other NO TRADE reasons keep their headlines", () => {
    expect(liveHeadline(buy({ tradeable: false, counts: false }))).toBe("NO TRADE · risk rules");
    expect(liveHeadline(buy({ tradeable: true, counts: false }))).toBe("NO TRADE · 1 trade/day used");
  });
});
