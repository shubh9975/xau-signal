"""Offline mock market: realistic-looking XAUUSD history and a live tick stream.

Behaviour: session-dependent volatility, drifting trend regimes, and "magnet"
price levels where price tends to react, so the zone engine has real structure
to find. Deterministic for a given seed. Ticks are tagged source="mock" so they
can never be mistaken for live data.
"""
from __future__ import annotations

import asyncio
import math
import random
import time
from collections.abc import AsyncIterator

from app.context.market_hours import is_market_open
from app.engine.entities import Candle, TF

from ..candle_builder import resample
from ..ticks import Tick
from .base import HistorySource, TickSource


class MockMarket:
    def __init__(self, seed: int = 42, start_price: float = 4000.0, level_step: float = 25.0,
                 ignore_hours: bool = True):
        self.rng = random.Random(seed)
        self.price = start_price
        self.level_step = level_step
        self.ignore_hours = ignore_hours
        self.drift = 0.0
        self.regime_left = 0

    def _vol(self, ts: float) -> float:
        h = (ts % 86400) / 3600
        if 12 <= h < 16:
            return 1.5      # London/NY overlap
        if 7 <= h < 12:
            return 1.1      # London
        if 16 <= h < 21:
            return 1.2      # New York
        return 0.6          # Asian

    def step_minute(self, ts: float) -> Candle:
        if self.regime_left <= 0:
            self.drift = self.rng.choice([-1, 1]) * self.rng.uniform(0.0, 0.06)
            self.regime_left = self.rng.randint(240, 2400)
        self.regime_left -= 1
        sigma = 0.55 * self._vol(ts)
        o = self.price
        # magnet levels: near a round level, price tends to bounce
        lvl = round(o / self.level_step) * self.level_step
        d = o - lvl
        pull = 0.0
        if abs(d) < 3.0:
            pull = (0.35 if d >= 0 else -0.35) * (1 if self.rng.random() < 0.6 else -1)
        path = [o]
        p = o
        for _ in range(6):
            p += self.drift / 6 + pull / 6 + self.rng.gauss(0, sigma / math.sqrt(6))
            path.append(p)
        self.price = p
        return Candle(int(ts), round(o, 2), round(max(path) + abs(self.rng.gauss(0, 0.15)), 2),
                      round(min(path) - abs(self.rng.gauss(0, 0.15)), 2), round(p, 2))

    def history_m1(self, end_ts: float, days: int) -> list[Candle]:
        start = int(end_ts // 60) * 60 - days * 86400
        out: list[Candle] = []
        t = start
        while t < int(end_ts // 60) * 60:
            if self.ignore_hours or is_market_open(t):
                out.append(self.step_minute(t))
            t += 60
        return out


class MockHistory(HistorySource):
    name = "mock"

    def __init__(self, market: MockMarket, days: int = 120, weekly_years: int = 0,
                 end_ts: float | None = None):
        self.market = market
        self.days = days
        self.weekly_years = weekly_years
        self.end_ts = end_ts            # fixed end → reproducible backtests; None = now (live dev)
        self._m1: list[Candle] | None = None
        self._cache: dict[TF, list[Candle]] = {}

    def _ensure(self) -> list[Candle]:
        if self._m1 is None:
            self._m1 = self.market.history_m1(self.end_ts or time.time(), self.days)
        return self._m1

    def _weekly(self, m1: list[Candle]) -> list[Candle]:
        """Recent weeks from the M1 history, preceded by a synthetic random-walk past that
        ends exactly where the minute history begins (offline W1 shells only)."""
        recent = resample(m1, TF.W1)
        if not self.weekly_years or not recent:
            return recent
        import random
        rng = random.Random(99)
        n = self.weekly_years * 52
        price = recent[0].o
        past: list[Candle] = []
        ts = recent[0].ts
        for _ in range(n):                                   # walk backwards in time
            ts -= TF.W1.seconds
            o = price - rng.gauss(0, 35.0)
            c = price
            past.append(Candle(ts, round(o, 2), round(max(o, c) + abs(rng.gauss(0, 20)), 2),
                               round(min(o, c) - abs(rng.gauss(0, 20)), 2), round(c, 2)))
            price = o
        return list(reversed(past)) + recent

    async def fetch(self, tf: TF, bars: int) -> list[Candle]:
        m1 = self._ensure()
        if tf not in self._cache:
            if tf is TF.W1:
                self._cache[tf] = self._weekly(m1)
            else:
                self._cache[tf] = m1 if tf is TF.M1 else resample(m1, tf)
        now = self.end_ts or time.time()
        closed = [c for c in self._cache[tf] if c.ts + tf.seconds <= now]
        return closed[-bars:]


class MockTicks(TickSource):
    name = "mock"
    is_mock = True

    def __init__(self, market: MockMarket, tps: float = 4.0, spread: float = 0.30,
                 fail_after_s: float | None = None):
        self.market = market
        self.tps = tps
        self.spread = spread
        self.fail_after_s = fail_after_s           # for failover testing

    async def stream(self) -> AsyncIterator[Tick]:
        from .base import AdapterError
        started = time.time()
        rng = self.market.rng
        while True:
            if self.fail_after_s is not None and time.time() - started > self.fail_after_s:
                raise AdapterError("mock: simulated disconnect")
            now = time.time()
            if self.market.ignore_hours or is_market_open(now):
                sigma = 0.55 * self.market._vol(now) / math.sqrt(60 * self.tps)
                self.market.price += self.market.drift / (60 * self.tps) + rng.gauss(0, sigma)
                mid = round(self.market.price, 2)
                yield Tick(now, mid, round(mid - self.spread / 2, 2), round(mid + self.spread / 2, 2), self.name)
            await asyncio.sleep(1.0 / self.tps)
