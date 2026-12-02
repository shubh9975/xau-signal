import { useSyncExternalStore } from "react";
import { fetchCandles, fetchSignals, fetchSnapshots, fetchStatus } from "./api";
import { freshInterval } from "./cadence";
import { applyCandleEvent, applyTick } from "./candles";
import { SignalStream, type ConnState } from "./ws";
import {
  CHART_TFS, MODE_EXEC_TF, type Candle, type ChartTF, type FeedStatus, type ModeName,
  type SignalAlert, type SignalSnapshot, type TickMsg, type WsMessage, type Side, type TF,
} from "./types";

export interface SignalMark {
  key: string;
  mode: ModeName;
  side: Side;
  kind: "REJECTION_CLOSE" | "ENGULFING" | "NECKLINE_RETEST" | "FULL_CANDLE";
  tf: TF;
  confirmTs: number;
  rejectionTs: number | null;
  wickPct: number;
  entry: number | null;
}

export interface State {
  mode: ModeName;
  tf: ChartTF;
  snapshots: Partial<Record<ModeName, SignalSnapshot>>;
  feed: FeedStatus | null;
  candles: Partial<Record<ChartTF, Candle[]>>;
  candleLoad: Partial<Record<ChartTF, "loading" | "ready" | "error">>;
  tick: TickMsg | null;
  prevMid: number | null;
  conn: ConnState;
  nextRetryMs: number | null;
  bootError: string | null;
  marks: SignalMark[]; // confirmations seen this session (chart markers survive setup changes)
  replay: string | null; // "?replay=reference": static reconstruction of the reference chart, no live stream
  alerts: SignalAlert[]; // newest first
  toasts: SignalAlert[]; // currently shown pop-ups
  alertPrefs: { browser: boolean; sound: boolean };
}

const savedTf = (() => {
  try {
    const v = localStorage.getItem("xau.tf");
    return (CHART_TFS as string[]).includes(v ?? "") ? (v as ChartTF) : null;
  } catch {
    return null;
  }
})();
const savedMode = (() => {
  try {
    const v = localStorage.getItem("xau.mode");
    return v === "scalp" || v === "intraday" || v === "swing" ? v : null;
  } catch {
    return null;
  }
})();

let state: State = {
  mode: savedMode ?? "intraday",
  tf: savedTf ?? MODE_EXEC_TF[savedMode ?? "intraday"],
  snapshots: {},
  feed: null,
  candles: {},
  candleLoad: {},
  tick: null,
  prevMid: null,
  conn: "connecting",
  nextRetryMs: null,
  bootError: null,
  marks: [],
  replay: null,
  alerts: [],
  toasts: [],
  alertPrefs: (() => {
    try {
      return { browser: false, sound: false, ...JSON.parse(localStorage.getItem("xau.alerts") ?? "{}") };
    } catch {
      return { browser: false, sound: false };
    }
  })(),
};
const listeners = new Set<() => void>();

function set(patch: Partial<State> | ((s: State) => Partial<State>)): void {
  const p = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...p };
  listeners.forEach((l) => l());
}

export const getState = () => state;
export function useStore<T>(sel: (s: State) => T): T {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => sel(state),
    () => sel(state),
  );
}

// ---------------------------------------------------------------- controller
let stream: SignalStream | null = null;
let freshTimer: ReturnType<typeof setTimeout> | null = null;

function remember(k: string, v: string) {
  try {
    localStorage.setItem(k, v);
  } catch { /* private mode: ignore */ }
}

function recordMark(snap: SignalSnapshot) {
  const c = snap.setup.confirmation;
  if (!c || !snap.setup.side) return;
  const key = `${snap.mode}:${c.confirm_ts}`;
  if (state.marks.some((m) => m.key === key)) return;
  const mark: SignalMark = {
    key, mode: snap.mode, side: snap.setup.side, kind: c.kind, tf: c.confirm_tf,
    confirmTs: c.confirm_ts, rejectionTs: c.rejection_ts, wickPct: c.rejection_wick_pct,
    entry: snap.setup.entry?.price ?? null,
  };
  set((s) => ({ marks: [...s.marks, mark].slice(-60) }));
}

/** True when `next` is older than `cur`. Engine time decides; `seq` only breaks a tie, because it restarts with the server
 *  (so a lower seq with a newer time is accepted, and an older time is refused whatever its seq). */
export const isOlderSnapshot = (cur: Pick<SignalSnapshot, "seq" | "generated_at">, next: Pick<SignalSnapshot, "seq" | "generated_at">): boolean =>
  next.generated_at < cur.generated_at || (next.generated_at === cur.generated_at && next.seq < cur.seq);

function putSnapshot(snap: SignalSnapshot) {
  const cur = state.snapshots[snap.mode];
  if (cur && isOlderSnapshot(cur, snap)) return; // never go backwards
  set((s) => ({ snapshots: { ...s.snapshots, [snap.mode]: snap } }));
  recordMark(snap);
}

// ---------------------------------------------------------------- alerts
const ALERT_TITLE: Record<SignalAlert["status"], string> = {
  ACTIVE: "signal", TP1_HIT: "TP1 hit", TP2_HIT: "TP2 hit", STOPPED: "stopped out", INVALIDATED: "invalidated",
};
let baseTitle = typeof document !== "undefined" ? document.title : "";
let titleTimer: ReturnType<typeof setInterval> | null = null;

function beep() {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new Ctx();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.0001, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.35);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.4);
  } catch { /* audio blocked until the user interacts: ignore */ }
}

function flashTitle(text: string) {
  if (typeof document === "undefined" || !document.hidden) return;
  if (titleTimer) clearInterval(titleTimer);
  let on = false;
  titleTimer = setInterval(() => {
    on = !on;
    document.title = on ? `● ${text}` : baseTitle;
  }, 1000);
  const stop = () => {
    if (titleTimer) clearInterval(titleTimer);
    titleTimer = null;
    document.title = baseTitle;
    document.removeEventListener("visibilitychange", stop);
  };
  document.addEventListener("visibilitychange", stop);
}

function onAlert(a: SignalAlert, live: boolean) {
  set((s) => ({
    alerts: [a, ...s.alerts.filter((x) => x.id !== a.id)].slice(0, 50),
    toasts: live ? [a, ...s.toasts.filter((x) => x.id !== a.id)].slice(0, 4) : s.toasts,
    marks: s.marks.some((m) => m.key === a.id) ? s.marks : [...s.marks, {
      key: a.id, mode: a.mode, side: a.side, kind: a.kind, tf: a.tf, confirmTs: a.confirm_ts,
      rejectionTs: a.rejection_ts, wickPct: a.rejection_wick_pct, entry: a.entry,
    }].slice(-60),
  }));
  if (!live) return;
  const text = `${a.test ? "[TEST] " : ""}${a.side} XAUUSD ${ALERT_TITLE[a.status]} @ ${a.entry.toFixed(2)}`;
  const { browser, sound } = state.alertPrefs;
  if (sound && a.event === "NEW") beep();
  flashTitle(text);
  if (browser && typeof Notification !== "undefined" && Notification.permission === "granted") {
    try {
      new Notification(text, {
        body: a.event === "NEW"
          ? `${a.mode} · ${a.label || (a.kind === "NECKLINE_RETEST" ? "Neckline pullback retest" : `${a.zone_tf} zone`)} · SL ${a.sl.toFixed(2)} · TP1 ${a.tp1.toFixed(2)}`
          : `${a.mode} setup update`,
        tag: a.id,
      });
    } catch { /* some mobile browsers only allow notifications from a service worker */ }
  }
}

export function dismissToast(id: string) {
  set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
}

export async function setAlertPrefs(p: Partial<State["alertPrefs"]>) {
  const next = { ...state.alertPrefs, ...p };
  if (p.browser && typeof Notification !== "undefined" && Notification.permission !== "granted") {
    const perm = await Notification.requestPermission();
    if (perm !== "granted") next.browser = false;
  }
  remember("xau.alerts", JSON.stringify(next));
  set({ alertPrefs: next });
}

async function refreshAlerts() {
  try {
    const list = await fetchSignals(20);
    for (const a of [...list].reverse()) onAlert(a, false);
  } catch { /* alerts history is best-effort */ }
}

async function refreshSnapshots() {
  try {
    const r = await fetchSnapshots();
    for (const snap of Object.values(r.snapshots)) if (snap) putSnapshot(snap);
    set({ feed: r.feed, bootError: null });
  } catch (e) {
    if (!Object.keys(state.snapshots).length) set({ bootError: (e as Error).message });
  }
}

export async function loadCandles(tf: ChartTF, force = false) {
  if (state.replay) return;
  if (!force && (state.candleLoad[tf] === "loading" || state.candleLoad[tf] === "ready")) return;
  set((s) => ({ candleLoad: { ...s.candleLoad, [tf]: "loading" } }));
  try {
    const cs = await fetchCandles(tf, 500);
    set((s) => ({ candles: { ...s.candles, [tf]: cs }, candleLoad: { ...s.candleLoad, [tf]: "ready" } }));
  } catch {
    set((s) => ({ candleLoad: { ...s.candleLoad, [tf]: "error" } }));
  }
}

function onMessage(m: WsMessage) {
  switch (m.type) {
    case "tick": {
      const t = m.data;
      set((s) => {
        const candles: State["candles"] = {};
        for (const tf of CHART_TFS) {
          const cs = s.candles[tf];
          if (cs && cs.length) candles[tf] = applyTick(cs, tf, t.ts, t.mid);
        }
        return { tick: t, prevMid: s.tick?.mid ?? null, candles: { ...s.candles, ...candles } };
      });
      break;
    }
    case "candle": {
      const tf = m.data.tf as ChartTF;
      const cs = state.candles[tf];
      if (cs) set((s) => ({ candles: { ...s.candles, [tf]: applyCandleEvent(cs, m.data) } }));
      break;
    }
    case "snapshot":
      putSnapshot(m.data);
      break;
    case "feed_status":
      set({ feed: m.data });
      break;
    case "signal":
      onAlert(m.data, true);
      break;
    default:
      break;
  }
}

async function bootReplay(name: string) {
  set({ replay: name, conn: "open" });
  try {
    const r = await fetch(`/fixtures/${encodeURIComponent(name)}.json`);
    if (!r.ok) throw new Error(`replay "${name}" not found`);
    const fx = (await r.json()) as { tf: ChartTF; snapshot: SignalSnapshot; candles: Candle[] };
    const snap = fx.snapshot;
    set((s) => ({
      mode: snap.mode, tf: fx.tf,
      candles: { [fx.tf]: fx.candles }, candleLoad: { [fx.tf]: "ready" },
      snapshots: { [snap.mode]: snap },
      tick: { mid: snap.price.mid, bid: snap.price.bid, ask: snap.price.ask, ts: snap.price.ts ?? 0, source: "replay" },
      feed: { status: "LIVE", source: "replay", last_tick_ts: snap.price.ts, age_s: 0, is_mock: true,
        reconnects: 0, rejected_ticks: 0, message: "Reference replay" },
      marks: s.marks,
    }));
    recordMark(snap);
  } catch (e) {
    set({ bootError: (e as Error).message });
  }
}

let booting = false;

export function boot() {
  if (stream || state.replay || booting) return;
  const replay = new URLSearchParams(location.search).get("replay");
  if (replay) {
    void bootReplay(replay);
    return;
  }
  baseTitle = document.title;
  booting = true;
  // No live feed configured on the server → show that, and do NOT open a stream (there is nothing to
  // reconnect to) or load candles. Any other answer (or no answer) → normal start.
  void fetchStatus()
    .then((st) => {
      if (st.status === "NOT_CONFIGURED") set({ feed: st, conn: "open" });
      else startLive();
    })
    .catch(() => startLive())
    .finally(() => { booting = false; });
}

function startLive() {
  if (stream) return;
  void refreshSnapshots();
  void refreshAlerts();
  void loadCandles(state.tf).then(() => {
    // prefetch every other timeframe so switching is instant
    CHART_TFS.filter((tf) => tf !== state.tf).forEach((tf, i) => setTimeout(() => void loadCandles(tf), 150 * i));
  });
  stream = new SignalStream(state.mode, {
    onMessage,
    onState: (conn, info) => set({ conn, nextRetryMs: info.nextRetryMs ?? null }),
    onReconnected: () => {
      // fill whatever we missed while disconnected
      void refreshSnapshots();
      void refreshAlerts();
      CHART_TFS.forEach((tf) => void loadCandles(tf, true));
    },
  });
  stream.start();
  // Cached-snapshot read (no Twelve Data credit): keeps the other modes fresh AND is the live path while the socket is down, so it
  // runs every 8 s with the socket open and every 5 s without it (lib/cadence.ts).
  const tick = () => {
    freshTimer = setTimeout(() => { void refreshSnapshots().finally(() => { if (stream) tick(); }); }, freshInterval(state.conn));
  };
  tick();
}

export function shutdown() {
  stream?.stop();
  stream = null;
  if (freshTimer) clearTimeout(freshTimer);
}

export function setTf(tf: ChartTF) {
  remember("xau.tf", tf);
  set({ tf });
  void loadCandles(tf);
}

export function setMode(mode: ModeName, linkTf = true) {
  if (state.replay) return;
  remember("xau.mode", mode);
  set({ mode });
  stream?.setMode(mode);
  if (linkTf) setTf(MODE_EXEC_TF[mode]); // jump to the execution TF where confirmations appear
}
