/** v5.25.9: the daily-cap wording in one place. The server default is no cap (every setup that passes the quality gates is shown),
 *  so 0 / unknown reads "multi-signal · quality-gated"; a configured cap N still reads "N trade/day". Display only. */
export const MULTI_SIGNAL_TEXT = "multi-signal · quality-gated";
export const capLabel = (cap: number | null | undefined): string => (cap == null || cap === 0 ? MULTI_SIGNAL_TEXT : `${cap} trade/day`);
