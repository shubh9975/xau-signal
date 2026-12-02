import { describe, expect, it } from "vitest";
import { healthLines } from "./summary";
import type { SignalSnapshot } from "./types";

// v5.25.8 engine speed fix is backend only. This pins that the panel's 50 ms warning line was not moved or removed.
const tone = (timeframes: number, mode: number) =>
  healthLines(null, "open", { engine_ms: { timeframes, mode }, level_signals: [], live_signals: [], channel_signals: [] } as unknown as SignalSnapshot)
    .find((l) => l.label === "Last engine pass")!.tone;

describe("engine pass warning line stays at 50 ms", () => {
  it("is ok up to 50.0 ms and warns above it", () => {
    expect(tone(48, 2)).toBe("ok");
    expect(tone(48.1, 2)).toBe("warn");
    expect(tone(180, 2)).toBe("warn");
    expect(tone(4.7, 2)).toBe("ok");
  });
});
