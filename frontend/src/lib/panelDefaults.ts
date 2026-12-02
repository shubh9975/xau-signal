/** v5.25.7 (A5-F11, approved): which right-column panels start OPEN. News, Candle read and Zones start closed so the
 *  column starts cleaner; every other panel stays open. A choice the user already made (localStorage) always wins. */
export const PANEL_DEFAULT_OPEN: Record<string, boolean> = {
  earlyradar: true, tfoverview: true, tfpatterns: true, channels: true, sweeps: true, liquidity: true, nextzone: true, alerts: true, structure: true,
  signalsummary: true, perf: true, candle: false, zones: false, news: false,
};
export const panelOpen = (key: string): boolean => PANEL_DEFAULT_OPEN[key] ?? true;
