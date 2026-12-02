"""v5.15 review (20 Nov 2026): live candle sync on the Basic plan, and the two-shape trigger on 5m AND 15m."""
import asyncio
from datetime import datetime, timezone

from app.config import Settings
from app.core.cache import Store
from app.data.adapters.twelvedata import TwelveDataBars
from app.data.candle_builder import CandleStore
from app.engine.entities import Candle, Side, TF, Trigger
from app.engine.params import MODES
from app.engine.strategy_engine import StrategyEngine
from app.workers.engine_runner import CHART_TFS, EngineRunner
from tests.test_closed_bar_mode import _Feed
from tests.test_p1_gates import ZONE, _A

Q = 1_795_082_400                     # a UTC hour boundary, so also a :00 15m boundary


def _replay(store, bars):
    for b in bars:
        for t in TwelveDataBars.replay(b):
            store.on_tick(t)
            if t.final:
                store.close_due(t.ts + 1)


def _bars():
    """Six provider 5m bars: :00 … :25 → one complete 15m bar (:00) and the next one (:15) fully built."""
    px = [(4000, 4006, 3998, 4004), (4004, 4005, 3995, 3996), (3996, 4010, 3994, 4009),
          (4009, 4012, 4007, 4011), (4011, 4011.5, 4001, 4002), (4002, 4004, 3999, 4003)]
    return [Candle(Q + i * 300, *p) for i, p in enumerate(px)]


def test_5m_and_15m_bars_sit_on_the_utc_grid_with_exact_ohlc():
    store = CandleStore(tfs=(TF.M5, TF.M15))
    bars = _bars()
    _replay(store, bars)
    m5 = list(store.closed[TF.M5])
    assert [datetime.fromtimestamp(c.ts, timezone.utc).minute for c in m5] == [0, 5, 10, 15, 20, 25]
    m15 = [c for c in list(store.closed[TF.M15]) + [store.forming[TF.M15]] if c is not None]
    assert [datetime.fromtimestamp(c.ts, timezone.utc).minute for c in m15] == [0, 15]
    for c, grp in zip(m15, (bars[:3], bars[3:])):                      # exact aggregate of its three 5m bars
        assert (c.o, c.h, c.l, c.c) == (grp[0].o, max(b.h for b in grp), min(b.l for b in grp), grp[-1].c)


def test_bar_mode_pushes_the_forming_15m_candle_with_its_true_high_low():
    """Bar mode replays each provider 5m bar as 4 ticks in one burst; the tick pump forwards only the last (the
    close), so the browser could not see that bar's high/low on the forming 15m. Every chart TF is now pushed."""
    r = EngineRunner(Settings(feeds=["twelvedata_bars"], twelvedata_api_key="k" * 32), Store(""))
    r.feed = _Feed("twelvedata_bars")
    sent = []

    async def emit(kind, data):
        sent.append((kind, data))

    async def no_engine():
        return None
    r._emit, r.run_engine = emit, no_engine
    _replay(r.candles, _bars()[:5])                                  # 15m bar :15 is forming (two 5m bars in)
    asyncio.run(r._publish_closed([TF.M5]))
    ev = {d["tf"]: d for k, d in sent if k == "candle"}
    assert set(ev) == {tf.value for tf in CHART_TFS}
    f15 = ev["M15"]["forming"]
    assert f15 is not None and (f15["h"], f15["l"]) == (4012, 4001)  # high of :15 bar, low of :20 bar


def _momentum_after_rejection(t0, step):
    return [Candle(t0 - 2 * step, 4012, 4013, 4008, 4009), Candle(t0 - step, 4009, 4009.5, 4006, 4007),
            Candle(t0, 4006.5, 4008, 4001, 4007.5), Candle(t0 + step, 4007.5, 4010, 4007.3, 4009.8)]


def _plain_after_touch(t0, step):
    """Tags the zone, then a candle that closes strictly above it but is NEITHER 70/30 nor momentum."""
    return [Candle(t0 - 2 * step, 4012, 4013, 4008, 4009), Candle(t0 - step, 4009, 4009.5, 4006, 4007),
            Candle(t0, 4007, 4008, 4001, 4004.5), Candle(t0 + step, 4004.5, 4012.5, 4004.2, 4008.5)]


def test_entry_needs_a_valid_trigger_shape_on_both_5m_and_15m():
    eng = StrategyEngine()
    cfg = MODES["intraday"]
    m15 = _momentum_after_rejection(Q, 900)
    trig = Trigger("FULL_CANDLE", TF.M15, Side.BUY, m15[-1], 3, None, 0.9, rejection=m15[-2], rejection_idx=2)
    good5 = _momentum_after_rejection(Q + 900, 300)
    ok, _, missing = eng._mtf_confirm(cfg, {TF.M5: _A(good5), TF.M15: _A(m15)}, ZONE, Side.BUY, trig, _A(m15))
    assert ok and missing == []
    plain5 = _plain_after_touch(Q + 900, 300)                         # 5m closed above, but no valid shape
    ok, _, missing = eng._mtf_confirm(cfg, {TF.M5: _A(plain5), TF.M15: _A(m15)}, ZONE, Side.BUY, trig, _A(m15))
    assert not ok and missing == ["M5"]
