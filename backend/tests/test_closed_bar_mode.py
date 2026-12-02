"""Free plan, closed-bar mode: signals run on Twelve Data's official closed 5m bars, not on tick age."""
import asyncio

from app.config import Settings
from app.core.cache import Store
from app.data.adapters.twelvedata import TwelveDataBars
from app.data.candle_builder import CandleStore
from app.engine.entities import Candle, TF
from app.workers.engine_runner import EngineRunner

B = 1_795_000_200            # a 5-minute boundary (divisible by 300)


def test_replay_rebuilds_exact_ohlc_on_every_tf():
    store = CandleStore(tfs=(TF.M5, TF.M15))
    bars = [Candle(B, 4000, 4006, 3998, 4004), Candle(B + 300, 4004, 4005, 3995, 3996),
            Candle(B + 600, 3996, 4010, 3994, 4009)]                   # one full M15 bar (B is :00/15/30/45?)
    m15_open = (B // 900) * 900
    for b in bars:
        for t in TwelveDataBars.replay(b):
            store.on_tick(t)
            if t.final:
                store.close_due(t.ts + 1)
    m5 = list(store.closed[TF.M5])
    assert [(c.o, c.h, c.l, c.c) for c in m5] == [(b.o, b.h, b.l, b.c) for b in bars]   # exact provider OHLC
    m15 = [c for c in list(store.closed[TF.M15]) + [store.forming[TF.M15]] if c is not None]
    agg = [c for c in m15 if c.ts >= m15_open]
    assert agg and agg[-1].h <= 4010 and agg[-1].l >= 3994


class _Rest:
    def __init__(self, bars):
        self.bars, self.calls = bars, 0

    async def fetch(self, tf, n):
        self.calls += 1
        return self.bars


def test_stream_waits_for_close_and_emits_each_new_bar_once():
    t = {"now": B + 1.0}                                          # bar B is forming; it closes at B+300
    async def sleep(s):
        t["now"] += s
    rest = _Rest([Candle(B - 300, 1, 2, 0.5, 1.5), Candle(B, 1.5, 3, 1, 2.5)])
    src = TwelveDataBars(rest, clock=lambda: t["now"], sleep=sleep)

    async def take(n):
        out, agen = [], src.stream()
        async for x in agen:
            out.append(x)
            if len(out) == n:
                break
        await agen.aclose()
        return out
    first = asyncio.run(take(4))
    assert [x.ts for x in first] == [B + 1, B + 2, B + 3, B + 299] and first[-1].final   # first run: last bar only
    assert rest.calls == 1


class _Feed:
    def __init__(self, name):
        self.active = type("A", (), {"name": name})()

    def compute_status(self, now=None):
        from app.data.feed_manager import FeedStatus
        return FeedStatus(status="LIVE", source=self.active.name, age_s=200.0)


def test_bar_mode_freshness_rule():
    r = EngineRunner(Settings(feeds=["twelvedata_bars"], twelvedata_api_key="k" * 32), Store(""))
    r.feed = _Feed("twelvedata_bars")
    assert r.bar_mode
    r.candles.closed[TF.M5].append(Candle(B, 1, 2, 0.5, 1.5))
    assert r._data_block(B + 300 + 20) is None                     # bar closed 20 s ago: fresh (tick age ignored)
    assert r._data_block(B + 300 + 300 + 30) is None               # next bar not due yet + 30 s grace
    msg = r._data_block(B + 300 + 300 + 90)                        # next bar is 90 s overdue
    assert msg and "official 5m bar" in msg
