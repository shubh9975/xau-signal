"""v5.16: live forming candles on the Basic plan by REST polling (never faked as a WebSocket)."""
import asyncio

from app.config import Settings
from app.core.cache import Store
from app.data.adapters.twelvedata import CreditLimiter, TwelveDataBars
from app.data.candle_builder import CandleStore
from app.data.feed_manager import FeedManager
from app.data.ticks import TickValidator
from app.engine.entities import Candle, TF
from app.workers.engine_runner import EngineRunner

B = 1_795_000_200            # a 5-minute boundary (divisible by 300)


class _Rest:
    """fetch_live = 1 credit, returns (closed bars, forming bar)."""
    def __init__(self, closed, forming, daily_budget=0):
        self.closed, self.forming, self.calls = closed, forming, 0
        self.limiter = CreditLimiter(8, daily_budget=daily_budget)

    async def fetch_live(self, tf, n):
        self.calls += 1
        await self.limiter.acquire()
        return self.closed, self.forming


def _take(src, n):
    async def go():
        out, agen = [], src.stream()
        async for x in agen:
            out.append(x)
            if len(out) == n:
                break
        await agen.aclose()
        return out
    return asyncio.run(go())


def test_first_poll_is_immediate_and_gives_a_forming_candle():
    t = {"now": B + 100.0}
    async def sleep(s):
        t["now"] += s
    rest = _Rest([Candle(B - 300, 1, 2, 0.5, 1.5)], Candle(B, 1.5, 3, 1, 2.5))
    src = TwelveDataBars(rest, clock=lambda: t["now"], sleep=sleep, live_forming=True, market_open=lambda x: True)
    ticks = _take(src, 8)
    assert t["now"] == B + 100.0 and rest.calls == 1                 # no wait for the next 5m close
    forming = ticks[-4:]
    assert [x.mid for x in forming] == [1.5, 1, 3, 2.5] and forming[-1].poll_end   # o, l, h, latest close
    assert all(x.ts == B + 0.5 and x.rx == B + 100.0 for x in forming)   # inside its bar; rx = receipt time


def test_forming_candle_is_rebuilt_on_every_tf_and_closed_replay_is_not_rejected():
    """A mid-bar poll then the close poll for the SAME bar must give exact provider OHLC (no out-of-order drop)."""
    store, val = CandleStore(tfs=(TF.M5, TF.M15)), TickValidator()
    def feed(ts):
        for t in ts:
            if val.accept(t, B + 10_000):
                store.on_tick(t)
                if t.final:
                    store.close_due(t.ts + 1)
    feed(TwelveDataBars.forming_ticks(Candle(B, 4000, 4006, 3997, 4004), rx=B + 150))        # mid-bar poll
    f = store.forming[TF.M5]
    assert (f.o, f.h, f.l, f.c) == (4000, 4006, 3997, 4004)
    feed(TwelveDataBars.replay(Candle(B, 4000, 4009, 3995, 4001), rx=B + 304))               # close poll: final OHLC
    c = store.closed[TF.M5][-1]
    assert (c.ts, c.o, c.h, c.l, c.c) == (B, 4000, 4009, 3995, 4001) and val.rejected == 0


def test_credit_math_basic_plan_stays_under_800():
    per_bar = 2                                   # 1 close poll + 1 mid poll
    open_bars = 23 * 12                           # gold is open ~23 h per weekday
    assert per_bar * open_bars == 552 and per_bar * open_bars + 42 + 7 < 750   # + 4-hourly reconcile + startup


def test_mid_polls_stop_when_credits_would_not_cover_the_closes():
    rest = _Rest([], None, daily_budget=750)
    src = TwelveDataBars(rest, live_forming=True)
    now = (B // 86400) * 86400 + 3600                                # 01:00 UTC: 276 bars still to come
    rest.limiter.used_today = 10
    assert src._mid_affordable(now)
    rest.limiter.used_today = 750 - 100                              # only 100 credits left for ~276 bar closes
    assert not src._mid_affordable(now)


def test_stale_poll_blocks_new_entries_and_fresh_poll_does_not():
    s = Settings(feeds=["twelvedata_bars"], twelvedata_api_key="x", allow_mock_fallback=False)
    r = EngineRunner(s, Store.create(s) if hasattr(Store, "create") else Store())
    class _Src:
        name, live_forming, mid_polls, last_poll_ms, last_poll_kind, calls, is_mock = "twelvedata_bars", True, 1, 0, "mid", 1, False
    r.feed = FeedManager([_Src()], lambda t: None)
    r.feed.active = r.feed.sources[0]
    r.candles.closed[TF.M5].append(Candle(B, 1, 2, 0.5, 1.5))
    now = B + 300 + 10
    r.feed.state.last_tick_ts = now - 20
    assert r._data_block(now) is None                                # fresh poll, fresh closed bar: signals allowed
    r.feed.state.last_tick_ts = now - 400                            # older than max_forming_age_s (330)
    assert r._data_block(now) is not None                            # stale: blocked


def test_startup_history_call_primes_the_first_live_candle_with_zero_extra_credits():
    t = {"now": B + 100.0}
    async def sleep(s):
        t["now"] += s
    rest = _Rest([], None)
    src = TwelveDataBars(rest, clock=lambda: t["now"], sleep=sleep, live_forming=True, market_open=lambda x: True)
    src.primed = ([Candle(B - 300, 4000, 4004, 3998, 4002)], Candle(B, 4002, 4008, 4001, 4006), B + 95.0)
    ticks = _take(src, 8)
    assert rest.calls == 0 and t["now"] == B + 100.0                 # no API call, no wait
    assert ticks[-1].mid == 4006 and ticks[-1].poll_end and ticks[-1].rx == B + 95.0
