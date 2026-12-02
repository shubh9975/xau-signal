"""OANDA v20 adapters: pricing stream (ticks) and instrument candles (history).

Your reference charts use OANDA pricing, so with OANDA configured the zones are drawn
from the same prices the instructor sees.

Stream:  GET {stream}/v3/accounts/{account}/pricing/stream?instruments=XAU_USD
         chunked JSON lines: {"type":"PRICE","time":..,"bids":[{"price":".."}],"asks":[..],
         "tradeable":true,...} and {"type":"HEARTBEAT","time":..} about every 5 s.
Candles: GET {api}/v3/instruments/XAU_USD/candles?granularity=M15&count=500&price=M
         &alignmentTimezone=UTC&dailyAlignment=0&weeklyAlignment=Monday
         OANDA's default daily alignment is 17:00 New York; we request UTC so its D1/H4/W1
         bars line up with the candle builder and every other provider.
Header `Accept-Datetime-Format: UNIX` makes all times unix-second strings.
Hosts: practice = *-fxpractice.oanda.com, live = *-fxtrade.oanda.com.
"""
from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator

import httpx

from app.engine.entities import Candle, TF

from ..ticks import Tick
from .base import AdapterError, FatalAdapterError, HistorySource, RateLimited, TickSource

GRANULARITY = {TF.M1: "M1", TF.M5: "M5", TF.M15: "M15", TF.M30: "M30",
               TF.H1: "H1", TF.H4: "H4", TF.D1: "D", TF.W1: "W"}
HOSTS = {
    "practice": ("https://api-fxpractice.oanda.com", "https://stream-fxpractice.oanda.com"),
    "live": ("https://api-fxtrade.oanda.com", "https://stream-fxtrade.oanda.com"),
}


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept-Datetime-Format": "UNIX"}


def _check(r: httpx.Response) -> None:
    if r.status_code == 429:
        raise RateLimited("OANDA HTTP 429", float(r.headers.get("Retry-After", 10)))
    if r.status_code in (401, 403):
        raise FatalAdapterError(f"OANDA HTTP {r.status_code}: check OANDA_API_TOKEN / account")
    if r.status_code == 404:
        raise FatalAdapterError("OANDA HTTP 404: check OANDA_ACCOUNT_ID / instrument")
    if r.status_code >= 400:
        raise AdapterError(f"OANDA HTTP {r.status_code}")


class OandaREST(HistorySource):
    name = "oanda_rest"

    def __init__(self, token: str, env: str = "practice", instrument: str = "XAU_USD",
                 client: httpx.AsyncClient | None = None):
        if not token:
            raise FatalAdapterError("OANDA_API_TOKEN is not set")
        self.token, self.instrument = token, instrument
        self.api = HOSTS[env][0]
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))

    async def fetch(self, tf: TF, bars: int) -> list[Candle]:
        params = {"granularity": GRANULARITY[tf], "count": min(bars + 1, 5000), "price": "M",
                  "alignmentTimezone": "UTC", "dailyAlignment": 0, "weeklyAlignment": "Monday"}
        try:
            r = await self.client.get(f"{self.api}/v3/instruments/{self.instrument}/candles",
                                      params=params, headers=_headers(self.token))
        except httpx.HTTPError as e:
            raise AdapterError(f"OANDA network: {e!r}") from e
        _check(r)
        try:
            rows = r.json().get("candles") or []
        except ValueError as e:
            raise AdapterError("OANDA invalid JSON") from e
        out: list[Candle] = []
        now = time.time()
        for row in rows:
            if not row.get("complete", False):
                continue                                         # C8: never the forming bar
            try:
                m = row["mid"]
                c = Candle(int(float(row["time"])), float(m["o"]), float(m["h"]), float(m["l"]), float(m["c"]))
            except (KeyError, ValueError, TypeError):
                continue
            if c.h >= max(c.o, c.c) and c.l <= min(c.o, c.c) and c.ts + tf.seconds <= now + 1:
                out.append(c)
        out.sort(key=lambda c: c.ts)
        return out


class OandaStream(TickSource):
    name = "oanda_stream"

    def __init__(self, token: str, account_id: str, env: str = "practice", instrument: str = "XAU_USD"):
        if not token or not account_id:
            raise FatalAdapterError("OANDA_API_TOKEN and OANDA_ACCOUNT_ID are required")
        self.token, self.account, self.instrument = token, account_id, instrument
        self.stream_host = HOSTS[env][1]

    async def stream(self) -> AsyncIterator[Tick]:
        url = f"{self.stream_host}/v3/accounts/{self.account}/pricing/stream"
        # read timeout 15 s: OANDA heartbeats every ~5 s, so 15 s of silence = dead connection
        timeout = httpx.Timeout(connect=10.0, read=15.0, write=10.0, pool=10.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("GET", url, params={"instruments": self.instrument},
                                         headers=_headers(self.token)) as r:
                    _check(r)
                    async for line in r.aiter_lines():
                        tick = self.parse(line)
                        if tick is not None:
                            yield tick
        except AdapterError:
            raise
        except (httpx.HTTPError, OSError) as e:
            raise AdapterError(f"OANDA stream: {e!r}") from e
        raise AdapterError("OANDA stream closed by server")

    def parse(self, line: str) -> Tick | None:
        line = line.strip()
        if not line:
            return None
        try:
            m = json.loads(line)
        except ValueError:
            return None
        if m.get("type") != "PRICE":
            return None                                          # HEARTBEAT and anything else
        if m.get("tradeable") is False or m.get("status") == "non-tradeable":
            return None                                          # market closed / halted
        try:
            bid = float(m["bids"][0]["price"])
            ask = float(m["asks"][0]["price"])
            ts = float(m["time"])
        except (KeyError, IndexError, ValueError, TypeError):
            return None
        return Tick(ts, round((bid + ask) / 2, 3), bid, ask, self.name)
