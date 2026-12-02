import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { EarlyRadarCard } from "../components/EarlyRadar";
import { earlyRadar, earlyRadarBadge } from "./earlyRadar";
import { headsUp, patternBadge } from "./tfPatterns";
import type { PotentialPattern, PotentialPatterns, TfPattern, TfPatterns } from "./types";

const PT = (tf: string, o: Partial<PotentialPattern> = {}): PotentialPattern => ({ tf, type: "DOUBLE_TOP", name: "Double Top", bias: "BEARISH",
  status: "POTENTIAL", neckline: 3590, invalidation: 3630, atr: 10, extremes: { top1: 3630, top2: 3628 }, needs_close: `${tf} close below 3,589.50`, ...o });
const HS = PT("D1", { type: "HEAD_SHOULDERS", name: "Head & Shoulders", extremes: { left_shoulder: 3650, head: 3700, right_shoulder: 3648 }, invalidation: 3700 });
const POT: PotentialPatterns = { M5: [PT("M5")], D1: [HS] };

describe("early radar: patterns whose last leg is still forming", () => {
  it("lists them per timeframe with direction, a distinct stage and the key prices", () => {
    const rows = earlyRadar(undefined, undefined, 3600, POT);
    expect(rows.map((r) => r.items.length)).toEqual([1, 0, 0, 0, 0, 1, 0]);
    expect(rows[0]!.items[0]).toMatchObject({ tf: "M5", direction: "Bearish", stage: "neckline watch · last leg forming",
      touches: "1 touch + leg in progress", note: "needs M5 close below 3,589.50" });
    expect(rows[0]!.items[0]!.levels).toEqual([{ label: "breakout (neckline)", price: 3590, atrs: 1 }, { label: "invalidation", price: 3630, atrs: 3 }]);
    expect(rows[5]!.items[0]!.touches).toBe("2 touches + leg in progress");
    expect(earlyRadarBadge(undefined, undefined, 3600, POT)).toBe("2 developing");
  });
  it("is distinct from a detector FORMING pattern and never shows a confirmed one", () => {
    const forming = { ...PT("M5"), status: "FORMING" } as unknown as TfPattern;
    const by = { M5: [forming, { ...forming, status: "CONFIRMED" } as TfPattern] } as TfPatterns;
    expect(earlyRadar(undefined, by, 3600, POT)[0]!.items.map((i) => i.stage)).toEqual(["neckline watch", "neckline watch · last leg forming"]);
  });
  it("renders in the card, also when it is the only data", () => {
    const html = renderToStaticMarkup(<EarlyRadarCard channels={undefined} patterns={undefined} price={3600} potential={POT} />);
    for (const t of ["Double Top", "last leg forming", "1 touch + leg in progress", "3,590.00", "3,630.00", "may never complete"]) expect(html).toContain(t);
    expect(html).not.toContain("No radar data");
  });
  it("is not part of the pattern panel or the live card heads-up (they only read patterns_by_tf)", () => {
    expect(patternBadge({} as TfPatterns)).toBe(patternBadge(undefined));
    expect(headsUp({ M5: [] } as unknown as TfPatterns, { side: "BUY", tf: "M15" } as never)).toBeNull();
  });
});
