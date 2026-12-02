import { backoff, WS_BASE } from "./api";
import { authEnabled, getToken } from "./auth";
import { WS_BACKOFF_BASE_MS, WS_BACKOFF_MAX_MS } from "./cadence";
import type { ModeName, WsMessage } from "./types";

export type ConnState = "connecting" | "open" | "reconnecting" | "offline" | "unauthorized" | "payment_required";

interface Handlers {
  onMessage: (m: WsMessage) => void;
  onState: (s: ConnState, info: { attempt: number; nextRetryMs?: number }) => void;
  /** called after every successful (re)connect so the app can refetch REST state to fill gaps */
  onReconnected: () => void;
}

/**
 * Resilient stream client.
 * - exponential backoff with jitter (0.5 s → 8 s cap), resets after a healthy connection
 * - heartbeat watchdog: the server sends something at least every 5 s; 12 s of silence = dead socket
 * - pauses when the browser is offline, resumes immediately when it comes back
 * - re-subscribes to the current mode on every reconnect
 */
export class SignalStream {
  private ws: WebSocket | null = null;
  private attempt = 0;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private watchdog: ReturnType<typeof setInterval> | null = null;
  private refresher: ReturnType<typeof setInterval> | null = null;
  private lastMsgAt = 0;
  private stopped = false;
  private everOpened = false;

  constructor(private mode: ModeName, private h: Handlers, private silenceMs = 12000) {}

  start(): void {
    this.stopped = false;
    window.addEventListener("online", this.onOnline);
    window.addEventListener("offline", this.onOffline);
    document.addEventListener("visibilitychange", this.onVisible);
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    window.removeEventListener("online", this.onOnline);
    window.removeEventListener("offline", this.onOffline);
    document.removeEventListener("visibilitychange", this.onVisible);
    this.clearTimers();
    this.ws?.close(1000);
    this.ws = null;
  }

  setMode(mode: ModeName): void {
    this.mode = mode;
    this.send({ action: "subscribe", mode });
  }

  private send(obj: unknown): void {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
  }

  private connect(): void {
    if (this.stopped) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      this.h.onState("offline", { attempt: this.attempt });
      return;
    }
    this.h.onState(this.everOpened ? "reconnecting" : "connecting", { attempt: this.attempt });
    let ws: WebSocket;
    try {
      ws = new WebSocket(`${WS_BASE}/ws/v1/stream?mode=${this.mode}`);
    } catch {
      this.scheduleRetry();
      return;
    }
    this.ws = ws;
    ws.onopen = async () => {
      if (authEnabled()) {
        // token goes in the first message, never in the URL (keeps it out of proxy logs)
        const token = await getToken();
        if (this.ws !== ws) return;
        ws.send(JSON.stringify({ action: "auth", token }));
        this.refresher = setInterval(async () => {
          const t = await getToken();
          if (t) this.send({ action: "auth", token: t });
        }, 45000);
      }
      const wasReconnect = this.everOpened;
      this.everOpened = true;
      this.lastMsgAt = Date.now();
      this.h.onState("open", { attempt: this.attempt });
      this.startWatchdog();
      if (wasReconnect) this.h.onReconnected();
    };
    ws.onmessage = (ev) => {
      this.lastMsgAt = Date.now();
      this.attempt = 0; // healthy traffic resets the backoff ladder
      let msg: WsMessage;
      try {
        msg = JSON.parse(ev.data as string) as WsMessage;
      } catch {
        return; // never let one malformed frame break the stream
      }
      try {
        this.h.onMessage(msg);
      } catch (e) {
        console.error("ws handler error", e);
      }
    };
    ws.onclose = (ev) => {
      if (this.ws !== ws) return;
      this.ws = null;
      this.clearTimers();
      if (this.stopped) return;
      if (ev.code === 4401 || ev.code === 4402) {
        // not signed in / no subscription: hammering the server won't help; retry slowly
        this.h.onState(ev.code === 4401 ? "unauthorized" : "payment_required", { attempt: this.attempt });
        this.retryTimer = setTimeout(() => this.connect(), 30000);
        return;
      }
      this.scheduleRetry();
    };
    ws.onerror = () => ws.close();
  }

  private scheduleRetry(): void {
    const delay = backoff(this.attempt, WS_BACKOFF_BASE_MS, WS_BACKOFF_MAX_MS);
    this.attempt = Math.min(this.attempt + 1, 10);
    this.h.onState("reconnecting", { attempt: this.attempt, nextRetryMs: delay });
    this.retryTimer = setTimeout(() => this.connect(), delay);
  }

  private startWatchdog(): void {
    this.watchdog = setInterval(() => {
      if (Date.now() - this.lastMsgAt > this.silenceMs) {
        console.warn("stream silent; reconnecting");
        this.ws?.close(4000);
      } else {
        this.send({ action: "ping" });
      }
    }, 4000);
  }

  private clearTimers(): void {
    if (this.retryTimer) clearTimeout(this.retryTimer);
    if (this.watchdog) clearInterval(this.watchdog);
    if (this.refresher) clearInterval(this.refresher);
    this.retryTimer = this.watchdog = this.refresher = null;
  }

  private onOnline = () => {
    this.attempt = 0;
    if (!this.ws) {
      this.clearTimers();
      this.connect();
    }
  };

  private onOffline = () => {
    this.h.onState("offline", { attempt: this.attempt });
    this.ws?.close(4001);
  };

  private onVisible = () => {
    // phones freeze background tabs; on return, force a fresh connection if it went quiet
    if (document.visibilityState === "visible" && Date.now() - this.lastMsgAt > this.silenceMs) {
      this.attempt = 0;
      if (this.ws) this.ws.close(4002);
      else {
        this.clearTimers();
        this.connect();
      }
    }
  };
}
