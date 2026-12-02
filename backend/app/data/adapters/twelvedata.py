"""Twelve Data adapters: WebSocket ticks (primary), REST polling (fallback), REST history.

WebSocket: wss://ws.twelvedata.com/v1/quotes/price?apikey=KEY
  → {"action":"subscribe","params":{"symbols":"XAU/USD"}}
  ← {"event":"subscribe-status","status":"ok","success":[...],"fails":[...]}
  ← {"event":"price","symbol":"XAU/USD","timestamp":1731940000,"price":4012.3,"bid":..,"ask":..}
  Client must send {"action":"heartbeat"} about every 10 s.
REST: /time_series?symbol=XAU/USD&interval=15min&outputsize=500&timezone=UTC&apikey=KEY
      /price?symbol=XAU/USD&apikey=KEY
Note: WebSocket access depends on your Twelve Data plan; on plans without it the
feed manager automatically falls back to REST polling.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import httpx
import websockets

from app.engine.entities import Candle, TF

from ..ticks import Tick
from .base import AdapterError, FatalAdapterError, HistorySource, RateLimited, TickSource

log = logging.getLogger("feed")

INTERVALS = {TF.M1: "1min", TF.M5: "5min", TF.M15: "15min", TF.M30: "30min",
             TF.H1: "1h", TF.H4: "4h", TF.D1: "1day", TF.W1: "1week"}


class CreditLimiter:
    """Sliding 60 s window shared by every REST call on one API key (polls, history, reconcile), so the
    plan's per-minute credit limit is never exceeded: callers wait instead of getting HTTP 429."""
    _by_key: dict[str, "CreditLimiter"] = {}

    def __init__(self, per_min: int, clock=time.monotonic, sleep=asyncio.sleep, daily_budget: int = 0,
                 wall=time.time):
        self.per_min, self.clock, self.sleep = max(1, per_min - 1), clock, sleep   # keep 1 credit spare
        self.calls: list[float] = []
        self.lock = asyncio.Lock()
        # daily budget (free plan: 800/day hard cap at Twelve Data). 0 = no daily limit.
        self.daily_budget, self.wall = daily_budget, wall
        self.day, self.used_today = int(wall() // 86400), 0

    @classmethod
    def for_key(cls, key: str, per_min: int, daily_budget: int = 0) -> "CreditLimiter":
        lim = cls._by_key.get(key)
        if lim is None or lim.per_min != max(1, per_min - 1) or lim.daily_budget != daily_budget:
            lim = cls._by_key[key] = cls(per_min, daily_budget=daily_budget)
        return lim

    def _check_day_reset(self) -> None:
        day = int(self.wall() // 86400)
        if day != self.day:                                  # new UTC day: Twelve Data resets at 00:00 UTC
            self.day, self.used_today = day, 0

    def _check_day(self) -> None:
        self._check_day_reset()
        if self.daily_budget and self.used_today >= self.daily_budget:
            wait = (self.day + 1) * 86400 - self.wall()
            raise RateLimited(f"daily credit budget reached ({self.used_today}/{self.daily_budget} today); "
                              "no more Twelve Data calls until 00:00 UTC", max(60.0, wait))

    async def acquire(self) -> None:
        async with self.lock:
            self._check_day()
            while True:
                now = self.clock()
                self.calls = [t for t in self.calls if now - t < 60.0]
                if len(self.calls) < self.per_min:
                    self.calls.append(now)
                    self.used_today += 1
                    return
                await self.sleep(60.0 - (now - self.calls[0]) + 0.05)


def _raise_for_body(body: dict) -> None:
    if isinstance(body, dict) and body.get("status") == "error":
        code = int(body.get("code") or 0)
        msg = str(body.get("message") or "Twelve Data error")
        if code == 429:
            raise RateLimited(msg, 60.0)
        if code in (401, 403):
            raise FatalAdapterError(msg)
        raise AdapterError(f"{code}: {msg}")


def _parse_dt(s: str) -> int:
    fmt = "%Y-%m-%d %H:%M:%S" if " " in s else "%Y-%m-%d"
    return int(datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp())


class TwelveDataREST(HistorySource):
    name = "twelvedata_rest"

    def __init__(self, api_key: str, base_url: str, symbol: str, client: httpx.AsyncClient | None = None,
                 credits_per_min: int = 55, daily_budget: int = 0):
        if not api_key:
            raise FatalAdapterError("TWELVEDATA_API_KEY is not set")
        self.key, self.base, self.symbol = api_key, base_url.rstrip("/"), symbol
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))
        self.limiter = CreditLimiter.for_key(api_key, credits_per_min, daily_budget)
        self.last_wait_ms = self.last_http_ms = 0.0       # last call: waiting for the credit window / the HTTP round trip

    async def _get(self, path: str, params: dict) -> dict:
        t0 = time.perf_counter()
        await self.limiter.acquire()
        t1 = time.perf_counter()
        try:
            r = await self.client.get(f"{self.base}{path}", params={**params, "apikey": self.key})
        except httpx.HTTPError as e:
            raise AdapterError(f"network: {e!r}") from e
        finally:
            self.last_wait_ms, self.last_http_ms = (t1 - t0) * 1000, (time.perf_counter() - t1) * 1000
        if r.status_code == 429:
            raise RateLimited("HTTP 429", float(r.headers.get("Retry-After", 60)))
        if r.status_code in (401, 403):
            raise FatalAdapterError(f"HTTP {r.status_code}")
        if r.status_code >= 400:
            raise AdapterError(f"HTTP {r.status_code}")
        try:
            body = r.json()
        except ValueError as e:
            raise AdapterError("invalid JSON") from e
        _raise_for_body(body)
        return body

    async def _rows(self, tf: TF, bars: int) -> list[Candle]:
        """Every row Twelve Data returns for the interval, oldest first, INCLUDING the still-forming bar."""
        body = await self._get("/time_series", {
            "symbol": self.symbol, "interval": INTERVALS[tf], "outputsize": min(bars + 1, 5000),
            "timezone": "UTC", "order": "asc"})
        out: list[Candle] = []
        for v in body.get("values") or []:
            try:
                c = Candle(_parse_dt(v["datetime"]), float(v["open"]), float(v["high"]),
                           float(v["low"]), float(v["close"]))
            except (KeyError, ValueError, TypeError):
                continue                                   # skip malformed rows, never crash
            if c.h >= max(c.o, c.c) and c.l <= min(c.o, c.c):
                out.append(c)
        out.sort(key=lambda c: c.ts)
        if tf is TF.W1:                                        # align to our Monday-00:00 UTC weeks
            from ..candle_builder import bar_open
            out = [Candle(bar_open(c.ts, tf), c.o, c.h, c.l, c.c) for c in out]
        return out

    async def fetch(self, tf: TF, bars: int) -> list[Candle]:
        out = await self._rows(tf, bars)
        now = time.time()
        return [c for c in out if c.ts + tf.seconds <= now]     # C8: drop the forming bar

    async def fetch_live(self, tf: TF, bars: int) -> tuple[list[Candle], Candle | None]:
        """ONE credit: (closed bars, the forming bar with the provider's OHLC so far). The forming bar is
        for the chart only (rule C8: the engine never sees it)."""
        out = await self._rows(tf, bars)
        now = time.time()
        closed = [c for c in out if c.ts + tf.seconds <= now]
        forming = next((c for c in reversed(out) if c.ts <= now < c.ts + tf.seconds), None)
        return closed, forming

    async def price(self) -> float:
        body = await self._get("/price", {"symbol": self.symbol})
        try:
            return float(body["price"])
        except (KeyError, ValueError, TypeError) as e:
            raise AdapterError("bad /price payload") from e


class TwelveDataWS(TickSource):
    name = "twelvedata_ws"

    def __init__(self, api_key: str, url: str, symbol: str, heartbeat_s: float = 10.0):
        if not api_key:
            raise FatalAdapterError("TWELVEDATA_API_KEY is not set")
        self.url = f"{url}?apikey={api_key}"
        self.symbol = symbol
        self.heartbeat_s = heartbeat_s

    async def stream(self) -> AsyncIterator[Tick]:
        try:
            async with websockets.connect(self.url, open_timeout=10, ping_interval=20,
                                          ping_timeout=20, close_timeout=3, max_size=2**20) as ws:
                await ws.send(json.dumps({"action": "subscribe", "params": {"symbols": self.symbol}}))
                hb = asyncio.create_task(self._heartbeat(ws))
                try:
                    async for raw in ws:
                        tick = self._parse(raw)
                        if tick is not None:
                            yield tick
                finally:
                    hb.cancel()
        except AdapterError:
            raise
        except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as e:
            raise AdapterError(f"websocket: {e!r}") from e
        raise AdapterError("websocket closed by server")

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_s)
            await ws.send(json.dumps({"action": "heartbeat"}))

    def _parse(self, raw: str | bytes) -> Tick | None:
        try:
            m = json.loads(raw)
        except ValueError:
            return None
        ev = m.get("event")
        if ev == "subscribe-status":
            if m.get("status") != "ok" or m.get("fails"):
                raise FatalAdapterError(f"subscribe failed: {m.get('fails') or m.get('messages')}")
            return None
        if ev != "price":
            return None
        try:
            price = float(m["price"])
            ts = float(m.get("timestamp") or time.time())
        except (KeyError, ValueError, TypeError):
            return None
        bid = _f(m.get("bid"))
        ask = _f(m.get("ask"))
        mid = (bid + ask) / 2 if bid and ask else price
        return Tick(ts, mid, bid, ask, self.name)


class TwelveDataPoll(TickSource):
    """REST fallback when the WebSocket is down or not included in the plan."""
    name = "twelvedata_poll"

    def __init__(self, rest: TwelveDataREST, interval_s: float):
        self.rest, self.interval = rest, interval_s

    async def stream(self) -> AsyncIterator[Tick]:
        while True:
            p = await self.rest.price()                    # raises AdapterError / RateLimited
            yield Tick(time.time(), p, None, None, self.name)
            await asyncio.sleep(self.interval)


def _f(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


class TwelveDataBars(TickSource):
    """Basic-plan REST feed (no WebSocket). Closed-bar mode: right after each 5-minute close, fetch Twelve Data's
    official closed M5 bar and replay it as four ticks (open, then low/high in candle-colour order, then close)
    plus a `final` flag, so the candle store rebuilds the exact provider OHLC for M5 and every higher TF.
    Signals are therefore based on the provider's real closed candles, ~5-20 s after each close.

    live_forming=True (v5.16) also keeps the FORMING candle current for the chart, still by polling, never by
    pretending to stream: every poll is ONE /time_series credit that returns the closed bar(s) AND the forming
    bar. Polls: once at connect, once right after each 5m close, and `mid_polls` more per bar spread evenly
    inside it (1 → every 150 s). Credits/day at 1 mid poll = 2 x 276 five-minute bars = 552 (limit 800). Mid
    polls are skipped when the remaining daily credits would no longer cover the bar-close polls.
    Forming ticks are stamped INSIDE their bar at bar_open + 0.5 s (so the later closed-bar replay, which
    starts at +1 s, is never rejected as out-of-order); `rx` carries the real receipt time for the header."""
    name = "twelvedata_bars"

    def __init__(self, rest: "TwelveDataREST", delay_s: float = 4.0, retry_s: float = 10.0,
                 clock=time.time, sleep=asyncio.sleep, market_open=None, live_forming: bool = False,
                 mid_polls: int = 1, reserve: int = 20):
        from app.context.market_hours import is_market_open
        self.rest, self.delay, self.retry, self.clock, self.sleep = rest, delay_s, retry_s, clock, sleep
        self.market_open = market_open or is_market_open
        self.live_forming, self.mid_polls, self.reserve = live_forming, max(0, mid_polls), reserve
        self.last_ts: int | None = None
        self.calls = 0
        self.last_poll_ms: float | None = None
        self.last_poll_kind: str | None = None
        self.primed: tuple[list[Candle], Candle | None, float] | None = None   # (closed, forming, received at) from startup

    @staticmethod
    def replay(c: Candle, rx: float | None = None) -> list[Tick]:
        mid = (c.l, c.h) if c.c >= c.o else (c.h, c.l)     # green: dipped first; red: rallied first
        return [Tick(c.ts + 1, c.o, source="twelvedata_bars", rx=rx), Tick(c.ts + 2, mid[0], source="twelvedata_bars", rx=rx),
                Tick(c.ts + 3, mid[1], source="twelvedata_bars", rx=rx),
                Tick(c.ts + TF.M5.seconds - 1, c.c, source="twelvedata_bars", final=True, rx=rx)]

    @staticmethod
    def forming_ticks(c: Candle, rx: float) -> list[Tick]:
        """The provider's forming bar as ticks inside that bar: open, the extreme the colour says came first,
        the other extreme, then the latest price (last one flagged poll_end so the worker publishes it)."""
        mid = (c.l, c.h) if c.c >= c.o else (c.h, c.l)
        t = c.ts + 0.5
        src = "twelvedata_bars"
        return [Tick(t, c.o, source=src, rx=rx), Tick(t, mid[0], source=src, rx=rx),
                Tick(t, mid[1], source=src, rx=rx), Tick(t, c.c, source=src, rx=rx, poll_end=True)]

    def _credits_left(self) -> int | None:
        lim = getattr(self.rest, "limiter", None)
        if lim is None or not lim.daily_budget:
            return None
        lim._check_day_reset()
        return lim.daily_budget - lim.used_today

    def _mid_affordable(self, now: float) -> bool:
        left = self._credits_left()
        if left is None:
            return True
        bars_left = (86400 - now % 86400) / TF.M5.seconds        # bar-close polls still to come today (UTC)
        return left > bars_left + self.reserve

    async def _poll(self, kind: str, now: float) -> tuple[list[Candle], Candle | None]:
        t0 = time.perf_counter()
        self.calls += 1
        res = await self.rest.fetch_live(TF.M5, 3)               # raises AdapterError / RateLimited
        self.last_poll_ms, self.last_poll_kind = (time.perf_counter() - t0) * 1000, kind
        log.info("poll kind=%s total_ms=%.0f wait_for_credit_ms=%.0f http_ms=%.0f credits_used=%s", kind, self.last_poll_ms,
                 getattr(self.rest, "last_wait_ms", 0), getattr(self.rest, "last_http_ms", 0),
                 getattr(getattr(self.rest, "limiter", None), "used_today", "?"))
        return res

    async def _emit(self, bars: list[Candle], forming: Candle | None, rx: float):
        new = [b for b in bars if self.last_ts is None or b.ts > self.last_ts]
        if self.last_ts is None:
            new = new[-1:]                           # first run: history already seeded the rest
        for b in new:
            for t in self.replay(b, rx):
                yield t
            self.last_ts = b.ts
        if forming is not None and (self.last_ts is None or forming.ts > self.last_ts):
            for t in self.forming_ticks(forming, rx):
                yield t

    async def stream(self) -> AsyncIterator[Tick]:
        if self.live_forming:
            async for t in self._stream_live():
                yield t
            return
        step = TF.M5.seconds
        while True:
            now = self.clock()
            nxt = (int(now) // step + 1) * step + self.delay
            await self.sleep(max(0.0, nxt - now))
            if not self.market_open(nxt - self.delay - 1):   # no bar closed: market shut (weekend/daily break)
                continue                                     # 0 credits while closed
            bars: list[Candle] = []
            for attempt in range(2):                    # 1 retry at most if the provider publishes late
                self.calls += 1
                bars = await self.rest.fetch(TF.M5, 3)  # raises AdapterError / RateLimited
                if bars and bars[-1].ts + step <= self.clock() and bars[-1].ts >= int(nxt) - self.delay - step:
                    break
                await self.sleep(self.retry)
            new = [b for b in bars if self.last_ts is None or b.ts > self.last_ts]
            if self.last_ts is None:
                new = new[-1:]                           # first run: history already seeded the rest
            for b in new:
                for t in self.replay(b):
                    yield t
                self.last_ts = b.ts

    async def _stream_live(self) -> AsyncIterator[Tick]:
        step = TF.M5.seconds
        first = True
        while True:
            now = self.clock()
            if first:
                kind, when = "first", now                                  # a live candle right after connect
            else:
                bar0 = (int(now) // step) * step
                mids = [bar0 + step * (i + 1) / (self.mid_polls + 1) for i in range(self.mid_polls)]
                mid = next((m for m in mids if m > now), None)
                if mid is not None and self._mid_affordable(now):
                    kind, when = "mid", mid
                else:
                    kind, when = "close", bar0 + step + self.delay
            await self.sleep(max(0.0, when - now))
            at = self.clock()
            if not self.market_open(at - 1 if kind != "close" else when - self.delay - 1):
                first = False
                continue                                                  # market shut: 0 credits
            p, self.primed = self.primed, None
            if kind == "first" and p and p[2] > at - 120 and (p[1] is None or p[1].ts + TF.M5.seconds > at):
                closed, forming = p[0], p[1]                              # the startup M5 history call already carried
                self.last_poll_ms, self.last_poll_kind = 0.0, "startup"   # the forming bar: 0 extra credits, no wait
                first = False
                async for t in self._emit(closed, forming, p[2]):
                    yield t
                continue
            closed, forming = await self._poll(kind, at)
            if kind == "close":                                           # provider may publish the bar late
                want = int(when) - self.delay - step
                if not (closed and closed[-1].ts >= want and closed[-1].ts + step <= self.clock()):
                    await self.sleep(self.retry)
                    closed, forming = await self._poll("close-retry", self.clock())
            first = False
            async for t in self._emit(closed, forming, self.clock()):
                yield t
