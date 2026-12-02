"""Snapshot cache + pub/sub bus. Redis when REDIS_URL is set, in-memory otherwise.

If Redis becomes unreachable, reads/writes transparently fall back to the
in-process store so the API keeps serving the last good data.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

log = logging.getLogger("cache")


class MemoryStore:
    def __init__(self) -> None:
        self._d: dict[str, tuple[float | None, str]] = {}
        self._subs: dict[str, set[asyncio.Queue]] = {}

    async def get(self, key: str) -> str | None:
        v = self._d.get(key)
        if v is None:
            return None
        exp, data = v
        if exp is not None and time.time() > exp:
            self._d.pop(key, None)
            return None
        return data

    async def set(self, key: str, value: str, ttl: float | None = None) -> None:
        self._d[key] = (time.time() + ttl if ttl else None, value)

    async def publish(self, channel: str, message: str) -> None:
        for q in list(self._subs.get(channel, ())):
            if q.full():
                try:
                    q.get_nowait()                 # drop oldest for a slow internal subscriber
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(message)

    async def subscribe(self, channel: str) -> AsyncIterator[str]:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.setdefault(channel, set()).add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs[channel].discard(q)

    async def ping(self) -> bool:
        return True


class Store:
    """Facade: Redis primary, memory fallback (also used for pub/sub when Redis is absent)."""

    def __init__(self, redis_url: str = ""):
        self.mem = MemoryStore()
        self.redis = None
        self._redis_down_until = 0.0
        if redis_url:
            import redis.asyncio as aioredis
            self.redis = aioredis.from_url(redis_url, decode_responses=True,
                                           socket_timeout=2, socket_connect_timeout=2,
                                           health_check_interval=15)

    @property
    def backend(self) -> str:
        return "redis" if self.redis is not None and time.time() >= self._redis_down_until else "memory"

    def _redis_ok(self) -> bool:
        return self.redis is not None and time.time() >= self._redis_down_until

    def _redis_failed(self, e: Exception) -> None:
        log.warning("redis unavailable, using memory fallback: %r", e)
        self._redis_down_until = time.time() + 10

    async def get_json(self, key: str) -> Any | None:
        raw = None
        if self._redis_ok():
            try:
                raw = await self.redis.get(key)
            except Exception as e:                 # noqa: BLE001 - any redis failure → fallback
                self._redis_failed(e)
        if raw is None:
            raw = await self.mem.get(key)
        return json.loads(raw) if raw else None

    async def get_raw(self, key: str) -> str | None:
        if self._redis_ok():
            try:
                raw = await self.redis.get(key)
                if raw is not None:
                    return raw
            except Exception as e:                 # noqa: BLE001
                self._redis_failed(e)
        return await self.mem.get(key)

    async def set_json(self, key: str, value: Any, ttl: float | None = None) -> None:
        raw = json.dumps(value, separators=(",", ":"))
        await self.mem.set(key, raw, ttl)          # always keep a local last-good copy
        if self._redis_ok():
            try:
                await self.redis.set(key, raw, ex=int(ttl) if ttl else None)
            except Exception as e:                 # noqa: BLE001
                self._redis_failed(e)

    async def publish(self, channel: str, value: Any) -> None:
        raw = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
        if self.redis is not None:
            if self._redis_ok():
                try:
                    await self.redis.publish(channel, raw)
                    return
                except Exception as e:             # noqa: BLE001
                    self._redis_failed(e)
        await self.mem.publish(channel, raw)

    async def subscribe(self, channel: str) -> AsyncIterator[str]:
        if self.redis is None:
            async for m in self.mem.subscribe(channel):
                yield m
            return
        while True:                                # resubscribe forever on redis errors
            try:
                ps = self.redis.pubsub()
                await ps.subscribe(channel)
                async for msg in ps.listen():
                    if msg.get("type") == "message":
                        yield msg["data"]
            except asyncio.CancelledError:
                raise
            except Exception as e:                 # noqa: BLE001
                self._redis_failed(e)
                await asyncio.sleep(2)

    async def ping(self) -> bool:
        if self.redis is None:
            return True
        try:
            return bool(await self.redis.ping())
        except Exception:                          # noqa: BLE001
            return False
