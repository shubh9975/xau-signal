import { capLabel } from "./capText";
import type { PerfBucket, PerfSummary } from "./api";
import type { ConnState } from "./ws";
import { TF_NAME } from "./levelSignals";
import type { FeedStatus, SignalSnapshot } from "./types";

/** v5.25.7 Signal & Performance summary (display only). LIVE (COUNTS, the 1/day slot) and SHADOW channel_breakout are separate rows:
 *  their counts, win rates and average R are never added together. */
export type BookKey = "live" | "shadow_channel" | "shadow_other";
export interface SummaryRow {
  key: BookKey; label: string; note: string; signals: number; closed: number; open: number; winRate: number | null; avgR: number | null; totalR: number;
}
const row = (key: BookKey, label: string, note: string, b: PerfBucket | undefined): SummaryRow => ({
  key, label, note, signals: b?.signals ?? 0, closed: b?.closed ?? 0, open: b?.open ?? 0, winRate: b?.win_rate ?? null, avgR: b?.avg_r ?? null,
  totalR: b?.total_r ?? 0,
});

export function summaryRows(s: PerfSummary | undefined, dailyCap = 0): SummaryRow[] {
  return [
    row("live", "Live · COUNTS", `counted signals, ${capLabel(dailyCap)}`, s?.live),
    row("shadow_channel", "Shadow · channel breakout", "all timeframes · paper only, never COUNTS, never the daily slot", s?.shadow_channel),
    row("shadow_other", "Shadow · other", "sub-2:1 extras, over-cap, M1 sweeps", s?.shadow_other),
  ];
}

/** v5.25.8: the shadow channel total split by channel timeframe, lowest first. Empty when the server sends no breakdown. */
export const CHANNEL_PERF_TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"] as const;
export interface ChannelTfRow { tf: string; label: string; signals: number; closed: number; open: number; winRate: number | null; avgR: number | null }
export function channelTfRows(s: PerfSummary | undefined): ChannelTfRow[] {
  const by = s?.shadow_channel_by_tf;
  if (!by) return [];
  return [...CHANNEL_PERF_TFS, ...(by.other ? ["other"] : [])].map((tf) => {
    const b = by[tf];
    return { tf, label: TF_NAME[tf] ?? tf, signals: b?.signals ?? 0, closed: b?.closed ?? 0, open: b?.open ?? 0,
      winRate: b?.win_rate ?? null, avgR: b?.avg_r ?? null };
  });
}

export const fmtWin = (v: number | null): string => (v == null ? "–" : `${v.toFixed(0)}%`);
export const fmtR = (v: number | null): string => (v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(2)}R`);

/** Pattern-conflict blocks in the CURRENT signal window: signals (zone / live / channel) a confirmed opposing pattern demoted. Unique by id. */
export function patternConflictBlocks(snap: Pick<SignalSnapshot, "level_signals" | "live_signals" | "channel_signals"> | undefined): { total: number; channel: number } {
  const seen = new Map<string, boolean>();
  const add = (id: string, conflict: unknown, channel: boolean) => { if (conflict && !seen.has(id)) seen.set(id, channel); };
  for (const x of snap?.level_signals ?? []) add(x.id, x.pattern_conflict, false);
  for (const x of snap?.live_signals ?? []) add(x.id, x.pattern_conflict, false);
  for (const x of snap?.channel_signals ?? []) add(x.id, x.pattern_conflict, true);
  return { total: seen.size, channel: [...seen.values()].filter(Boolean).length };
}

export interface HealthLine { label: string; value: string; tone: "ok" | "warn" | "bad" | "dim" }

const CONN_TXT: Record<ConnState, [string, HealthLine["tone"]]> = {
  open: ["connected", "ok"], connecting: ["connecting", "warn"], reconnecting: ["reconnecting", "warn"], offline: ["offline", "bad"],
  unauthorized: ["unauthorized", "bad"], payment_required: ["payment required", "bad"],
};

/** Engine time of the last pass (ms): the two timers the engine reports, summed. null when the snapshot has none. */
export const engineMs = (snap: Pick<SignalSnapshot, "engine_ms"> | undefined): number | null => {
  const v = Object.values(snap?.engine_ms ?? {}).filter((n) => Number.isFinite(n));
  return v.length ? Math.round(v.reduce((a, b) => a + b, 0) * 10) / 10 : null;
};

/** On-demand M1 backfill in one line. `now` = the snapshot's own time (the server's `newest_age_s` is frozen at fetch time). */
export function m1Line(feed: FeedStatus | null, now: number | undefined): HealthLine | null {
  const m = feed?.m1_backfill;
  if (!m) return null;
  const ago = m.last_fetch_ts != null && now ? ` · last ${Math.max(0, Math.round((now - m.last_fetch_ts) / 60))} min ago (${m.last_bars} bars)` : "";
  const bad = [m.errors ? `${m.errors} errors` : "", m.skipped_low_credits ? `${m.skipped_low_credits} skipped (low credits)` : ""].filter(Boolean).join(" · ");
  const base = m.calls ? `${m.calls} fetches · ${m.bars_fetched} bars${ago}` : "no fetch yet (only when price is at a zone)";
  return { label: "M1 backfill", value: bad ? `${base} · ${bad}` : base, tone: bad ? "warn" : "dim" };
}

export function healthLines(feed: FeedStatus | null, conn: ConnState, snap: SignalSnapshot | undefined, appVersion?: string, markedError?: string | null): HealthLine[] {
  const status = feed?.status ?? snap?.data_status ?? "STARTING";
  const feedTone: HealthLine["tone"] = status === "LIVE" ? "ok" : status === "NOT_CONFIGURED" || status === "STALE" ? "bad" : "warn";
  const [connTxt, connTone] = CONN_TXT[conn];
  const ms = engineMs(snap);
  const pc = patternConflictBlocks(snap);
  const m1 = m1Line(feed, snap?.generated_at);
  const how = feed ? (feed.streaming ? "streaming" : "REST polling") : "";
  return [
    { label: "App version", value: `v${appVersion ?? feed?.app_version ?? "?"}`, tone: "dim" },
    { label: "Data feed", value: `${status}${how ? ` · ${how}` : ""}${feed?.age_s != null ? ` · last tick ${Math.round(feed.age_s)}s ago` : ""}`, tone: feedTone },
    { label: "Browser link (WebSocket)", value: connTxt + (feed?.reconnects ? ` · ${feed.reconnects} reconnects` : ""), tone: connTone },
    { label: "Last engine pass", value: ms == null ? "–" : `${ms.toFixed(1)} ms`, tone: ms == null ? "dim" : ms > 50 ? "warn" : "ok" },
    { label: "Pattern-conflict blocks", value: `${pc.total} now${pc.channel ? ` (${pc.channel} channel)` : ""}`, tone: "dim" },
    ...(feed?.credits ? [{ label: "Data credits today", value: `${feed.credits.used} / ${feed.credits.budget}`, tone: (feed.credits.used / (feed.credits.budget || 1) > 0.9 ? "warn" : "dim") as HealthLine["tone"] }] : []),
    ...(m1 ? [m1] : []),
    ...(markedError ? [{ label: "Marked levels", value: markedError, tone: "bad" as const }] : []),
  ];
}
