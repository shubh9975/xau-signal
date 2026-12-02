import type { ConnState } from "./ws";

/** How often the dashboard re-reads the server's CACHED snapshots (GET /api/v1/snapshots: no Twelve Data credit is spent, the engine already
 *  computed them). The price itself still moves only when the server's provider poll lands (every ~150 s on the Basic plan: credits). */
export const FRESH_POLL_OPEN_MS = 8000;      // websocket healthy: a safety net only
export const FRESH_POLL_DOWN_MS = 5000;      // websocket not open: this is the live path, so poll faster
export const WS_BACKOFF_BASE_MS = 500;
export const WS_BACKOFF_MAX_MS = 8000;       // reconnect ladder 0.5 s -> 8 s (was 15 s)

export const freshInterval = (conn: ConnState): number => (conn === "open" ? FRESH_POLL_OPEN_MS : FRESH_POLL_DOWN_MS);
