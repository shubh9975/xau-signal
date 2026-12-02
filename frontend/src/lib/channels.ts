import { TF_NAME } from "./levelSignals";
import type { Channel, ChannelSignal } from "./types";

/** v5.25.7 CHANNELS panel (display only). Channel breakout signals are SHADOW: they never COUNT and never use the 1/day slot. */
export const CHANNEL_TF_ORDER = ["W1", "D1", "H4", "H1", "M30", "M15", "M5"] as const;   // v5.25.8: highest first; never M1
export const ACTIVE: Channel["status"][] = ["PULLBACK_ENTRY", "BREAKOUT"];
const HIDDEN: Channel["status"][] = ["UNCONFIRMED", "EXPIRED", "INVALIDATED"];

const tfRank = (tf: string) => { const i = (CHANNEL_TF_ORDER as readonly string[]).indexOf(tf); return i < 0 ? 99 : i; };
export const money = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const tfName = (tf: string) => TF_NAME[tf] ?? tf;

/** The broken trendline of an active setup (where the pullback entry sits). */
export const brokenLine = (c: Channel) => (c.breakout?.trendline === "lower" ? c.lower : c.upper);

/** Nearest trendline distance in $ (|price - line now|), or null without a price. */
export const nearestLineDistance = (c: Channel, price: number | null | undefined): number | null =>
  price == null ? null : Math.min(Math.abs(price - c.upper.value_now), Math.abs(price - c.lower.value_now));

/** The same distance in multiples of the channel TF's ATR (shown on an INSIDE row; it hides nothing), or null. */
export const nearestLineAtr = (c: Channel, price: number | null | undefined): number | null => {
  const d = nearestLineDistance(c, price);
  return d == null || !c.atr || c.atr <= 0 ? null : d / c.atr;
};

export interface ChannelView {
  active: Channel[];                              // PULLBACK_ENTRY first, then BREAKOUT, W1 -> M5
  inside: Channel[];                              // at most 1 per TF, at ANY distance from price
  hidden: Partial<Record<Channel["status"] | "INSIDE_EXTRA", number>>;
  hiddenTotal: number;
}

export const channelView = (channels: Channel[] | undefined, price: number | null | undefined): ChannelView => {
  const all = (channels ?? []).filter((c) => (CHANNEL_TF_ORDER as readonly string[]).includes(c.tf));
  const active = all.filter((c) => ACTIVE.includes(c.status))
    .sort((a, b) => ACTIVE.indexOf(a.status) - ACTIVE.indexOf(b.status) || tfRank(a.tf) - tfRank(b.tf));
  const inside: Channel[] = [];
  for (const tf of CHANNEL_TF_ORDER) {
    const same = all.filter((c) => c.tf === tf && c.status === "INSIDE")
      .sort((a, b) => (nearestLineDistance(a, price) ?? 0) - (nearestLineDistance(b, price) ?? 0));
    const first = same[0];
    if (first) inside.push(first);
  }
  const hidden: ChannelView["hidden"] = {};
  for (const c of all) {
    if (HIDDEN.includes(c.status)) hidden[c.status] = (hidden[c.status] ?? 0) + 1;
    else if (c.status === "INSIDE" && !inside.includes(c)) hidden.INSIDE_EXTRA = (hidden.INSIDE_EXTRA ?? 0) + 1;   // the engine sends one channel per TF
  }
  return { active, inside, hidden, hiddenTotal: Object.values(hidden).reduce((a, b) => a + (b ?? 0), 0) };
};

/** "$3.20 above price" style distance of a line from the current price. */
export const lineDistanceText = (line: number, price: number | null | undefined): string => {
  if (price == null) return "";
  const d = line - price;
  return Math.abs(d) < 0.005 ? "at price" : `$${money(Math.abs(d))} ${d > 0 ? "above" : "below"} price`;
};

export const expiryText = (c: Channel): string => {
  const total = c.expiry_bars ?? 12;
  if (c.expiry_bars_left == null) return "";
  return `${c.expiry_bars_left}/${total} ${tfName(c.tf)} bars left`;
};

export const hiddenFooter = (v: ChannelView): string => {
  if (!v.hiddenTotal) return "";
  const parts: string[] = [];
  const h = v.hidden;
  if (h.INSIDE_EXTRA) parts.push(`${h.INSIDE_EXTRA} more inside on the same timeframe`);
  if (h.EXPIRED) parts.push(`${h.EXPIRED} expired`);
  if (h.INVALIDATED) parts.push(`${h.INVALIDATED} invalidated`);
  if (h.UNCONFIRMED) parts.push(`${h.UNCONFIRMED} unconfirmed`);
  return `${v.hiddenTotal} hidden: ${parts.join(" · ")}`;
};

/** Channel shadow signals only (defensive: anything else is ignored). Newest first. */
export const channelShadowSignals = (sigs: ChannelSignal[] | undefined): ChannelSignal[] =>
  (sigs ?? []).filter((s) => s.trigger_type === "channel_breakout" && s.counts === false)
    .sort((a, b) => b.close_ts - a.close_ts);

export const shadowBadgeText = (s: ChannelSignal): string => `SHADOW · channel breakout · ${tfName(s.channel?.tf ?? s.zone_tf)}`;

/** Collapsed-panel badge, e.g. "1 pullback entry · 1 breakout" / "1 near" / "none". */
export const channelBadge = (channels: Channel[] | undefined, price: number | null | undefined, sigs?: ChannelSignal[]): string => {
  const v = channelView(channels, price);
  const pe = v.active.filter((c) => c.status === "PULLBACK_ENTRY").length;
  const br = v.active.filter((c) => c.status === "BREAKOUT").length;
  const sh = channelShadowSignals(sigs).length;
  const parts = [pe ? `${pe} pullback entry` : "", br ? `${br} breakout` : "", v.inside.length ? `${v.inside.length} inside` : "",
    sh ? `${sh} shadow` : ""].filter(Boolean);
  return parts.join(" · ") || "none";
};

export const hasActiveChannel = (channels: Channel[] | undefined): boolean =>
  (channels ?? []).some((c) => ACTIVE.includes(c.status));

/** v5.25.8 one status row per timeframe (5m .. W) for the Channels panel, whatever the chart timeframe. Reads the snapshot's own
 *  channel rows (at most one per timeframe); it decides nothing about what the chart draws. */
export interface ChannelSummaryRow {
  tf: string;
  status: Channel["status"] | null;                    // null = no channel on this timeframe
  direction: "rising" | "falling" | "mixed" | null;    // sign of the two lines' slopes
  touches: [upper: number, lower: number] | null;
  atrs: number | null;                                 // nearest line, in ATR of the channel timeframe
}

export const channelSummary = (channels: Channel[], price: number | null | undefined): ChannelSummaryRow[] =>
  [...CHANNEL_TF_ORDER].reverse().map((tf) => {
    const c = channels.find((x) => x.tf === tf);
    if (!c) return { tf, status: null, direction: null, touches: null, atrs: null };
    const u = c.upper.slope_per_bar, l = c.lower.slope_per_bar;
    return {
      tf, status: c.status, direction: u > 0 && l > 0 ? "rising" : u < 0 && l < 0 ? "falling" : "mixed",
      touches: [c.upper.touches.length, c.lower.touches.length], atrs: nearestLineAtr(c, price),
    };
  });
