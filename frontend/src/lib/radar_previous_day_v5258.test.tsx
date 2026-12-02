import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TfRadarCard } from "../components/TfRadar";
import type { TfRadar } from "./types";

const REASON = "from a previous UTC day — not counted today";
const radar: TfRadar = {
  rows: [{
    tf: "M5",
    signal: { run: true, state: "NO_READ", side: null, reason: "no live read", detail: null, next_close: null,
      last: { side: "SELL", close_ts: 1, status: "not counted", reason: REASON } },
    patterns: { run: true, rows: [] },
    channel: { state: "NONE", direction: null, line: null, distance: null, at_line: false, upper: null, lower: null,
      bars_since_breakout: null, expiry_bars_left: null, signal: null },
    broken_zone: null,
  }],
};

describe("audit M7: an earlier day's radar row", () => {
  it("shows the neutral reason and no daily-cap wording", () => {
    const html = renderToStaticMarkup(<TfRadarCard radar={radar} />);
    expect(html).toContain(REASON);
    expect(html).not.toContain("1 trade per UTC day already used");
  });
});
