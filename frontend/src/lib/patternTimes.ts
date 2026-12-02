/** v5.25.9: when a pattern formed / confirmed, shown on every pattern row (display only). Timestamps come from the detection BARS the
 *  engine sends (swing times, the closing candle of the neckline break), never from the render clock; only the "ago" part uses `now`. */
export const TF_SECONDS: Record<string, number> = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };

export type PatternStage = "FORMING" | "POTENTIAL" | "TESTING" | "CONFIRMED" | "FALSE";
export interface PatternWhenInput { tf: string; stage: string; swing_ts?: number[] | null; break_ts?: number | null }
export interface PatternWhen { label: string; ts: number }

/** Which bar time describes the row: CONFIRMED = the CLOSE of the candle that closed beyond the neckline (break_ts is its open);
 *  FORMING = the last swing that completed the structure; POTENTIAL / TESTING = the last CONFIRMED swing (the swing list ends with the
 *  bar still in progress); FALSE = the last swing before it was invalidated (the detector keeps no invalidation time). */
export function patternWhen(p: PatternWhenInput): PatternWhen | null {
  const sw = (p.swing_ts ?? []).filter((t) => Number.isFinite(t));
  if (p.stage === "CONFIRMED" && p.break_ts != null) return { label: "Confirmed", ts: p.break_ts + (TF_SECONDS[p.tf] ?? 0) };
  if (p.stage === "POTENTIAL" || p.stage === "TESTING") {
    const ts = sw.length >= 2 ? sw[sw.length - 2]! : sw[sw.length - 1];
    return ts == null ? null : { label: "Leg forming since", ts };
  }
  const last = sw[sw.length - 1];
  if (last == null) return null;
  return { label: p.stage === "FALSE" ? "Invalidated · last swing" : p.stage === "CONFIRMED" ? "Confirmed · last swing" : "Forming since", ts: last };
}

const tzShort = (ts: number, tz?: string): string => {
  const zone = tz ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (zone === "Asia/Kolkata" || zone === "Asia/Calcutta") return "IST";
  return new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "short" }).formatToParts(new Date(ts * 1000)).find((x) => x.type === "timeZoneName")?.value ?? "";
};

export const clockText = (ts: number, withDate: boolean, tz?: string): string => {
  const d = new Date(ts * 1000);
  const hm = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
  const day = withDate ? `${new Intl.DateTimeFormat("en-GB", { timeZone: tz, day: "2-digit", month: "short" }).format(d)} ` : "";
  return `${day}${hm} ${tzShort(ts, tz)}`;
};

export const ageText = (ts: number, now: number): string => {
  const s = Math.max(0, Math.floor(now - ts));
  if (s < 60) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ${String(m % 60).padStart(2, "0")}m ago`;
  return `${Math.floor(h / 24)}d ${h % 24}h ago`;
};

/** "Confirmed 08:00 IST (18m ago)" / "Forming since 07:45 IST (1h 05m ago)"; the date is added once it is 12 h or more old. */
export function whenText(w: PatternWhen | null, now: number = Date.now() / 1000, tz?: string): string {
  return w ? `${w.label} ${clockText(w.ts, now - w.ts >= 12 * 3600, tz)} (${ageText(w.ts, now)})` : "";
}
export const patternWhenText = (p: PatternWhenInput, now?: number, tz?: string): string => whenText(patternWhen(p), now, tz);
