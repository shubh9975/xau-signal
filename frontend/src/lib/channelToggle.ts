/** Chart overlay toggles: "Show on chart" for channel lines and liquidity sweeps (both default ON, remembered per browser). */
export const CHANNEL_CHART_KEY = "xau.channels.onChart";
export const SWEEP_CHART_KEY = "xau.sweeps.onChart";
export const ICT_CHART_KEY = "xau.ict.onChart";   // v5.25.8 FVG boxes + BOS tags

const read = (key: string): boolean => {
  try { return localStorage.getItem(key) !== "0"; } catch { return true; }
};
const write = (key: string, on: boolean): void => {
  try { localStorage.setItem(key, on ? "1" : "0"); } catch { /* ignore */ }
};

export const readShowChannels = (): boolean => read(CHANNEL_CHART_KEY);
export const writeShowChannels = (on: boolean): void => write(CHANNEL_CHART_KEY, on);
export const readShowSweeps = (): boolean => read(SWEEP_CHART_KEY);
export const writeShowSweeps = (on: boolean): void => write(SWEEP_CHART_KEY, on);
export const readShowIct = (): boolean => read(ICT_CHART_KEY);
export const writeShowIct = (on: boolean): void => write(ICT_CHART_KEY, on);
/** Opt-in preview of UNCONFIRMED channels on the chart: OFF unless switched on. */
export const UNCONFIRMED_CHART_KEY = "xau.channels.unconfirmed";
export const readShowUnconfirmed = (): boolean => { try { return localStorage.getItem(UNCONFIRMED_CHART_KEY) === "1"; } catch { return false; } };
export const writeShowUnconfirmed = (on: boolean): void => write(UNCONFIRMED_CHART_KEY, on);
