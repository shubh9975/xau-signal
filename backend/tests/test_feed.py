"""Reliability tests: failover, stall detection, primary restore, tick validation."""
import asyncio
import time

import pytest

from app.data.adapters.base import AdapterError, TickSource
from app.data.feed_manager import FeedManager
from app.data.ticks import Tick, TickValidator


class Scripted(TickSource):
    def __init__(self, name, fail_after=None, silent=False, tps=50):
        self.name, self.fail_after, self.silent, self.tps = name, fail_after, silent, tps
        self.connects = 0

    async def stream(self):
        self.connects += 1
        t0 = time.time()
        while True:
            if self.silent:
                await asyncio.sleep(3600)
            if self.fail_after is not None and time.time() - t0 > self.fail_after:
                raise AdapterError(f"{self.name} dropped")
            yield Tick(time.time(), 4000.0, 3999.85, 4000.15, self.name)
            await asyncio.sleep(1 / self.tps)


def make(sources, **kw):
    got = []
    fm = FeedManager(sources, on_tick=lambda t: got.append(t.source), ignore_market_hours=True,
                     backoff_base_s=0.01, backoff_max_s=0.05, circuit_failures=1,
                     circuit_cooldown_s=0.3, **kw)
    return fm, got


async def run_for(fm, seconds):
    task = asyncio.create_task(fm.run())
    await asyncio.sleep(seconds)
    fm.stop()
    await asyncio.wait_for(task, 2)


async def test_failover_to_fallback_on_disconnect():
    primary = Scripted("primary", fail_after=0.2)
    fallback = Scripted("fallback")
    fm, got = make([primary, fallback], restore_primary_after_s=999)
    await run_for(fm, 0.6)
    assert "primary" in got and "fallback" in got
    assert fm.compute_status().status == "DEGRADED"          # fallback is active


async def test_stall_is_detected_and_fails_over():
    primary = Scripted("primary", silent=True)
    fallback = Scripted("fallback")
    fm, got = make([primary, fallback], stall_reconnect_s=0.2, restore_primary_after_s=999)
    await run_for(fm, 0.7)
    assert got and set(got) == {"fallback"}


async def test_primary_is_restored():
    primary = Scripted("primary", fail_after=0.1)
    fallback = Scripted("fallback")
    fm, got = make([primary, fallback], restore_primary_after_s=0.4)
    await run_for(fm, 1.6)
    assert primary.connects >= 2                              # retried after cooldown
    assert got.count("primary") > 0 and got.count("fallback") > 0


async def test_stale_status_without_ticks():
    fm, _ = make([Scripted("p", silent=True)], stale_after_s=0.1)
    assert fm.compute_status().status == "STALE"


def test_validator_rejects_bad_ticks_and_accepts_confirmed_gap():
    v = TickValidator()
    now = time.time()
    assert v.accept(Tick(now, 4000.0), now)
    assert not v.accept(Tick(now, float("nan")), now)
    assert not v.accept(Tick(now, 4000.0, bid=4001.0, ask=4000.0), now)   # crossed
    assert not v.accept(Tick(now - 10, 4000.0), now)                       # out of order
    assert not v.accept(Tick(now, 4100.0), now)                            # 2.5% spike
    assert v.accept(Tick(now, 4000.5), now)
    # a real gap: 3 agreeing ticks at the new level are accepted
    assert not v.accept(Tick(now, 4080.0), now)
    assert not v.accept(Tick(now, 4080.3), now)
    assert v.accept(Tick(now, 4080.1), now)
