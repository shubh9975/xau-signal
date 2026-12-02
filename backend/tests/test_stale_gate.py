"""No new entries on stale/delayed prices or on a trigger candle that closed long ago."""
from app.config import Settings
from app.core.cache import Store
from app.data.feed_manager import FeedStatus
from app.engine.strategy_engine import Context, StrategyEngine
from app.workers.engine_runner import EngineRunner


def test_engine_entry_block_on_data_and_late_trigger():
    eng = StrategyEngine()
    assert eng._entry_block("intraday", 1000, 100, Context(now=1000)) is None
    assert "blocked" in eng._entry_block("intraday", 1000, 100, Context(now=1000, data_block="feed stale: blocked"))
    late = eng._entry_block("intraday", 1000, 100, Context(now=1000 + 600, max_trigger_delay_s=120))
    assert late and "too late" in late
    assert eng._entry_block("intraday", 1000, 100, Context(now=1000 + 600)) is None       # backtests: no delay rule


class _Feed:
    def __init__(self, st):
        self.st = st

    def compute_status(self, now=None):
        return self.st


def test_runner_blocks_on_stale_or_delayed_ticks():
    r = EngineRunner(Settings(feeds=["mock"], max_signal_tick_age_s=30), Store(""))
    assert "No live price feed" in r._data_block(0)                                          # no feed yet
    r.feed = _Feed(FeedStatus(status="LIVE", source="twelvedata_ws", age_s=2.0, streaming=True))
    assert r._data_block(0) is None
    r.feed = _Feed(FeedStatus(status="LIVE", source="twelvedata_poll", age_s=150.0, streaming=False))
    msg = r._data_block(0)
    assert msg and "REST polling (delayed)" in msg and "150s" in msg
    r.feed = _Feed(FeedStatus(status="STALE", source="twelvedata_ws", age_s=400.0, streaming=True))
    assert "STALE" in r._data_block(0)
    off = EngineRunner(Settings(feeds=["mock"], max_signal_tick_age_s=0), Store(""))
    off.feed = _Feed(FeedStatus(status="LIVE", source="twelvedata_poll", age_s=150.0))
    assert off._data_block(0) is None
