import { getToken } from "./auth";
import type { FeedStatus, Candle, ChartTF, SignalAlert, Snapshots } from "./types";

const RAW = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";
export const API_BASE = RAW.replace(/\/+$/, "");
export const WS_BASE = API_BASE.replace(/^http/, "ws");

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** GET JSON with a hard timeout and bounded retries (backoff + jitter) for 5xx/network errors. */
export async function getJson<T>(path: string, { timeoutMs = 6000, retries = 3, signal }: {
  timeoutMs?: number; retries?: number; signal?: AbortSignal;
} = {}): Promise<T> {
  let attempt = 0;
  for (;;) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    const onAbort = () => ctl.abort();
    signal?.addEventListener("abort", onAbort, { once: true });
    try {
      const headers: Record<string, string> = { Accept: "application/json" };
      const token = await getToken();
      if (token) headers.Authorization = `Bearer ${token}`;
      const r = await fetch(`${API_BASE}${path}`, { signal: ctl.signal, headers });
      if (r.ok) return (await r.json()) as T;
      let code = `http_${r.status}`;
      let msg = r.statusText;
      try {
        const b = await r.json();
        code = b?.error?.code ?? code;
        msg = b?.error?.message ?? msg;
      } catch { /* non-JSON error body */ }
      // 4xx (except 429) will not get better by retrying
      if (r.status < 500 && r.status !== 429) throw new ApiError(r.status, code, msg);
      if (attempt >= retries) throw new ApiError(r.status, code, msg);
      const ra = Number(r.headers.get("retry-after"));
      await sleep(Number.isFinite(ra) && ra > 0 ? ra * 1000 : backoff(attempt));
    } catch (e) {
      if (e instanceof ApiError) throw e;
      if (signal?.aborted) throw e;
      if (attempt >= retries) throw new ApiError(0, "network", "Cannot reach the signal server");
      await sleep(backoff(attempt));
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
    }
    attempt++;
  }
}

export function backoff(attempt: number, base = 500, max = 15000): number {
  const cap = Math.min(max, base * 2 ** attempt);
  return Math.round(cap / 2 + Math.random() * (cap / 2)); // "equal jitter": never 0, never > cap
}

export const fetchSnapshots = (signal?: AbortSignal) => getJson<Snapshots>("/api/v1/snapshots", { signal });
export const fetchStatus = () => getJson<FeedStatus>("/api/v1/status", { retries: 2 });
export const fetchSignals = (limit = 20) => getJson<SignalAlert[]>(`/api/v1/signals?limit=${limit}`);

export async function fetchCandles(tf: ChartTF, limit = 500, signal?: AbortSignal): Promise<Candle[]> {
  const r = await getJson<{ tf: string; candles: Candle[] }>(`/api/v1/candles?tf=${tf}&limit=${limit}`, { signal });
  return r.candles;
}

export interface PerfBucket {
  signals: number; closed: number; open: number; wins: number; win_rate: number | null; avg_r: number | null;
  total_r: number; max_dd_r: number; outcomes: Record<string, number>;
  /** v5.24 ($ per oz; 1 pip = $0.10) */
  total_usd?: number; total_pips?: number; avg_usd?: number | null; max_dd_usd?: number;
  avg_mfe_usd?: number | null; max_mfe_usd?: number | null;
}
export interface PaperTradeView {
  id: string; book: "counts" | "shadow"; side: string; trigger_type: string; tf: string; status: string; open: boolean;
  opened_ts: number; entry: number; sl: number; risk_usd: number; tp1: number; rr1: number; tp2: number; rr2: number;
  rr_warning: string | null; sl_clamped: boolean; r: number; pnl_usd: number; pnl_pips: number;
  mfe_usd: number; mfe_pips: number; mae_usd: number;
  /** shadow audit fields (all optional: older ledger rows have no zone) */
  kind?: string; exit?: number | null; closed_ts?: number | null; mae_pips?: number; tp1_hit?: boolean;
  zone_top?: number | null; zone_bottom?: number | null; zone_tf?: string; sl_structural_usd?: number | null;
}
export interface PerfSummary { days: number; live: PerfBucket; shadow_channel: PerfBucket; shadow_other: PerfBucket;
  /** v5.25.8: shadow_channel split by channel timeframe (M5 .. W1; "other" only if a row has no known one) */
  shadow_channel_by_tf?: Record<string, PerfBucket> }
export interface PerfTrade {
  ts: number; mode: string; side: string; entry: number; sl: number; tp1: number; outcome: string; r: number;
  kind: string; zone_tf: string; tags: string[];
  /** level-book rows only (mode "level") */
  tp2?: number; trigger_type?: string; rr1?: number; rr2?: number; rr_warning?: string | null; risk_usd?: number;
  pnl_usd?: number; pnl_pips?: number; mfe_usd?: number; mfe_pips?: number; mae_usd?: number; mae_points?: number;
  sl_structural_usd?: number | null; id?: string; closed_ts?: number | null;
}
export interface PerfJob { state: "idle" | "running" | "done" | "error"; message: string; started: number | null; finished: number | null }
/** Ledger rows whose signal candle lay in closed market hours: left out of every stat, listed here (all time). */
export interface ClosedMarketReport { total: number; counts: PerfBucket; shadow: PerfBucket; trades: PaperTradeView[] }
export interface Performance {
  source: "journal" | "backtest"; days: number; meta: { data?: string; generated?: number };
  overall: PerfBucket; by_mode: Record<string, PerfBucket>; by_trigger: Record<string, PerfBucket>;
  by_tag: Record<string, { with: PerfBucket; without: PerfBucket }>; recent: PerfTrade[]; job: PerfJob;
  book?: "counts" | "shadow"; daily_cap?: number; active?: PaperTradeView[]; shadow?: PerfBucket;
  /** newest-first shadow trades from the same ledger (audit list) + the full shadow total */
  shadow_trades?: PaperTradeView[]; shadow_total?: number;
  /** v5.25.7: three books that are never mixed: live = COUNTS, shadow_channel = SHADOW channel_breakout, shadow_other = every other shadow row. */
  summary?: PerfSummary;
  closed_market?: ClosedMarketReport;
  /** v5.25.4: the old paper_trades.csv journal in its OWN bucket; never part of the COUNTS stats above. */
  journal?: PerfBucket & { path: string; source: string };
}

export interface MarkedLevelOut { tf: string; top: number; bottom: number; label: string }
export const fetchLevels = () => getJson<{ levels: MarkedLevelOut[]; error?: string | null }>("/api/v1/levels", { retries: 2 });

export const fetchPerformance = (source: "journal" | "backtest", days: number, book: "counts" | "shadow" = "counts") =>
  getJson<Performance>(`/api/v1/performance?source=${source}&days=${days}&book=${book}`, { retries: 1 });

export async function startBacktest(months: number): Promise<PerfJob> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = await getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const r = await fetch(`${API_BASE}/api/v1/performance/backtest?months=${months}`, { method: "POST", headers });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, `http_${r.status}`, b?.error?.message ?? b?.detail ?? r.statusText);
  return b as PerfJob;
}
