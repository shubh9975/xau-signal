"""Item 2 (credit budget on the basic plan) and item 3 (news embargo ±30 min)."""
import asyncio
from datetime import datetime, timezone

import httpx

from app.config import Settings
from app.context.news import NewsService
from app.core.cache import Store
from app.data.adapters.twelvedata import CreditLimiter, TwelveDataBars
from app.engine.entities import Candle
from app.engine.strategy_engine import Context, StrategyEngine
from app.workers.engine_runner import EngineRunner


def _ts(*a):
    return int(datetime(*a, tzinfo=timezone.utc).timestamp())


class _Rest:
    def __init__(self, clock):
        self.clock, self.n = clock, 0

    async def fetch(self, tf, n):
        self.n += 1
        t = int(self.clock()) // 300 * 300 - 300
        return [Candle(t, 1, 1, 1, 1)]


def test_no_bar_fetches_while_market_closed():
    sat = _ts(2026, 11, 21, 12, 0)                 # Saturday: gold closed all day
    src_calls = []
    now = [float(sat)]

    async def sleep(s):
        now[0] += s
        if now[0] > sat + 6 * 3600:
            raise asyncio.CancelledError

    rest = _Rest(lambda: now[0])
    src = TwelveDataBars(rest, clock=lambda: now[0], sleep=sleep)

    async def go():
        async for _ in src.stream():
            src_calls.append(1)
    try:
        asyncio.run(go())
    except asyncio.CancelledError:
        pass
    assert rest.n == 0 and not src_calls         # 6 h of Saturday: 0 credits


def test_one_fetch_per_open_bar_and_at_most_one_retry():
    wed = _ts(2026, 11, 18, 10, 0)                 # Wednesday, market open
    now = [float(wed)]

    async def sleep(s):
        now[0] += s
        if now[0] > wed + 3600 + 30:
            raise asyncio.CancelledError

    rest = _Rest(lambda: now[0])
    src = TwelveDataBars(rest, clock=lambda: now[0], sleep=sleep)

    async def go():
        async for _ in src.stream():
            pass
    try:
        asyncio.run(go())
    except asyncio.CancelledError:
        pass
    assert rest.n == 12                           # 12 bars an hour, 1 call each

    class _Late(_Rest):                           # provider never publishes the new bar
        async def fetch(self, tf, n):
            self.n += 1
            return [Candle(wed - 3600, 1, 1, 1, 1)]
    now[0] = float(wed)
    late = _Late(lambda: now[0])
    src = TwelveDataBars(late, clock=lambda: now[0], sleep=sleep)
    try:
        asyncio.run(_drain(src))
    except asyncio.CancelledError:
        pass
    assert late.n <= 2 * 12                       # worst case 2 calls per bar, never 3


async def _drain(src):
    async for _ in src.stream():
        pass


def test_resync_every_4h_on_basic():
    assert Settings(_env_file=None, twelvedata_plan="basic").td_reconcile_s == 14400
    assert Settings(_env_file=None, twelvedata_plan="grow").td_reconcile_s == 3600


def test_budget_used_up_is_said_on_screen_and_blocks_entries():
    key = "b" * 32
    r = EngineRunner(Settings(_env_file=None, feeds=["twelvedata_bars"], twelvedata_api_key=key), Store(""))
    lim = CreditLimiter.for_key(key, 8, 750)
    lim.used_today = 750
    msg = r._data_block(0)
    assert msg and "750/750" in msg and "05:30 IST" in msg
    assert r.credits() == {"used": 750, "budget": 750}
    lim.used_today = 300
    assert "budget" not in (r._data_block(0) or "")
    CreditLimiter._by_key.pop(key, None)


# ------------------------------------------------------------------ news embargo
EVENT = _ts(2026, 11, 20, 13, 30)                 # a High-impact US CPI release


def _news():
    def handler(req):
        return httpx.Response(200, json=[{"date": "2026-11-20 13:30:00", "country": "US", "currency": "USD",
                                          "event": "CPI YoY", "impact": "High"}])
    svc = NewsService("fmp", fmp_key="FAKEKEY123", block_window_min=30,
                      client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(svc.refresh())
    return svc


def _gate(svc, close_ts):
    risk = svc.risk(close_ts)
    ctx = Context(now=close_ts + 5, max_trigger_delay_s=120, news_block_from=risk["block_from"])
    return StrategyEngine()._entry_block("intraday", close_ts, close_ts - 900, ctx)


def test_signal_blocked_inside_30min_window():
    svc = _news()
    assert svc.enabled
    for mins in (-30, -16, -1, 0, 10, 29, 30):     # trigger closes this many minutes from the release
        b = _gate(svc, EVENT + mins * 60)
        assert b and "news" in b.lower(), mins


def test_signal_not_blocked_outside_window():
    svc = _news()
    for mins in (-45, -31, 31, 60):
        assert _gate(svc, EVENT + mins * 60) is None, mins


def test_embargo_off_without_key_is_flagged():
    svc = NewsService("none")
    assert not svc.enabled
    assert _gate(svc, EVENT) is None             # off → nothing blocked, so the screen must say so
