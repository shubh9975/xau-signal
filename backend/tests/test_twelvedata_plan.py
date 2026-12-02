import asyncio

import pytest

from app.config import Settings
from app.data.adapters.twelvedata import CreditLimiter
from app.main import create_app

PROD = dict(environment="production", feeds=["twelvedata_poll"], allow_mock_fallback=False,
            twelvedata_api_key="k", cors_origins=["https://app.example.com"], client_ip_header="true-client-ip")


def test_plan_defaults():
    g = Settings(_env_file=None)
    assert (g.twelvedata_plan, g.td_poll_s, g.td_credits_per_min, g.td_close_reconcile) == ("grow", 6.0, 55, True)
    b = Settings(_env_file=None, twelvedata_plan="basic")
    assert b.td_poll_s == 180.0 and not b.td_close_reconcile           # ≈ 480 polls + 151 others < 800/day
    assert Settings(_env_file=None, poll_interval_s=20).td_poll_s == 20


def test_limiter_never_exceeds_plan_per_minute():
    now, slept = [0.0], []

    async def fake_sleep(d):
        slept.append(d)
        now[0] += d

    lim = CreditLimiter(8, clock=lambda: now[0], sleep=fake_sleep)

    async def run():
        stamps = []
        for _ in range(20):
            await lim.acquire()
            stamps.append(now[0])
        return stamps

    stamps = asyncio.run(run())
    for t in stamps:                                                      # any 60 s window ≤ 7 calls
        assert sum(1 for u in stamps if t <= u < t + 60) <= 7
    assert slept                                                          # it waited instead of 429-ing


@pytest.mark.parametrize("over,msg", [
    ({"twelvedata_plan": "basic"}, "development only"),
    ({"feeds": ["twelvedata_ws", "twelvedata_poll"]}, "needs TWELVEDATA_PLAN=pro"),
    ({"poll_interval_s": 1.0}, "credits/min"),
])
def test_production_refuses_unsafe_twelvedata_setup(over, msg):
    with pytest.raises(RuntimeError, match=msg):
        create_app(Settings(_env_file=None, **{**PROD, **over}))


@pytest.mark.parametrize("over", [{}, {"twelvedata_plan": "pro", "feeds": ["twelvedata_ws", "twelvedata_poll"]}])
def test_production_accepts_grow_and_pro(over):
    create_app(Settings(_env_file=None, **{**PROD, **over}))


def test_close_reconcile_replaces_poll_bars_with_true_ohlc():
    from app.data.adapters.base import HistorySource
    from app.engine.entities import Candle, TF
    from app.core.cache import Store
    from app.workers.engine_runner import EngineRunner

    class Truth(HistorySource):
        name = "twelvedata_rest"
        calls: list = []

        async def fetch(self, tf, n):
            self.calls.append(tf)
            return [Candle(0, 10.0, 15.0, 5.0, 12.0)]                       # true wick the polls missed

    class Feed:
        class active:  # noqa: N801
            name = "twelvedata_poll"

    async def run():
        r = EngineRunner(Settings(_env_file=None, feeds=["twelvedata_poll"], twelvedata_api_key="k"), Store(""))
        r.history, r.feed = Truth(), Feed()
        r.candles.closed[TF.M5].append(Candle(0, 10.0, 12.5, 9.5, 12.0))   # polled bar: wicks clipped
        published = []

        async def pub(tfs):
            published.extend(tfs)
        r._publish_closed = pub
        import app.workers.engine_runner as er
        orig, er.asyncio.sleep = er.asyncio.sleep, lambda s: orig(0)
        try:
            await r._reconcile_closed([TF.M1, TF.M5])
        finally:
            er.asyncio.sleep = orig
        return r, published

    r, published = asyncio.run(run())
    c = r.candles.closed[TF.M5][-1]
    assert (c.h, c.l) == (15.0, 5.0) and published == [TF.M5] and TF.M1 not in Truth.calls
