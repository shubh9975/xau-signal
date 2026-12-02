"""v5.25.8 (approved): bars that lie ENTIRELY in closed market hours (weekend / daily break) are never stored, so nothing reads them.
Partly open bars are kept; the mock feed that deliberately runs on weekends is exempt; ledgers are not touched."""
from datetime import datetime, timezone

import pytest

from app.config import Settings
from app.context.market_hours import bar_in_closed_market
from app.core.cache import Store
from app.data.candle_builder import BUILD_TFS, CandleStore
from app.data.m1_backfill import M1Backfill
from app.data.ticks import Tick
from app.engine.entities import Candle, TF
from app.workers.engine_runner import EngineRunner


def utc(y, mo, d, h=0, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp())


FRI, SAT, SUN, MON = (27, 28, 29, 30)                 # November 2026, New York = UTC-5: close Fri 22:00, open Sun 23:00 UTC


def bar(ts, px=3600.0):
    return Candle(ts, px, px + 1, px - 1, px)


def closed(ts, tf):
    return bar_in_closed_market(ts, tf.seconds)


@pytest.mark.parametrize("tf,ts,want", [
    (TF.M5, utc(2026, 11, FRI, 21, 55), False),       # last bar before the weekend
    (TF.M5, utc(2026, 11, FRI, 22, 0), True),
    (TF.M5, utc(2026, 11, SAT, 12, 0), True),
    (TF.M5, utc(2026, 11, SUN, 22, 55), True),
    (TF.M5, utc(2026, 11, SUN, 23, 0), False),        # the open
    (TF.M15, utc(2026, 11, 25, 22, 0), True),         # Wednesday daily break 17:00-18:00 New York
    (TF.M15, utc(2026, 11, 25, 23, 0), False),
    (TF.H1, utc(2026, 11, 25, 22, 0), True),
    (TF.H4, utc(2026, 11, FRI, 20, 0), False),        # partly open: kept
    (TF.H4, utc(2026, 11, SAT, 0, 0), True),
    (TF.H4, utc(2026, 11, SUN, 20, 0), False),
    (TF.D1, utc(2026, 11, SAT), True),
    (TF.D1, utc(2026, 11, SUN), False),               # opens 23:00 UTC
    (TF.D1, utc(2026, 11, FRI), False),
    (TF.W1, utc(2026, 11, 23), False),
    (TF.M5, utc(2026, 7, 3, 21, 0), True),            # summer (UTC-4): the Friday close is 21:00 UTC
    (TF.M5, utc(2026, 7, 3, 20, 55), False),
])
def test_only_bars_fully_outside_trading_hours_are_closed(tf, ts, want):
    assert closed(ts, tf) is want


def test_seed_and_forming_skip_closed_bars_and_a_store_without_the_rule_keeps_them():
    rows = [bar(utc(2026, 11, FRI, 21, 55)), bar(utc(2026, 11, SAT, 4, 0)), bar(utc(2026, 11, SUN, 23, 0))]
    s, plain = CandleStore(drop=bar_in_closed_market), CandleStore()
    s.seed(TF.M5, rows), plain.seed(TF.M5, rows)
    assert [c.ts for c in s.closed_list(TF.M5)] == [rows[0].ts, rows[2].ts] and len(plain.closed_list(TF.M5)) == 3
    s.seed_forming(TF.H1, bar(utc(2026, 11, SAT, 4, 0)))
    assert s.forming[TF.H1] is None
    s.seed_forming(TF.H1, bar(utc(2026, 11, FRI, 21, 0)))
    assert s.forming[TF.H1] is not None


def test_weekend_ticks_build_no_bars_but_finish_the_last_open_one():
    s = CandleStore(drop=bar_in_closed_market)
    last = utc(2026, 11, FRI, 21, 55)
    s.on_tick(Tick(last + 1, 3600.0))
    done = s.on_tick(Tick(utc(2026, 11, SAT, 4, 0) + 1, 3650.0))
    assert TF.M5 in done and TF.H1 in done and s.forming[TF.M5] is None
    for i in range(1, 50):
        s.on_tick(Tick(utc(2026, 11, SAT, 4, 0) + i * 300, 3650.0 + i))
    for tf in (TF.M1, TF.M5, TF.M15, TF.M30, TF.H1, TF.H4):
        assert not any(closed(c.ts, tf) for c in s.closed_list(tf)) and s.forming[tf] is None, tf
    assert [c.c for c in s.closed_list(TF.M5)] == [3600.0]
    s.on_tick(Tick(utc(2026, 11, SUN, 23, 0) + 1, 3610.0))
    assert s.forming[TF.M5].o == 3610.0


class _Src:
    """Provider history ending Saturday 04:30 UTC, flat while closed. Records what was asked for."""
    name = "twelvedata_rest"
    END = utc(2026, 11, SAT, 4, 30)

    def __init__(self):
        self.asked: dict[TF, int] = {}

    def rows(self, tf, n):
        self.asked[tf] = n
        n = min(n, 5000)
        end = self.END // tf.seconds * tf.seconds
        return [bar(end - (n - i) * tf.seconds) for i in range(n)]

    async def fetch(self, tf, n):
        return self.rows(tf, n)

    async def fetch_live(self, tf, n):
        return self.rows(tf, n), None


def runner(**kw):
    return EngineRunner(Settings(_env_file=None, **kw), Store(None))


async def test_history_load_keeps_a_full_depth_of_open_market_bars_only():
    r, src = runner(feeds=["twelvedata_bars"], twelvedata_api_key="k" * 8), _Src()
    r._build_histories = lambda: [src]
    await r.bootstrap()
    for tf in (TF.M5, TF.M15, TF.M30, TF.D1):
        got = r.candles.closed_list(tf)
        depth = 1500 if tf is TF.D1 else r.s.history_bars                          # D1 loads the deep zone history
        assert len(got) == depth, (tf, len(got))                                   # not shrunk by the filter
        assert not any(closed(c.ts, tf) for c in got), tf
        assert depth < src.asked[tf] <= 5000
    assert src.asked[TF.W1] == 600                                                 # W1 is never closed: unchanged request
    assert all(not closed(c.ts, TF.H1) for c in r.candles.closed_list(TF.H1)) and src.asked[TF.H1] == 5000


async def test_a_restart_just_before_the_monday_open_still_has_5m_history():
    r, src = runner(feeds=["twelvedata_bars"], twelvedata_api_key="k" * 8), _Src()
    src.END = utc(2026, 11, SUN, 22, 55)                                           # 49 h of weekend bars at the end
    r._build_histories = lambda: [src]
    await r.bootstrap()
    assert len(r.candles.closed_list(TF.M5)) == r.s.history_bars


def test_the_weekend_mock_feed_keeps_every_bar():
    r = runner(feeds=["mock"], allow_mock_fallback=True)
    assert r.candles.drop is None and r._request_bars(TF.M5, 500) == 500
    assert runner(feeds=["mock"], allow_mock_fallback=True, mock_ignore_market_hours=False).candles.drop is bar_in_closed_market
    assert set(BUILD_TFS) >= {TF.M1, TF.M5}


async def test_m1_backfill_drops_closed_market_rows():
    from app.context.market_hours import is_market_open
    now = utc(2026, 11, 25, 23, 5)                                                 # five minutes after the daily break

    async def fetch(tf, n):
        return [bar(now - (n - i) * 60) for i in range(n)]

    m = M1Backfill(fetch, lambda: 500, clock=lambda: now, market_open=is_market_open)
    assert await m.refresh(True, now) == "fetched"
    assert m.bars and all(is_market_open(c.ts) for c in m.bars) and len(m.bars) == 60
