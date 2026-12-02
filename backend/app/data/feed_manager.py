"""Resilient tick feed: failover, exponential backoff, heartbeat watchdog, circuit breakers.

Sources are tried in priority order. A source is abandoned when it raises, or
when it goes silent for `stall_reconnect_s` while the market is open. While on a
fallback, the primary is retried every `restore_primary_after_s`.
Data status (what users see):
    LIVE           primary feed, fresh ticks
    DEGRADED       fallback feed active, or ticks are late
    STALE          no valid tick for `stale_after_s`: UI greys out every setup
    MARKET_CLOSED  weekend / daily break (distinct from STALE, no false alarms)
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.context.market_hours import is_market_open

from .adapters.base import AdapterError, FatalAdapterError, RateLimited, TickSource
from .ticks import Tick, TickValidator

log = logging.getLogger("feed")


@dataclass
class Circuit:
    failures: int = 0
    open_until: float = 0.0
    cooldown: float = 30.0

    def allow(self, now: float) -> bool:
        return now >= self.open_until

    def record_failure(self, now: float, threshold: int, base_cooldown: float, fatal: bool = False,
                       retry_after: float | None = None) -> None:
        self.failures += 1
        if retry_after:
            self.open_until = now + retry_after
        elif fatal:
            self.open_until = now + max(300.0, base_cooldown)
        elif self.failures >= threshold:                  # 30s, 60s, 120s … capped at 10 min
            self.open_until = now + min(base_cooldown * 2 ** (self.failures - threshold), 600.0)

    def record_success(self) -> None:
        self.failures = 0
        self.open_until = 0.0


@dataclass
class FeedStatus:
    status: str = "STARTING"
    source: str | None = None
    last_tick_ts: float | None = None
    age_s: float | None = None
    is_mock: bool = False
    reconnects: int = 0
    rejected_ticks: int = 0
    message: str = ""
    circuits: dict[str, float] = field(default_factory=dict)
    streaming: bool = False              # push feed (WebSocket / HTTP stream) vs REST polling

    def as_dict(self) -> dict:
        return {"status": self.status, "source": self.source, "last_tick_ts": self.last_tick_ts,
                "age_s": None if self.age_s is None else round(self.age_s, 1), "is_mock": self.is_mock,
                "reconnects": self.reconnects, "rejected_ticks": self.rejected_ticks,
                "message": self.message, "streaming": self.streaming}


class FeedManager:
    def __init__(self, sources: list[TickSource], on_tick: Callable[[Tick], Awaitable[None] | None],
                 on_switch: Callable[[str | None, str], Awaitable[None] | None] | None = None, *,
                 stall_reconnect_s: float = 20.0, degraded_after_s: float = 10.0,
                 stale_after_s: float = 30.0, backoff_base_s: float = 0.5, backoff_max_s: float = 30.0,
                 circuit_failures: int = 3, circuit_cooldown_s: float = 30.0,
                 restore_primary_after_s: float = 120.0, ignore_market_hours: bool = False):
        if not sources:
            raise ValueError("at least one tick source is required")
        self.sources = sources
        self.on_tick = on_tick
        self.on_switch = on_switch
        self.stall = stall_reconnect_s
        self.degraded_after = degraded_after_s
        self.stale_after = stale_after_s
        self.backoff_base = backoff_base_s
        self.backoff_max = backoff_max_s
        self.cb_threshold = circuit_failures
        self.cb_cooldown = circuit_cooldown_s
        self.restore_after = restore_primary_after_s
        self.ignore_hours = ignore_market_hours
        self.circuits = {s.name: Circuit(cooldown=circuit_cooldown_s) for s in sources}
        self.validator = TickValidator()
        self.state = FeedStatus()
        self.active: TickSource | None = None
        self._attempt = 0
        self._stop = asyncio.Event()

    # ------------------------------------------------------------------
    def market_open(self, now: float) -> bool:
        return self.ignore_hours or is_market_open(now)

    def compute_status(self, now: float | None = None) -> FeedStatus:
        now = now or time.time()
        s = self.state
        s.age_s = None if s.last_tick_ts is None else now - s.last_tick_ts
        s.rejected_ticks = self.validator.rejected
        s.circuits = {k: max(0.0, c.open_until - now) for k, c in self.circuits.items()}
        if not self.market_open(now):
            s.status, s.message = "MARKET_CLOSED", "Gold market is closed"
        elif s.last_tick_ts is None or (s.age_s or 0) > self.stale_after:
            s.status = "STALE"
            s.message = "No live price: setups are paused until the feed recovers"
        elif self.active is not None and self.active is not self.sources[0]:
            s.status, s.message = "DEGRADED", f"Running on fallback feed ({self.active.name})"
        elif (s.age_s or 0) > self.degraded_after:
            s.status, s.message = "DEGRADED", "Price updates are delayed"
        else:
            s.status, s.message = "LIVE", ""
        s.source = self.active.name if self.active else s.source
        s.streaming = bool(s.source) and not str(s.source).endswith("_poll")
        s.is_mock = bool(self.active and self.active.is_mock)
        return s

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------
    async def run(self) -> None:
        while not self._stop.is_set():
            now = time.time()
            src = next((s for s in self.sources if self.circuits[s.name].allow(now)), None)
            if src is None:
                wake = min(c.open_until for c in self.circuits.values())
                await self._sleep(max(0.5, wake - now))
                continue
            await self._consume(src)
            if self._stop.is_set():
                break
            self.state.reconnects += 1
            delay = min(self.backoff_max, self.backoff_base * (2 ** self._attempt))
            self._attempt = min(self._attempt + 1, 10)
            await self._sleep(random.uniform(0, delay))          # full jitter

    async def _consume(self, src: TickSource) -> None:
        prev = self.active.name if self.active else None
        self.active = src
        if prev != src.name:
            log.warning("feed switch %s -> %s", prev, src.name)
            self.validator.reset()                               # new source = new baseline
            if self.on_switch:
                r = self.on_switch(prev, src.name)
                if asyncio.iscoroutine(r):
                    await r
        started = time.time()
        healthy_since: float | None = None
        agen = src.stream()
        cb = self.circuits[src.name]
        try:
            while not self._stop.is_set():
                timeout = self.stall if self.market_open(time.time()) else 60.0
                try:
                    tick = await asyncio.wait_for(agen.__anext__(), timeout=timeout)
                except asyncio.TimeoutError:
                    if not self.market_open(time.time()):
                        continue                                 # closed market: silence is normal
                    raise AdapterError(f"{src.name}: no tick for {timeout:.0f}s")
                except StopAsyncIteration:
                    raise AdapterError(f"{src.name}: stream ended")
                now = time.time()
                if not self.validator.accept(tick, now):
                    continue
                self.state.last_tick_ts = tick.rx if tick.rx is not None else tick.ts
                if healthy_since is None:
                    healthy_since = now
                elif now - healthy_since > 30:
                    cb.record_success()
                    self._attempt = 0
                r = self.on_tick(tick)
                if asyncio.iscoroutine(r):
                    await r
                # on a fallback: periodically give the primary another chance
                if src is not self.sources[0] and now - started > self.restore_after \
                        and self.circuits[self.sources[0].name].allow(now):
                    log.info("retrying primary feed %s", self.sources[0].name)
                    return
        except RateLimited as e:
            log.warning("%s rate limited: %s", src.name, e)
            cb.record_failure(time.time(), self.cb_threshold, self.cb_cooldown, retry_after=e.retry_after)
        except FatalAdapterError as e:
            log.error("%s fatal: %s", src.name, e)
            self.state.message = str(e)
            cb.record_failure(time.time(), self.cb_threshold, self.cb_cooldown, fatal=True)
        except AdapterError as e:
            log.warning("%s error: %s", src.name, e)
            cb.record_failure(time.time(), self.cb_threshold, self.cb_cooldown)
        except asyncio.CancelledError:
            raise
        except Exception:                                        # never let the feed loop die
            log.exception("%s unexpected error", src.name)
            cb.record_failure(time.time(), self.cb_threshold, self.cb_cooldown)
        finally:
            try:
                await agen.aclose()
            except Exception:
                pass

    async def _sleep(self, s: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=s)
        except asyncio.TimeoutError:
            pass
