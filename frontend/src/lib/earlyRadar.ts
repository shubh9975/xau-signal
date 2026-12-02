import { CHANNEL_TF_ORDER, money } from "./channels";
import { patternWhen, type PatternWhen } from "./patternTimes";
import type { Channel, PotentialPattern, PotentialPatterns, EarlyPattern, EarlyPatterns, TfPattern, TfPatterns } from "./types";

/** Early radar (display only): every structure that is still developing, M5 .. W1, whatever the chart timeframe. It only reads what the
 *  snapshot already carries. Patterns come from `radar_patterns` (every forming, potential and testing one, W1 included); without it
 *  (older server) from `patterns_by_tf` FORMING + `potential_patterns`. Plus UNCONFIRMED channels. Never a signal. */
export const RADAR_ORDER = [...CHANNEL_TF_ORDER].reverse() as string[];           // 5m .. W
export const NO_PATTERN_TFS = ["W1"];                                             // only without `radar_patterns`: nothing else covers W

export interface RadarLevel { label: string; price: number; atrs: number | null }
export interface EarlyItem { tf: string; kind: "pattern" | "channel"; name: string; direction: string; stage: string; touches: string; levels: RadarLevel[]; note: string; testing?: boolean; when?: PatternWhen | null }

const level = (label: string, price: number, now: number | null | undefined, atr: number | undefined): RadarLevel =>
  ({ label, price, atrs: now == null || !atr || atr <= 0 ? null : Math.abs(now - price) / atr });

const fromPattern = (p: TfPattern, price: number | null | undefined): EarlyItem => ({
  tf: p.tf, kind: "pattern", name: p.name, direction: p.bias === "BEARISH" ? "Bearish" : "Bullish", stage: "neckline watch",
  touches: `${Object.keys(p.extremes).length} touches`,
  levels: [level("breakout (neckline)", p.neckline, price, p.atr),
    ...(p.invalidation == null ? [] : [level("invalidation", p.invalidation, price, p.atr)])],
  note: p.needs_close ? `needs ${p.needs_close}` : "",
  when: patternWhen({ tf: p.tf, stage: "FORMING", swing_ts: p.swing_ts, break_ts: p.break_ts }),
});

const fromPotential = (p: PotentialPattern, price: number | null | undefined): EarlyItem => {
  const done = Object.keys(p.extremes).length - 1;                                 // the last extreme is the leg still in progress
  return {
    tf: p.tf, kind: "pattern", name: p.name, direction: p.bias === "BEARISH" ? "Bearish" : "Bullish", stage: "neckline watch · last leg forming",
    touches: `${done} ${done === 1 ? "touch" : "touches"} + leg in progress`,
    levels: [level("breakout (neckline)", p.neckline, price, p.atr),
      ...(p.invalidation == null ? [] : [level("invalidation", p.invalidation, price, p.atr)])],
    note: p.needs_close ? `needs ${p.needs_close}` : "",
    when: patternWhen({ tf: p.tf, stage: "POTENTIAL", swing_ts: p.swing_ts }),
  };
};

const fromRadar = (p: EarlyPattern, price: number | null | undefined): EarlyItem => {
  const bear = p.bias === "BEARISH", direction = bear ? "Bearish" : "Bullish", values = Object.values(p.extremes);
  const neck = level(`${bear ? "breakdown" : "breakout"} (neckline)`, p.neckline, price, p.atr);
  const inval = p.invalidation == null ? [] : [level("invalidation", p.invalidation, price, p.atr)];
  const needs = p.needs_close ? `needs ${p.needs_close}` : "";
  if (p.stage === "TESTING") {
    const word = bear ? "peak" : "bottom", [lo, hi] = p.peak_zone ?? [Math.min(...values), Math.max(...values)];
    return {
      tf: p.tf, kind: "pattern", testing: true, name: `Potential ${p.name} (testing ${word} 2)`, direction, stage: `testing ${word} 2`,
      touches: `${word} 1 confirmed · ${word} 2 not yet`,
      levels: [level(`${word} 1`, values[0]!, price, p.atr), level(`${word} 2 so far`, values[1]!, price, p.atr), neck],
      note: `${word} zone ${money(lo!)}–${money(hi!)}; if price rejects here, ${needs}`,
      when: patternWhen({ tf: p.tf, stage: "TESTING", swing_ts: p.swing_ts }),
    };
  }
  const done = p.stage === "POTENTIAL" ? values.length - 1 : values.length;
  return {
    tf: p.tf, kind: "pattern", name: p.name, direction,
    stage: p.stage === "FORMING" ? "neckline watch" : p.stage === "POTENTIAL" ? "neckline watch · last leg forming" : "neckline broken · display only",
    touches: p.stage === "POTENTIAL" ? `${done} ${done === 1 ? "touch" : "touches"} + leg in progress` : `${done} touches`,
    levels: [neck, ...inval], note: needs, when: patternWhen({ tf: p.tf, stage: p.stage, swing_ts: p.swing_ts, break_ts: p.break_ts }),
  };
};

const fromChannel = (c: Channel, price: number | null | undefined): EarlyItem => {
  const u = c.upper.slope_per_bar, l = c.lower.slope_per_bar;
  return {
    tf: c.tf, kind: "channel", name: "Channel", direction: u > 0 && l > 0 ? "Rising" : u < 0 && l < 0 ? "Falling" : "Mixed",
    stage: "unconfirmed", touches: `${c.upper.touches.length}+${c.lower.touches.length} touches`,
    levels: [level("upper line", c.upper.value_now, price, c.atr), level("lower line", c.lower.value_now, price, c.atr)],
    note: `broke${c.breakout ? ` ${c.breakout.direction.toLowerCase()}` : ""} before its touches were confirmed: no signal comes from it`,
  };
};

export const earlyRadar = (channels: Channel[] | undefined, patterns: TfPatterns | undefined, price: number | null | undefined,
  potential?: PotentialPatterns, radar?: EarlyPatterns): { tf: string; items: EarlyItem[] }[] =>
  RADAR_ORDER.map((tf) => ({
    tf,
    items: [
      ...(radar ? (radar[tf] ?? []).map((p) => fromRadar(p, price)) : [
        ...(patterns?.[tf] ?? []).filter((p) => p.status === "FORMING").map((p) => fromPattern(p, price)),
        ...(potential?.[tf] ?? []).map((p) => fromPotential(p, price)),
      ]),
      ...(channels ?? []).filter((c) => c.tf === tf && c.status === "UNCONFIRMED").map((c) => fromChannel(c, price)),
    ],
  }));

export const earlyRadarBadge = (channels: Channel[] | undefined, patterns: TfPatterns | undefined, price: number | null | undefined,
  potential?: PotentialPatterns, radar?: EarlyPatterns): string => {
  const items = earlyRadar(channels, patterns, price, potential, radar).flatMap((r) => r.items);
  const testing = items.filter((i) => i.testing).length;
  return items.length ? `${items.length} developing${testing ? ` · ${testing} testing` : ""}` : "none";
};
