"""WebSocket hub: /ws/v1/stream?mode=intraday

Client → server:  {"action":"subscribe","mode":"swing"} | {"action":"ping"}
Server → client:  envelopes {type, seq, ts, data} (see workers/engine_runner.py)
On connect/subscribe the latest snapshot and feed status are sent immediately,
so a reconnecting client is never blank. Each client has a bounded queue; a
client that cannot keep up is disconnected (code 1013) instead of slowing others.
"""
from __future__ import annotations

import asyncio
import json
import logging
import ipaddress
import time
from collections import defaultdict
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.observability import client_ip
from app.workers.engine_runner import CHANNEL, K_FEED, k_snap

log = logging.getLogger("ws")
router = APIRouter()
MODES = {"scalp", "intraday", "swing"}


class Client:
    def __init__(self, ws: WebSocket, mode: str):
        self.ws = ws
        self.mode = mode
        self.q: asyncio.Queue[tuple[str | None, str]] = asyncio.Queue(maxsize=200)
        self.latest_tick: str | None = None

    def offer(self, msg: str, mode: str | None = None) -> bool:
        try:
            self.q.put_nowait((mode, msg))
            return True
        except asyncio.QueueFull:
            return False


class Hub:
    def __init__(self, store, max_per_ip: int, settings=None):
        self.store = store
        self.max_per_ip = max_per_ip
        self.settings = settings
        self.clients: set[Client] = set()
        self.per_ip: dict[str, int] = defaultdict(int)
        self._task: asyncio.Task | None = None

    @property
    def count(self) -> int:
        return len(self.clients)

    def start(self) -> None:
        self._task = asyncio.create_task(self._fanout())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        for c in list(self.clients):
            try:
                await c.ws.close(code=1001)
            except Exception:
                pass

    async def _fanout(self) -> None:
        while True:
            try:
                async for raw in self.store.subscribe(CHANNEL):
                    self._dispatch(raw)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("fan-out loop error; restarting")
                await asyncio.sleep(1)

    def _dispatch(self, raw: str) -> None:
        try:
            typ = raw[9:raw.index('"', 9)] if raw.startswith('{"type":"') else json.loads(raw)["type"]
        except (ValueError, KeyError):
            return
        mode = None
        if typ == "snapshot":
            mode = json.loads(raw)["data"]["mode"]
        for c in list(self.clients):
            if typ == "tick":
                c.latest_tick = raw                    # coalesce: only the newest tick is sent
                continue
            if mode is not None and mode != c.mode:
                continue
            if not c.offer(raw, mode):
                log.warning("dropping slow ws client")
                asyncio.create_task(c.ws.close(code=1013))
                self.clients.discard(c)


def _is_loopback(host: str) -> bool:
    h = host.strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def ip_limit(hub: "Hub", ip: str) -> int:
    """Concurrent streams allowed per client address. In DEVELOPMENT every local tab / window / reconnect is the same
    127.0.0.1, so the public-internet cap (5) locks the owner out of their own dashboard (v5.25.2: 5 Chrome sockets
    filled it and every new handshake was refused as HTTP 403). Loopback gets a much higher cap there; production and
    every non-loopback address keep `ws_max_per_ip`."""
    s = hub.settings
    if s is not None and getattr(s, "environment", "") == "development" and _is_loopback(ip):
        return max(hub.max_per_ip, getattr(s, "ws_max_per_loopback", hub.max_per_ip))
    return hub.max_per_ip


def _origin_ok(ws: WebSocket, s) -> bool:
    """Browsers always send Origin on WebSockets and CORS does NOT apply to them, so check it here:
    this stops other websites from opening the stream through a visitor's browser.
    A missing Origin means a non-browser client; it could forge any Origin anyway, so the real
    protection against scripts is AUTH_MODE=jwt plus the per-IP / per-message limits."""
    if s is None:
        return True
    allowed = s.ws_allowed_origins or s.cors_origins
    origin = ws.headers.get("origin")
    if origin is None:
        return True
    # the dashboard served by this same server (./start.sh → http://localhost:8000) is always allowed:
    # same origin = the page came from us, so it is not another website
    host = ws.headers.get("host", "")
    if host and origin.split("://", 1)[-1].rstrip("/") == host:
        return True
    # development: localhost / 127.0.0.1 / [::1] are the SAME machine, so a page opened as http://127.0.0.1:8000 may stream
    # from the localhost:8000 socket the bundle was built with (and vice versa). Same port required; another site is no loopback.
    if getattr(s, "environment", "") == "development" and host:
        o, h = urlsplit(origin), urlsplit(f"//{host}")
        if o.hostname and h.hostname and _is_loopback(o.hostname) and _is_loopback(h.hostname) and o.port == h.port:
            return True
    return "*" in allowed or origin in allowed


class _MsgBucket:
    def __init__(self, burst: int, window: float):
        self.burst, self.window, self.events = burst, window, []

    def ok(self) -> bool:
        now = time.monotonic()
        self.events = [t for t in self.events if now - t < self.window]
        self.events.append(now)
        return len(self.events) <= self.burst


@router.websocket("/ws/v1/stream")
async def stream(ws: WebSocket):
    hub: Hub = ws.app.state.hub
    s = hub.settings
    ip = client_ip(ws, s.client_ip_header if s else "")
    # ---- admission control (close codes: 1008 policy, 1013 try again later, 4401 auth, 4402 plan)
    if not _origin_ok(ws, s):
        await ws.close(code=1008)
        return
    if hub.per_ip[ip] >= ip_limit(hub, ip) or (s and hub.count >= s.ws_max_total):
        # Accept, THEN close with 1013 + a reason: closing before accept is what uvicorn turns into an opaque HTTP 403
        # (the browser only sees "WebSocket connection failed"). A clean close says why and the client backs off.
        log.warning("ws refused: %s already has %d streams (limit %d)", ip, hub.per_ip[ip], ip_limit(hub, ip))
        await ws.accept()
        await ws.close(code=1013, reason="too many live streams from this address; close other tabs")
        return
    mode = ws.query_params.get("mode", "intraday")
    if mode not in MODES:
        mode = "intraday"
    hub.per_ip[ip] += 1
    try:
        await ws.accept()
        principal = None
        if s is not None and s.auth_mode == "jwt":
            principal = await _authenticate(ws, s)
            if principal is None:
                return
        c = Client(ws, mode)
        hub.clients.add(c)
        await _send_initial(hub, c)
        sender = asyncio.create_task(_sender(c))
        bucket = _MsgBucket(s.ws_msg_burst if s else 20, s.ws_msg_window_s if s else 10.0)
        try:
            while True:
                timeout = None
                if principal is not None:
                    timeout = max(1.0, principal.exp + s.ws_token_grace_s - time.time())
                try:
                    raw = await asyncio.wait_for(ws.receive_text(), timeout=timeout)
                except asyncio.TimeoutError:
                    await ws.close(code=4401, reason="token expired")      # client failed to refresh
                    return
                if len(raw) > 4096 or not bucket.ok():
                    await ws.close(code=1008, reason="message rate/size limit")
                    return
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                action = msg.get("action")
                if action == "subscribe" and msg.get("mode") in MODES:
                    c.mode = msg["mode"]
                    await _send_initial(hub, c)
                elif action == "ping":
                    c.offer(json.dumps({"type": "pong", "seq": 0, "ts": time.time(), "data": {}}))
                elif action == "auth" and principal is not None:           # token refresh mid-connection
                    from app.core.auth import AuthError, verify
                    try:
                        principal = await verify(str(msg.get("token", "")), s)
                    except AuthError as e:
                        await ws.close(code=4402 if e.status == 402 else 4401, reason=str(e)[:100])
                        return
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("ws receive error")
        finally:
            sender.cancel()
            hub.clients.discard(c)
    finally:
        hub.per_ip[ip] = max(0, hub.per_ip[ip] - 1)
        if hub.per_ip[ip] == 0:
            hub.per_ip.pop(ip, None)


async def _authenticate(ws: WebSocket, s):
    """First message must be {"action":"auth","token":"<JWT>"} within ws_auth_timeout_s.
    Tokens never go in the URL, so they never land in proxy or access logs."""
    from app.core.auth import AuthError, verify
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=s.ws_auth_timeout_s)
        msg = json.loads(raw) if len(raw) <= 8192 else {}
        if msg.get("action") != "auth":
            raise AuthError("authenticate first")
        p = await verify(str(msg.get("token", "")), s)
        await ws.send_text(json.dumps({"type": "auth_ok", "seq": 0, "ts": time.time(),
                                       "data": {"sub": p.sub, "exp": p.exp, "plan": p.plan}}))
        return p
    except AuthError as e:
        await ws.close(code=4402 if e.status == 402 else 4401, reason=str(e)[:100])
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
        try:
            await ws.close(code=4401, reason="authentication timeout")
        except Exception:
            pass
    return None


async def _send_initial(hub: Hub, c: Client) -> None:
    feed = await hub.store.get_json(K_FEED)
    snap = await hub.store.get_json(k_snap(c.mode))
    if feed:
        c.offer(json.dumps({"type": "feed_status", "seq": 0, "ts": time.time(), "data": feed}))
    if snap:
        if feed:
            snap["data_status"] = feed["status"]
        c.offer(json.dumps({"type": "snapshot", "seq": snap.get("seq", 0), "ts": time.time(), "data": snap}),
                c.mode)


async def _sender(c: Client) -> None:
    try:
        while True:
            try:
                mode, msg = await asyncio.wait_for(c.q.get(), timeout=0.1)
                if mode is None or mode == c.mode:          # drop snapshots queued before a mode switch
                    await c.ws.send_text(msg)
            except asyncio.TimeoutError:
                pass
            if c.latest_tick is not None:            # <= 10 ticks/s per client
                t, c.latest_tick = c.latest_tick, None
                await c.ws.send_text(t)
    except asyncio.CancelledError:
        pass
    except Exception:
        try:
            await c.ws.close(code=1011)
        except Exception:
            pass
