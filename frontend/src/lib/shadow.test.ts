import { describe, expect, it } from "vitest";
import type { PaperTradeView } from "./api";
import { outcomeLabel, shadowCandleTime, shadowResultText, shadowZoneText } from "./shadow";

const T = (o: Partial<PaperTradeView> = {}): PaperTradeView => ({
  id: "BUY-H1-1", book: "shadow", side: "BUY", trigger_type: "Pin-Candle", tf: "H1", status: "SL", open: false,
  opened_ts: 1795312800, entry: 100, sl: 88, risk_usd: 12, tp1: 114.4, rr1: 1.2, tp2: 124, rr2: 2, rr_warning: "RR 1.2:1 (<2:1 target)",
  sl_clamped: false, r: -1, pnl_usd: -12, pnl_pips: -120, mfe_usd: 3.5, mfe_pips: 35, mae_usd: 12.4, mae_pips: 124, ...o });

describe("shadow audit helpers", () => {
  it("labels every outcome: TP1 / TP2 / SL / expired / still open", () => {
    expect(["TP1", "TP2", "SL"].map((s) => outcomeLabel(T({ status: s })))).toEqual(["TP1", "TP2", "SL"]);
    expect(outcomeLabel(T({ status: "EXP" }))).toBe("expired");
    expect(outcomeLabel(T({ status: "OPEN", open: true }))).toBe("still open");
  });
  it("candle time is the candle OPEN (trade open minus timeframe) in UTC; zone text handles marked / band / missing", () => {
    expect(shadowCandleTime(T({ opened_ts: 1795312800, tf: "H1" }))).toBe("11-22 01:00 UTC");
    expect(shadowCandleTime(T({ opened_ts: 1795312800, tf: "M15" }))).toBe("11-22 01:45 UTC");
    expect(shadowCandleTime(T({ opened_ts: 1795312800, tf: "D1" }))).toBe("11-21 02:00 UTC");     // D1 = 86400 s
    expect(shadowCandleTime(T({ opened_ts: 1795312800, tf: "W1" }))).toBe("11-15 02:00 UTC");     // W1 = 604800 s
    expect(shadowZoneText(T({ zone_top: 3532.107, zone_bottom: 3532.107, zone_tf: "H1" }))).toBe("marked 3532.107");
    expect(shadowZoneText(T({ zone_top: 3853.62, zone_bottom: 3841.13, zone_tf: "H1" }))).toBe("3841.13–3853.62 H1");
    expect(shadowZoneText(T())).toBe("zone n/a");
  });
  it("result line carries R, $ and pips, MFE and MAE; open trades are marked as running", () => {
    expect(shadowResultText(T())).toBe("-1.00R · -12.00$ (-120.0 pips) · MFE $3.50 (35 pips) · MAE $12.40 (124 pips)");
    expect(shadowResultText(T({ open: true, status: "OPEN", r: 0.4, pnl_usd: 4.8, pnl_pips: 48 }))).toContain("running +0.40R");
    // a payload without mfe_pips never renders "undefined pips": it falls back to $ x 10 (1 pip = $0.10)
    const noPips = shadowResultText({ ...T(), mfe_pips: undefined, mae_pips: undefined } as unknown as PaperTradeView);
    expect(noPips).toContain("MFE $3.50 (35 pips)");
    expect(noPips).toContain("MAE $12.40 (124 pips)");
    expect(noPips).not.toContain("undefined");
  });
});
