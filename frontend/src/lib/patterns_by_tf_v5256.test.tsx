import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { headsUp, headsUpText, neckDistanceText, patternBadge } from "./tfPatterns";
import { PatternsByTfCard } from "../components/PatternsByTf";
import { LiveSignalView } from "../components/LiveSignal";
import type { LiveSignal, TfPattern, TfPatterns } from "./types";

const P = (o: Partial<TfPattern> = {}): TfPattern => ({ tf: "H1", type: "DOUBLE_TOP", name: "Double Top", bias: "BEARISH", status: "FORMING",
  neckline: 3620.56, extremes: { top1: 3689.08, top2: 3681.2 }, distance_to_neckline: 1.7, near_zone: null, gating_active: false,
  needs_close: "1h close below 3,620.06", ...o });
const BY = (...ps: TfPattern[]): TfPatterns => ({ D1: [], H4: [], H1: ps.filter((p) => p.tf === "H1"), M30: ps.filter((p) => p.tf === "M30"), M15: [] });
const buy = (o: Partial<LiveSignal> = {}): LiveSignal => ({
  id: "l", area_id: "a", zone_top: 3618.409, zone_bottom: 3601.008, zone_tf: "H1", source: "ZONE",
  members: [{ source: "ZONE", tf: "H1", top: 3618.409, bottom: 3601.008 }], first_touch_ts: 1, last_touch_ts: 2, at_zone_now: true,
  ladder: [{ tf: "M5", status: "PIN", side: "BUY", kind: "REJECTION_CLOSE", ts: 1, next_close: null }], conflict: false, state: "CONFIRMED",
  side: "BUY", confidence: 50, conf_label: "MEDIUM", tf: "M5", entry: 3620, sl: 3605.2, tp1: 3650, tp2: 3680, rr1: 2, rr2: 4,
  tradeable: true, blocked: null, counts: true, extra: false, class: "counts", rr_warning: null, ...o });

describe("v5.25.6 patterns by timeframe", () => {
  it("panel lists D1..M5, status, neckline, distance and None when empty", () => {
    const html = renderToStaticMarkup(<PatternsByTfCard patterns={BY(P())} />);
    expect(html.indexOf('data-tf="D1"')).toBeLessThan(html.indexOf('data-tf="H1"'));
    expect(html).toContain("Double Top"); expect(html).toContain("FORMING"); expect(html).toContain("3,620.56");
    expect(html).toContain("$1.70 above the neckline"); expect(html).toContain("None");
    expect(renderToStaticMarkup(<PatternsByTfCard patterns={undefined} />).match(/None/g)).toHaveLength(6);   // v5.25.8: M5 row added
  });
  it("confirmed + gating chips and the header badge", () => {
    const c = P({ status: "CONFIRMED", gating_active: true, distance_to_neckline: -3.5 });
    const html = renderToStaticMarkup(<PatternsByTfCard patterns={BY(c)} />);
    expect(html).toContain("CONFIRMED"); expect(html).toContain("data-gating"); expect(html).toContain("$3.50 below the neckline");
    expect(patternBadge(BY(c, P({ tf: "M30" })))).toBe("1 confirmed · 1 forming"); expect(patternBadge(undefined)).toBe("");
    expect(neckDistanceText(P({ distance_to_neckline: 0 }))).toBe("at the neckline");
  });
  it("heads-up pill: opposing FORMING pattern on >= TF within $30 only; never with a conflict", () => {
    expect(headsUp(BY(P()), buy())?.name).toBe("Double Top");
    expect(headsUpText(P())).toContain("1h Double Top FORMING, neckline 3,620.56, not yet confirmed");
    expect(headsUp(BY(P({ bias: "BULLISH" })), buy())).toBeNull();
    expect(headsUp(BY(P({ status: "CONFIRMED" })), buy())).toBeNull();
    expect(headsUp(BY(P({ neckline: 3700 })), buy())).toBeNull();
    expect(headsUp(BY(P({ tf: "M30" })), buy({ tf: "H1" }))).toBeNull();
    const ok = renderToStaticMarkup(<LiveSignalView s={buy()} patterns={BY(P())} />);
    expect(ok).toContain("data-heads-up"); expect(ok).toContain("Entry");
    const gated = renderToStaticMarkup(<LiveSignalView s={buy({ tradeable: false, counts: false, class: "no_trade", pattern_conflict: "pattern conflict: Double Top H1 confirmed, neckline 3,640.00" })} patterns={BY(P())} />);
    expect(gated).not.toContain("data-heads-up"); expect(gated).toContain('data-verdict="NO_TRADE"');
  });
});
