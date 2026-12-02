"""Item 1: can a signal fire on the basic plan? Simulate one hour, second by second, through the REAL
freshness gate (EngineRunner._data_block) and the REAL late-trigger gate (StrategyEngine._entry_block)."""
import random

from app.config import Settings
from app.core.cache import Store
from app.data.feed_manager import FeedStatus
from app.engine.entities import Candle, TF
from app.engine.strategy_engine import Context, StrategyEngine
from app.workers.engine_runner import EngineRunner

H0 = 1_795_082_400          # an hour boundary (divisible by 3600)


class _Feed:
    def __init__(self, name, age_fn):
        self.active = type("A", (), {"name": name})()
        self.age_fn = age_fn
        self.now = 0

    def compute_status(self, now=None):
        return FeedStatus(status="LIVE", source=self.active.name, age_s=self.age_fn(now),
                          streaming=False)


def unblocked_seconds_bar_mode(delays):
    """twelvedata_bars: bar k (closing at H0+300k) arrives `delays[k]` s after its close."""
    r = EngineRunner(Settings(_env_file=None, feeds=["twelvedata_bars"], twelvedata_api_key="k" * 32), Store(""))
    r.feed = _Feed("twelvedata_bars", lambda now: 0.0)
    arrivals = [(H0 + 300 * k + delays[k], H0 + 300 * (k - 1)) for k in range(len(delays))]   # (arrive, bar open)
    ok = 0
    j = 0
    r.candles.closed[TF.M5].append(Candle(H0 - 300, 1, 1, 1, 1))          # last bar of the previous hour
    for t in range(H0, H0 + 3600):
        while j < len(arrivals) and arrivals[j][0] <= t:
            r.candles.closed[TF.M5].append(Candle(arrivals[j][1], 1, 1, 1, 1))
            j += 1
        ok += r._data_block(t) is None
    return ok


def unblocked_seconds_poll_180():
    """twelvedata_poll on basic: one price every 180 s, entries need a tick ≤ 30 s old."""
    r = EngineRunner(Settings(_env_file=None, feeds=["twelvedata_poll"], twelvedata_api_key="k" * 32), Store(""))
    r.feed = _Feed("twelvedata_poll", lambda now: (now - H0) % 180)
    return sum(r._data_block(t) is None for t in range(H0, H0 + 3600))


def test_bar_mode_entries_open_all_hour():
    rnd = random.Random(7)
    typical = [rnd.uniform(4, 25) for _ in range(13)]           # provider publishes 4–25 s after the close
    assert unblocked_seconds_bar_mode(typical) == 3600          # 60 / 60 minutes unblocked
    late = list(typical)
    late[6] = 200                                               # one bar arrives 3 min 20 s late
    blocked = 3600 - unblocked_seconds_bar_mode(late)
    assert 100 <= blocked <= 160                                # blocked only while that bar is overdue


def test_signal_at_bar_arrival_passes_the_late_trigger_rule():
    """A 15m trigger candle closing at :15 is evaluated when its last 5m bar arrives (~4–25 s later)."""
    eng = StrategyEngine()
    close = H0 + 900
    for d in (4, 25, 60):
        assert eng._entry_block("intraday", close, close - 900, Context(now=close + d, max_trigger_delay_s=120)) is None


def test_old_poll_mode_would_be_blocked_most_of_the_time():
    open_s = unblocked_seconds_poll_180()
    assert open_s == 31 * 20                                    # 31 s of every 180 s → 10.3 min per hour
