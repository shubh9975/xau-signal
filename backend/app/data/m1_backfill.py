"""v5.25.4 on-demand M1 backfill (Twelve Data, 1 credit per call).

M1 is NOT polled continuously. When price is at a zone (the live ladder's `at_zone_now`) and the cached M1 series is older than
`stale_s`, ONE `/time_series?interval=1min` call replaces the cache with the latest `bars` closed 1-minute bars. M5 polling,
LIVE_MID_POLLS and the credit budget are untouched: before every backfill the daily budget is checked and the backfill is SKIPPED
(with a log line) unless the credits left cover every remaining M5 close of the UTC day plus the reserve.

The CandleStore's own M1 series is synthesised from replayed M5 ticks (`TwelveDataBars.replay`), so it is never used here:
this cache holds only real provider bars. Every backfill and skip is logged and counted so thinness can be measured.
"""
from __future__ import annotations

import logging
import time
from typing import Awaitable, Callable

from app.engine.entities import Candle, TF
from app.engine.structure import atr_series, reference_atr

log = logging.getLogger("m1backfill")

M5_S = TF.M5.seconds


class M1Backfill:
    def __init__(self, fetch: Callable[[TF, int], Awaitable[list[Candle]]],
                 credits_left: Callable[[], int | None], clock: Callable[[], float] = time.time,
                 bars: int = 120, stale_s: float = 300.0, reserve: int = 20, max_age_s: float = 3600.0,
                 retry_s: float = 60.0, market_open: Callable[[float], bool] = lambda ts: True):
        self.fetch, self.credits_left, self.clock = fetch, credits_left, clock
        self.n, self.stale_s, self.reserve, self.max_age_s, self.retry_s = bars, stale_s, reserve, max_age_s, retry_s
        self.market_open = market_open
        self.bars: list[Candle] = []
        self.in_flight = False
        self.next_try = 0.0
        self.atr: float | None = None
        self.stats = {"calls": 0, "bars_fetched": 0, "skipped_low_credits": 0, "skipped_not_at_zone": 0, "errors": 0,
                      "last_fetch_ts": None, "last_bars": 0, "newest_age_s": None, "atr": None, "credits_before": None}

    # ---- cache -------------------------------------------------------------------------------------------------------------
    def newest_age(self, now: float) -> float | None:
        """Seconds since the newest cached M1 bar CLOSED (None = empty cache)."""
        return None if not self.bars else now - (self.bars[-1].ts + TF.M1.seconds)

    def candles(self, now: float) -> list[Candle]:
        """The closed cached bars, or [] when the cache is empty or older than `max_age_s` (a sweep must not live on past its hour
        because the cache stopped refreshing: bar-count ages are only honest on a fresh series)."""
        age = self.newest_age(now)
        if age is None or age > self.max_age_s:
            return []
        return [c for c in self.bars if c.ts + TF.M1.seconds <= now]

    # ---- decision ----------------------------------------------------------------------------------------------------------
    def credits_ok(self, now: float) -> bool:
        left = self.credits_left()
        if left is None:                                         # no daily budget on this plan: the per-minute limiter governs
            return True
        bars_left = (86400 - now % 86400) / M5_S                 # M5 closes still to come today (same formula as the M5 poller)
        return left > bars_left + self.reserve

    def decide(self, at_zone: bool, now: float) -> str:
        """'fetch' or the reason it will not: not_at_zone | fresh | in_flight | backoff | market_closed | low_credits."""
        if not at_zone:
            return "not_at_zone"
        if self.in_flight:
            return "in_flight"
        age = self.newest_age(now)
        if age is not None and age <= self.stale_s:
            return "fresh"
        if now < self.next_try:
            return "backoff"
        if not self.market_open(now):
            return "market_closed"
        if not self.credits_ok(now):
            return "low_credits"
        return "fetch"

    async def refresh(self, at_zone: bool, now: float | None = None) -> str:
        now = self.clock() if now is None else now
        why = self.decide(at_zone, now)
        if why == "not_at_zone":
            self.stats["skipped_not_at_zone"] += 1
        elif why == "low_credits":
            self.stats["skipped_low_credits"] += 1
            log.warning("m1 backfill SKIPPED: credits left %s do not cover the remaining M5 closes + reserve %d "
                        "(M1 never starves M5)", self.credits_left(), self.reserve)
        if why != "fetch":
            return why
        self.in_flight = True
        before = self.credits_left()
        try:
            rows = await self.fetch(TF.M1, self.n)
        except Exception as e:                                   # AdapterError / RateLimited / network: back off, never crash the loop
            self.stats["errors"] += 1
            self.next_try = now + self.retry_s
            log.warning("m1 backfill failed (%s: %s); retry in %.0fs", type(e).__name__, e, self.retry_s)
            return "error"
        finally:
            self.in_flight = False
        rows = sorted((c for c in rows if c.ts + TF.M1.seconds <= now and self.market_open(c.ts)), key=lambda c: c.ts)[-self.n:]   # closed bars only
        after = self.credits_left()
        first = self.stats["calls"] == 0
        self.bars = rows
        self.stats["calls"] += 1
        self.stats["bars_fetched"] += len(rows)
        self.stats.update(last_fetch_ts=now, last_bars=len(rows), newest_age_s=self.newest_age(now), credits_before=before)
        self.atr = reference_atr(atr_series(rows)) if len(rows) >= 15 else None
        self.stats["atr"] = None if self.atr is None else round(self.atr, 3)
        log.info("m1 backfill: bars=%d credits_used=%s newest_bar_age_s=%s atr_m1=%s%s", len(rows),
                 (before - after) if before is not None and after is not None else 1,
                 None if self.newest_age(now) is None else round(self.newest_age(now), 1), self.stats["atr"],
                 "  (FIRST backfill: validate the $0.25 floor / 0.5 ATR tolerance against this ATR)" if first else "")
        return "fetched"
