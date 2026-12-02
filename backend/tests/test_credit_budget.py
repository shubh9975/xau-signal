"""Daily Twelve Data credit budget: never run past the free plan's 800/day cap."""
import asyncio

import pytest

from app.config import Settings
from app.data.adapters.base import RateLimited
from app.data.adapters.twelvedata import CreditLimiter


def test_budget_blocks_then_resets_at_utc_midnight():
    t = {"wall": 10 * 86400 + 3600.0, "mono": 0.0}

    async def no_sleep(s):
        t["mono"] += s

    lim = CreditLimiter(1000, clock=lambda: t["mono"], sleep=no_sleep, daily_budget=3, wall=lambda: t["wall"])

    async def go():
        for _ in range(3):
            await lim.acquire()
        with pytest.raises(RateLimited) as e:
            await lim.acquire()
        assert "daily credit budget" in str(e.value) and e.value.retry_after >= 60
        t["wall"] = 11 * 86400 + 5.0                        # next UTC day
        await lim.acquire()
        assert lim.used_today == 1
    asyncio.run(go())


def test_plan_defaults():
    assert Settings(_env_file=None, twelvedata_plan="basic").td_daily_budget == 750
    assert Settings(_env_file=None, twelvedata_plan="grow").td_daily_budget == 0
    assert Settings(_env_file=None, twelvedata_plan="basic", td_daily_credit_budget=500).td_daily_budget == 500
