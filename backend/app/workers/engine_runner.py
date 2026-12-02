"""The worker: feed → candles → engine → cache + bus.

Every message on the bus uses the envelope {"type", "seq", "ts", "data"}:
    tick         coalesced to <= 10/s
    candle       on bar close, for every timeframe (closed bar + new forming bar)
    snapshot     one per mode after each engine run
    feed_status  on change, and every 5 s
    heartbeat    every 5 s
"""
from __future__ import annotations

import asyncio
import logging
import time

from app.config import Settings
from app.context.market_hours import active_sessions, bar_in_closed_market, is_market_open
from app.context.news import NewsService
from app.core.cache import Store
from app.data.adapters.base import AdapterError, HistorySource, TickSource
from app.data.adapters.mock import MockHistory, MockMarket, MockTicks
from app.data.candle_builder import BUILD_TFS, CandleStore
from app.data.feed_manager import FeedManager
from app.data.ticks import Tick
from app.engine.confluence import Calibrator
from app.engine.entities import TF
from app.engine.level_signals import gate_for_ingest, pattern_conflict_find
from app.engine.params import ENGINE_TFS
from app.engine.strategy_engine import Context as EngineContext, TF_COVERAGE
from app.engine.strategy_engine import StrategyEngine
from app.models import schemas as S
from app.models.serialize import snapshot, zone_out

log = logging.getLogger("worker")
CHANNEL = "xau:events"
# bars per TF that make zone-truth validates the zone builder on (a zone older than 500 bars is invisible otherwise)
ZONE_DEPTH: dict[TF, int] = {TF.H1: 5000, TF.H4: 3000, TF.D1: 1500, TF.W1: 600}
CHART_TFS = (TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1)


def k_snap(mode: str) -> str:
    return f"snap:{mode}"


def k_candles(tf: TF | str) -> str:
    return f"candles:{tf.value if isinstance(tf, TF) else tf}"


K_FEED = "feed:status"
K_CONTEXT = "context"
K_SIGNALS = "signals:recent"
K_BOOK = "engine:book"
ALERT_STATES = ("ACTIVE", "TP1_HIT", "TP2_HIT", "STOPPED", "INVALIDATED")



def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"

class EngineRunner:
    def __init__(self, settings: Settings, store: Store):
        self.s = settings
        self.store = store
        # a mock feed that deliberately runs on weekends (dev) keeps every bar; real data never keeps closed-market bars
        self.ignore_market_hours = "mock" in settings.feeds[:1] and settings.mock_ignore_market_hours
        self.candles = CandleStore(max_bars=settings.history_bars, tfs=BUILD_TFS,
                                   deep=ZONE_DEPTH if settings.zone_history_deep else None,
                                   drop=None if self.ignore_market_hours else bar_in_closed_market)
        from dataclasses import replace as _replace
        from app.engine.params import DEFAULT_PARAMS
        params = _replace(DEFAULT_PARAMS, invalidate_on_close_inside=settings.invalidate_on_close_inside,
                          account_equity_usd=settings.account_equity_usd, risk_pct=settings.risk_pct,
                          max_spread_usd=settings.max_spread_usd,
                          max_trades_per_day=settings.max_trades_per_day if settings.daily_cap_mode == "override" else 1,
                          level_rr_gate=settings.level_rr_gate, level_sl_over_cap=settings.level_sl_over_cap)
        self.engine = StrategyEngine(params, calibrator=Calibrator.load(settings.calibration_path))
        from app.engine.level_signals import load_marked
        self.engine.marked = load_marked(settings.marked_levels_path)       # read-only: never edited by the engine
        from app.engine.journal import Journal
        self.journal = Journal(settings.paper_log_path)
        from app.engine.paper_tracker import resolve_path
        self.mode_state_path = resolve_path(settings.mode_state_path)
        from app.engine.paper_tracker import PaperTracker
        self.paper = PaperTracker(settings.paper_level_log_path, settings.paper_level_state_path, params.max_trades_per_day)
        self.news = NewsService(settings.news_provider, settings.fmp_api_key,
                                settings.tradingeconomics_api_key, settings.news_warn_before_min,
                                settings.news_block_window_min)
        self.seq = 0
        self.ready = False
        self.last_tick: Tick | None = None
        self._tick_dirty = False
        self._engine_dirty = True
        self._engine_lock = asyncio.Lock()
        self._last_status: str | None = None
        self.history: HistorySource | None = None
        self.m1 = None                                       # v5.25.4 M1Backfill (built once the REST history source is known)
        self._m1_built, self._m1_keys, self._m1_logged = False, {}, set()
        self._ch_logged: set[str] = set()                    # channel shadow signals already logged once
        self.mock_market: MockMarket | None = None
        self.feed: FeedManager | None = None
        self._bg: set[asyncio.Task] = set()
        self._tasks: list[asyncio.Task] = []
        self.engine_runs = 0
        self.last_engine_ms = 0.0
        self._alerts: dict[str, str] = {}        # signal id → last broadcast status
        self._book_sig: list = []
        self._boot_poll: tuple | None = None      # (closed M5 tail, forming M5, received at) from bootstrap

    # ---------------------------------------------------------------- setup
    def _build_sources(self) -> list[TickSource]:
        from app.data.adapters.oanda import OandaStream
        from app.data.adapters.twelvedata import TwelveDataBars, TwelveDataPoll, TwelveDataREST, TwelveDataWS
        out: list[TickSource] = []
        prod = self.s.environment == "production"
        rest = None
        for name in self.s.feeds:
            try:
                if name == "oanda_stream":
                    out.append(OandaStream(self.s.oanda_api_token, self.s.oanda_account_id,
                                           self.s.oanda_env, self.s.oanda_instrument))
                elif name == "twelvedata_ws":
                    out.append(TwelveDataWS(self.s.twelvedata_api_key, self.s.twelvedata_ws_url, self.s.symbol))
                elif name == "twelvedata_bars":
                    rest = rest or TwelveDataREST(self.s.twelvedata_api_key, self.s.twelvedata_rest_url,
                                                  self.s.symbol, credits_per_min=self.s.td_credits_per_min,
                                                  daily_budget=self.s.td_daily_budget)
                    out.append(TwelveDataBars(rest, live_forming=self.s.live_forming_candles,
                                              mid_polls=self.s.live_mid_polls))
                elif name == "twelvedata_poll":
                    rest = rest or TwelveDataREST(self.s.twelvedata_api_key, self.s.twelvedata_rest_url,
                                                  self.s.symbol, credits_per_min=self.s.td_credits_per_min,
                                                  daily_budget=self.s.td_daily_budget)
                    out.append(TwelveDataPoll(rest, self.s.td_poll_s))
                elif name == "mock":
                    if not self.s.allow_mock_fallback:
                        log.error("mock feed refused (ALLOW_MOCK_FALLBACK=false): demo data only in an explicit demo run")
                        continue
                    out.append(MockTicks(self._mock(), fail_after_s=self.s.mock_fail_every_s or None))
            except AdapterError as e:
                log.error("feed %s not configured: %s", name, e)
        if not out and not prod and self.s.allow_mock_fallback:   # explicit demo opt-in only
            log.error("no usable live feed (%s): falling back to DEMO DATA", self.demo_reason())
            out.append(MockTicks(self._mock()))                # visible on screen via demo_reason
        if not out:
            raise RuntimeError("No usable market-data feed configured")
        return out

    def _mock(self) -> MockMarket:
        if self.mock_market is None:
            self.mock_market = MockMarket(seed=42, ignore_hours=self.s.mock_ignore_market_hours)
        return self.mock_market

    def demo_reason(self) -> str | None:
        """Why the app is NOT on the real market (shown on screen), or None. A deliberate demo
        (FEEDS=["mock"]) is reported too, so demo data is never mistaken for live prices."""
        live = [f for f in self.s.feeds if f != "mock"]
        if not live:
            return ('FEEDS=["mock"] in backend/.env: this is DEMO DATA, not the real market. '
                    'Set FEEDS=["twelvedata_bars"] and TWELVEDATA_API_KEY to go live.')
        if any(f.startswith("twelvedata") for f in live) and not self.s.twelvedata_api_key:
            return ("TWELVEDATA_API_KEY is missing in backend/.env: showing DEMO DATA, not the real market. "
                    "Add your key and restart.")
        if any(f == "oanda_stream" for f in live) and not self.s.oanda_api_token:
            return "OANDA_API_TOKEN is missing in backend/.env: showing DEMO DATA, not the real market."
        if self.history is not None and isinstance(self.history, MockHistory):
            return ("The data provider rejected the key or could not be reached: showing DEMO DATA, not the real "
                    "market. Check the key in backend/.env and the backend log.")
        return None

    def demo_unintended(self) -> bool:
        return any(f != "mock" for f in self.s.feeds) and self.demo_reason() is not None

    def _build_histories(self) -> list[HistorySource]:
        """History providers in FEEDS order (Twelve Data / OANDA), then mock (dev only)."""
        out: list[HistorySource] = []
        for f in self.s.feeds:
            if f == "oanda_stream" and self.s.oanda_api_token and not any(h.name == "oanda_rest" for h in out):
                from app.data.adapters.oanda import OandaREST
                out.append(OandaREST(self.s.oanda_api_token, self.s.oanda_env, self.s.oanda_instrument))
            elif f.startswith("twelvedata") and self.s.twelvedata_api_key and \
                    not any(h.name == "twelvedata_rest" for h in out):
                from app.data.adapters.twelvedata import TwelveDataREST
                out.append(TwelveDataREST(self.s.twelvedata_api_key, self.s.twelvedata_rest_url, self.s.symbol,
                                          credits_per_min=self.s.td_credits_per_min,
                                                  daily_budget=self.s.td_daily_budget))
        mock_ok = self.s.allow_mock_fallback               # never demo history unless explicitly allowed
        if mock_ok and ("mock" in self.s.feeds or not out):
            out.append(MockHistory(self._mock(), days=max(60, self.s.history_bars // 4), weekly_years=12))
        if not out:
            raise RuntimeError("No history provider configured")
        return out

    def _request_bars(self, tf: TF, bars: int) -> int:
        """Ask for extra history so `bars` open-market ones remain (same 1 credit; the provider caps a call at 5000)."""
        if self.candles.drop is None or tf is TF.W1:
            return bars
        return max(bars, min(5000, bars * 2 + 600))      # 600 5m bars = a whole weekend, for a start just before Monday

    def _open_market(self, tf: TF, rows: list, bars: int) -> list:
        drop = self.candles.drop
        return rows if drop is None else [c for c in rows if not drop(c.ts, tf.seconds)][-bars:]

    async def bootstrap(self) -> None:
        sources = self._build_histories()
        delay = 1.0
        while True:
            for src in sources:                                # fall through providers in order
                try:
                    for tf in BUILD_TFS:
                        if tf is TF.M1:
                            continue                           # M1 is built live only
                        if tf is TF.M5 and self.s.live_forming_candles and hasattr(src, "fetch_live"):
                            # same single credit as the plain history call, but it also returns the FORMING bar:
                            # the first live candle appears at startup instead of after the credit window frees up
                            closed, forming = await src.fetch_live(tf, self._request_bars(tf, self.s.history_bars))
                            self.candles.seed(tf, self._open_market(tf, closed, self.s.history_bars))
                            self._boot_poll = (closed[-3:], forming, time.time())
                            continue
                        deep = self.s.zone_history_deep and getattr(src, "name", "") == "twelvedata_rest"
                        bars = ZONE_DEPTH.get(tf, self.s.history_bars) if deep else self.s.history_bars
                        if tf in (TF.H1, TF.H4, TF.D1, TF.W1) and hasattr(src, "fetch_live"):
                            closed, forming = await src.fetch_live(tf, self._request_bars(tf, bars))   # same 1 credit
                            self.candles.seed(tf, self._open_market(tf, closed, bars))
                            self.candles.seed_forming(tf, forming)
                        else:
                            rows = await src.fetch(tf, self._request_bars(tf, bars))
                            self.candles.seed(tf, self._open_market(tf, rows, bars))
                        await asyncio.sleep(0)
                    self.history = src
                    break
                except AdapterError as e:
                    log.warning("history from %s failed (%s); trying next provider", src.name, e)
            if self.history is not None:
                break
            # Visible failure instead of an endless "Starting up": a wrong key on launch day must show up in
            # /api/v1/status, /readyz and the logs (ERROR → alerting). Provider details stay in the logs only.
            log.error("all history providers failed (%s), retrying in %.0fs — check API keys / provider status",
                      ", ".join(x.name for x in sources), delay)
            await self.store.set_json(K_FEED, {"status": "STALE", "source": None, "last_tick_ts": None, "age_s": None,
                                               "is_mock": False, "reconnects": 0, "rejected_ticks": 0,
                                               "message": "No live price: Twelve Data rejected the request or "
                                                          "cannot be reached (check TWELVEDATA_API_KEY in "
                                                          "backend/.env and your internet). Retrying."})
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
        last = self.candles.closed[TF.M5][-1] if self.candles.closed[TF.M5] else None
        if last is not None and self.mock_market is not None and not isinstance(self.history, MockHistory):
            self.mock_market.price = last.c                    # dev fallback continues from real price
        self.ready = True
        log.info("history ready: %s", {tf.value: len(self.candles.closed[tf]) for tf in BUILD_TFS})

    # ---------------------------------------------------------------- runtime
    async def start(self) -> None:
        for a in await self.store.get_json(K_SIGNALS) or []:   # don't re-alert after a restart
            self._alerts[a["id"]] = a["status"]
        from app.engine.persist import import_book, load_book_file
        saved = None if "mock" in self.s.feeds else load_book_file(self.mode_state_path)   # demo runs never read live state
        # open AND resolved trades survive restarts (the file; the store is memory-only without Redis)
        n = import_book(self.engine, saved or await self.store.get_json(K_BOOK))
        if n:
            log.info("restored %d open trade(s)", n)
        await self.news.refresh()
        await self.bootstrap()
        # A REST-polled feed only ticks once per poll interval (180 s on the free Twelve Data plan): scale the
        # stall / delayed / stale thresholds to it, or the feed is reconnected and greyed out between polls.
        gap = self.s.td_poll_s if "twelvedata_poll" in self.s.feeds else 0.0   # never re-poll faster than the plan allows
        if "twelvedata_bars" in self.s.feeds:
            # live polling: a tick at least every 150 s (+ retry slack); closed-bar only: one provider bar per 5 min
            gap = max(gap, 150.0 + 30 if self.s.live_forming_candles and self.s.live_mid_polls else float(TF.M5.seconds) + 30)
        sources = self._build_sources()
        for src_ in sources:
            if getattr(src_, "live_forming", False):
                src_.primed = self._boot_poll
        self.feed = FeedManager(
            sources, self.on_tick, self.on_switch,
            stall_reconnect_s=max(self.s.stall_reconnect_s, 2 * gap + 20),
            degraded_after_s=max(self.s.degraded_after_s, gap + 15),
            stale_after_s=max(self.s.stale_after_s, 2 * gap + 30), backoff_base_s=self.s.backoff_base_s,
            backoff_max_s=self.s.backoff_max_s, circuit_failures=self.s.circuit_failures,
            circuit_cooldown_s=self.s.circuit_cooldown_s,
            restore_primary_after_s=self.s.restore_primary_after_s,
            ignore_market_hours=self.ignore_market_hours)
        await self.run_engine()
        for coro in (self.feed.run(), self._clock(), self._tick_pump(), self._reconcile_loop(),
                     self.news.run(self.s.news_refresh_s)):
            self._tasks.append(asyncio.create_task(self._guard(coro)))

    async def stop(self) -> None:
        if self.feed:
            self.feed.stop()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _guard(self, coro) -> None:
        """Background tasks must never die silently; log and keep the process alive."""
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("background task crashed")

    @property
    def live_forming(self) -> bool:
        active = getattr(self.feed, "active", None) if self.feed else None
        return bool(active and active.name == "twelvedata_bars" and getattr(active, "live_forming", False))

    def poll_info(self) -> dict | None:
        active = getattr(self.feed, "active", None) if self.feed else None
        if not self.live_forming or active is None:
            return None
        return {"forming": True, "every_s": 300.0 / (active.mid_polls + 1), "last_ms": active.last_poll_ms,
                "last_kind": active.last_poll_kind, "calls": active.calls}

    @property
    def bar_mode(self) -> bool:
        """Closed-bar mode: the active feed delivers the provider's official closed 5m bars."""
        active = getattr(self.feed, "active", None) if self.feed else None
        return bool(active and active.name == "twelvedata_bars")

    def on_tick(self, t: Tick) -> None:
        self.last_tick = t
        self._tick_dirty = True
        if t.poll_end:                                         # end of one live poll: push the forming candles now
            task = asyncio.get_running_loop().create_task(self._publish_forming())
            self._bg.add(task)
            task.add_done_callback(self._bg.discard)
        closed = self.candles.on_tick(t)
        if t.final:                                            # provider bar fully replayed: close it now
            closed = closed + [tf for tf in self.candles.close_due(t.ts + 1) if tf not in closed]
        if closed:
            self._on_closed(closed)

    async def on_switch(self, prev: str | None, new: str) -> None:
        if prev is not None:
            await self.reconcile(limit=60)                     # resync bars after a provider change

    def _on_closed(self, tfs: list[TF]) -> None:
        self._engine_dirty = True
        loop = asyncio.get_running_loop()
        for coro in (self._publish_closed(tfs), self._reconcile_closed(tfs)):
            t = loop.create_task(coro)
            self._bg.add(t)                                    # keep a reference until done
            t.add_done_callback(self._bg.discard)

    async def _publish_closed(self, tfs: list[TF]) -> None:
        # bar mode: each official 5m bar is replayed as 4 ticks in one burst and only the last (the close) reaches
        # the browser, so the forming 15m/30m/1h/… candles would miss that bar's high/low. Send every chart TF's
        # server candle (true OHLC built from the provider's closed 5m bars) on each 5m close instead.
        if self.bar_mode:
            tfs = list(CHART_TFS)
        for tf in tfs:
            if tf not in CHART_TFS:
                continue
            closed = self.candles.closed[tf][-1] if self.candles.closed[tf] else None
            f = self.candles.forming[tf]
            await self._emit("candle", {"tf": tf.value,
                                        "closed": _c(closed, True) if closed else None,
                                        "forming": _c(f, False) if f else None})
        await self.run_engine()

    async def _publish_forming(self) -> None:
        """A poll refreshed the forming bar: send every chart TF's forming candle (nothing closed, no engine run)."""
        for tf in CHART_TFS:
            f = self.candles.forming[tf]
            if f is not None:
                await self._emit("candle", {"tf": tf.value, "closed": None, "forming": _c(f, False)})

    async def _tick_pump(self) -> None:
        while True:
            await asyncio.sleep(0.1)
            if self._tick_dirty and self.last_tick is not None:
                self._tick_dirty = False
                t = self.last_tick
                await self._emit("tick", {"mid": t.mid, "bid": t.bid, "ask": t.ask, "ts": t.ts, "rx": t.rx,
                                          "source": t.source})

    async def _clock(self) -> None:
        last_refresh = last_hb = 0.0
        while True:
            await asyncio.sleep(1.0)
            now = time.time()
            closed = [] if self.bar_mode else self.candles.close_due(now)   # bar mode: closed by the feed
            if closed:
                self._on_closed(closed)
            st = self.feed.compute_status(now) if self.feed else None
            if st is not None and (st.status != self._last_status or now - last_hb >= 5):
                self._last_status = st.status
                d = st.as_dict()
                d["is_mock"] = d["is_mock"] or isinstance(self.history, MockHistory)
                d["signals_blocked"] = self._data_block(now)
                d["bar_mode"] = self.bar_mode
                d["demo_reason"] = self.demo_reason()
                d["app_version"] = S.APP_VERSION
                d["credits"] = self.credits()
                d["poll"] = self.poll_info()
                await self.store.set_json(K_FEED, d)
                await self._emit("feed_status", d)
            if now - last_hb >= 5:
                last_hb = now
                await self._emit("heartbeat", {"ready": self.ready})
            if now - last_refresh >= self.s.engine_refresh_s:
                last_refresh = now
                if st is None or st.status not in ("STALE",):
                    await self.run_engine()

    async def _reconcile_closed(self, tfs: list[TF]) -> None:
        """Poll feeds only sample the price, so wicks between polls are missed and the engine's wick %
        would be wrong. When a bar closes on a poll feed, replace it with the provider's true OHLC."""
        active = self.feed.active.name if self.feed and self.feed.active else ""
        if not self.s.td_close_reconcile or not active.endswith("_poll"):
            return
        if self.history is None or isinstance(self.history, MockHistory):
            return
        await asyncio.sleep(3.0)                               # provider publishes the closed bar
        fixed: list[TF] = []
        for tf in sorted((t for t in tfs if t is not TF.M1), key=lambda t: t.seconds):
            try:
                if self.candles.reconcile(tf, await self.history.fetch(tf, 3)):
                    fixed.append(tf)
            except AdapterError as e:
                log.warning("close-reconcile %s failed: %s", tf.value, e)
                break
        if fixed:
            await self._publish_closed(fixed)                  # corrected bars to charts + engine re-run

    async def _reconcile_loop(self) -> None:
        while True:
            await asyncio.sleep(self.s.td_reconcile_s)
            if is_market_open(time.time()):                   # no credits spent while the market is shut
                await self.reconcile()

    async def reconcile(self, limit: int = 50) -> None:
        if self.history is None or isinstance(self.history, MockHistory):
            return
        fixed = 0
        for tf in BUILD_TFS:
            if tf is TF.M1:
                continue
            try:
                fixed += self.candles.reconcile(tf, await self.history.fetch(tf, limit))
            except AdapterError as e:
                log.warning("reconcile %s failed: %s", tf.value, e)
                return
        if fixed:
            log.info("reconciled %d bars with provider", fixed)
            self._engine_dirty = True

    # ---------------------------------------------------------------- engine
    def _price(self) -> S.Price:
        t = self.last_tick
        if t is not None:
            return S.Price(mid=round(t.mid, 2), bid=t.bid, ask=t.ask, ts=t.ts, source=t.source)
        last = self.candles.closed[TF.M5][-1] if self.candles.closed[TF.M5] else None
        return S.Price(mid=last.c if last else 0.0, ts=float(last.ts + 300) if last else None, source="history")

    def _context(self, now: float) -> tuple[S.Context, EngineContext]:
        risk = self.news.risk(now)
        ctx = S.Context(
            sessions=active_sessions(now), market_open=is_market_open(now),
            news_risk=S.NewsRisk(level=risk["level"], event=risk["event"], event_ts=risk["event_ts"],
                                 in_minutes=risk["in_minutes"], entries_blocked=risk["entries_blocked"]),
            upcoming=[S.NewsEvent(ts=e.ts, title=e.title, impact=e.impact, currency=e.currency,
                                  estimate=e.estimate, previous=e.previous, actual=e.actual)
                      for e in self.news.upcoming(now)],
            news_source=self.news.provider if self.news.enabled else None,
        )
        spread = self.last_tick.spread if self.last_tick else None
        self.signals_block = self._data_block(now)
        ectx = EngineContext(news_level=risk["level"] if risk["level"] != "NONE" else None,
                             news_block_from=risk["block_from"], spread=spread, data_block=self.signals_block,
                             max_trigger_delay_s=self.s.max_trigger_delay_s or None)
        return ctx, ectx

    # ---- v5.25.4 on-demand M1 backfill + shadow M1 sweep signals --------------------------------------------------------
    def _build_m1(self):
        """Only on Twelve Data REST (real 1-minute bars cost 1 credit); never on mock / OANDA / no history."""
        from app.data.adapters.twelvedata import TwelveDataREST
        from app.data.m1_backfill import M1Backfill
        h = self.history
        if not self.s.m1_backfill or h is None or not isinstance(h, TwelveDataREST):
            return None

        def credits_left() -> int | None:
            lim = getattr(h, "limiter", None)
            if lim is None or not lim.daily_budget:
                return None
            lim._check_day_reset()
            return lim.daily_budget - lim.used_today
        return M1Backfill(h.fetch, credits_left, bars=self.s.m1_backfill_bars, stale_s=self.s.m1_backfill_stale_s,
                          reserve=self.s.m1_backfill_reserve, market_open=is_market_open)

    def _at_zone(self) -> bool:
        """The live ladder's own definition: the area price is visiting right now (`at_zone_now` of the ladder's one signal)."""
        ls = self.engine.live_signals
        return bool(ls and ls[0].get("at_zone_now"))

    def _kick_m1_backfill(self, now: float) -> None:
        if self.m1 is None and not self._m1_built and self.history is not None:
            self._m1_built = True
            self.m1 = self._build_m1()
        if self.m1 is None:
            return
        # the decision is made here, so the skip counters are counted here too: refresh() only ever runs
        # after this decided "fetch", so its own counters could never fire in production.
        decision = self.m1.decide(self._at_zone(), now)
        if decision == "not_at_zone":
            self.m1.stats["skipped_not_at_zone"] += 1
            return
        if decision == "low_credits":
            self.m1.stats["skipped_low_credits"] += 1
            return
        if decision != "fetch":
            return

        async def go() -> None:
            if await self.m1.refresh(True, now) == "fetched":
                self._engine_dirty = True                      # sweeps / signals recompute on the fresh bars
        self._m1_task = asyncio.create_task(go())

    def _new_m1_signals(self, now: float) -> list[dict]:
        """M1 sweep signals not yet seen; one per level + side + UTC hour across passes; each logged once with the cache age."""
        out = []
        for s in self.engine.sweep_signals:
            key = (s["zone_id"] if s["source"] == "ZONE" else s["zone_top"], s["side"], s["close_ts"] // 3600)
            if self._m1_keys.get(key, s["id"]) != s["id"]:
                continue
            if s["id"] not in self._m1_logged:
                self._m1_logged.add(s["id"])
                log.info("m1 sweep signal %s %s entry=%s sl=%s tp1=%s rr1=%s tradeable=%s m1_cache_age_s=%s", s["id"], s["side"],
                         s["entry"], s["sl"], s["tp1"], s["rr1"], s["tradeable"], s.get("m1_cache_age_s"))
            self._m1_keys[key] = s["id"]
            out.append(s)
        return out

    def _new_channel_signals(self) -> list[dict]:
        """Channel breakout-pullback signals (shadow only); each logged once with its channel (TF, lines, breakout direction)."""
        seen = self._ch_logged
        for s in self.engine.channel_signals:
            if s["id"] not in seen:
                seen.add(s["id"])
                ch = s.get("channel") or {}
                log.info("channel signal %s %s channel_tf=%s %s breakout line=%s (close %s) entry=%s sl=%s tp1=%s tp2=%s rr1=%s "
                         "tradeable=%s blocked=%s", s["id"], s["side"], ch.get("tf"), ch.get("direction"), ch.get("line_at_entry"),
                         ch.get("breakout_close"), s["entry"], s["sl"], s["tp1"], s["tp2"], s["rr1"], s["tradeable"], s.get("blocked"))
        return list(self.engine.channel_signals)

    def credits(self) -> dict | None:
        """Twelve Data calls used today (UTC) vs the daily budget, or None when not on Twelve Data."""
        from app.data.adapters.twelvedata import CreditLimiter
        lim = CreditLimiter._by_key.get(self.s.twelvedata_api_key) if self.s.twelvedata_api_key else None
        if lim is None:
            return None
        lim._check_day_reset()
        return {"used": lim.used_today, "budget": lim.daily_budget}

    def _data_block(self, now: float) -> str | None:
        """Never signal on stale or delayed prices: no live feed, or the last tick is too old."""
        if self.demo_unintended():
            return f"Not live: {self.demo_reason()}"
        cr = self.credits()
        if cr and cr["budget"] and cr["used"] >= cr["budget"]:
            return (f"Twelve Data daily budget used up ({cr['used']}/{cr['budget']} calls today): no new prices "
                    "until 00:00 UTC (05:30 IST). New entries are blocked; nothing on screen is current.")
        st = self.feed.compute_status(now) if self.feed else None
        if st is None or st.status not in ("LIVE", "DEGRADED"):
            return f"No live price feed ({st.status if st else 'STARTING'}): new entries are blocked."
        if self.bar_mode:                                      # freshness = the latest official closed bar
            m5 = self.candles.closed[TF.M5]
            last_close = (m5[-1].ts + TF.M5.seconds) if m5 else None
            lim = TF.M5.seconds + self.s.max_bar_delay_s
            if last_close is None or now - last_close > lim:
                age = "none yet" if last_close is None else f"{(now - last_close) / 60:.0f} min old"
                return (f"Latest official 5m bar is {age} (limit {lim / 60:.1f} min): "
                        "new entries are blocked until the next closed bar arrives.")
            if self.live_forming and (st.age_s is None or st.age_s > self.s.max_forming_age_s):
                age = "unknown" if st.age_s is None else f"{st.age_s:.0f}s"
                return (f"Last live price poll is {age} old (limit {self.s.max_forming_age_s:.0f}s): "
                        "new entries are blocked until the next poll succeeds.")
            return None
        lim = self.s.max_signal_tick_age_s
        if lim > 0 and (st.age_s is None or st.age_s > lim):
            age = "unknown" if st.age_s is None else f"{st.age_s:.0f}s"
            how = "streaming" if st.streaming else "REST polling (delayed)"
            return (f"Last price tick is {age} old via {st.source} ({how}); limit {lim:.0f}s. "
                    "New entries are blocked until ticks are fresh.")
        return None

    async def run_engine(self) -> None:
        if not self.ready or self._engine_lock.locked():
            self._engine_dirty = True                          # picked up by the running loop below
            return
        async with self._engine_lock:
            for _ in range(3):                                 # a bar that closed mid-run is processed at once
                self._engine_dirty = False
                await self._run_once()
                if not self._engine_dirty:
                    break

    async def _run_once(self) -> None:
        """One engine pass: closed candles → all modes → snapshots, alerts, trade book, chart candles."""
        now = time.time()
        price = self._price()
        if price.mid <= 0:
            return
        candles = {tf: self.candles.closed_list(tf) for tf in ENGINE_TFS}
        self._kick_m1_backfill(now)                            # v5.25.4: on demand at a zone; never blocks this pass
        m1 = self.m1.candles(now) if self.m1 else []
        if m1:
            candles[TF.M1] = m1                                # real provider bars only (the store's own M1 is synthetic)
        self.engine.m1_cache_age_s = self.m1.newest_age(now) if self.m1 else None
        ctx, ectx = self._context(now)
        t0 = time.perf_counter()
        try:
            results = await asyncio.to_thread(self.engine.run_all, candles, price.mid, int(now), ectx)
        except Exception:
            log.exception("engine run failed; keeping last good snapshots")
            return
        self.last_engine_ms = (time.perf_counter() - t0) * 1000
        self.engine_runs += 1
        st = self.feed.compute_status(now) if self.feed else None
        status = st.status if st else "STARTING"
        is_mock = bool(st.is_mock) if st else isinstance(self.history, MockHistory)
        is_mock = is_mock or isinstance(self.history, MockHistory)
        feed = st.as_dict() if st else {"status": status, "source": None, "last_tick_ts": None,
                                        "age_s": None, "is_mock": is_mock, "reconnects": 0,
                                        "rejected_ticks": 0, "message": "Starting up"}
        feed["is_mock"] = is_mock
        feed["signals_blocked"] = getattr(self, "signals_block", None)
        feed["bar_mode"] = self.bar_mode
        feed["demo_reason"] = self.demo_reason()
        feed["app_version"] = S.APP_VERSION
        feed["credits"] = self.credits()
        feed["poll"] = self.poll_info()
        feed["m1_backfill"] = dict(self.m1.stats) if self.m1 else None
        await self.store.set_json(K_FEED, feed)
        await self.store.set_json(K_CONTEXT, ctx.model_dump())
        for mode, r in results.items():
            try:
                snap = snapshot(r, seq=self._next(), price=price, status=status, is_mock=is_mock,
                                calibrated=self.engine.cal.active, context=ctx)
                snap.pending_levels = list(self.engine.pending)
                snap.tf_zones = [zone_out(z) for z in self.engine.ladder]
                snap.tf_sr = list(self.engine.sr)
                snap.level_signals = list(self.engine.level_signals)
                snap.live_signals = list(self.engine.live_signals)
                snap.sweeps = list(self.engine.sweeps)
                snap.liquidity_pools = list(self.engine.pools)
                snap.fvgs, snap.bos = list(self.engine.fvgs), list(self.engine.bos)
                snap.patterns_by_tf = dict(self.engine.patterns_by_tf)
                snap.potential_patterns = dict(self.engine.potential_by_tf)
                snap.radar_patterns = dict(self.engine.radar_patterns)
                snap.tf_coverage = {k: list(v) for k, v in TF_COVERAGE.items()}
                snap.tf_radar = dict(self.engine.tf_radar)
                snap.channels = list(self.engine.channels)
                snap.channel_signals = list(self.engine.channel_signals)
            except Exception:
                log.exception("snapshot validation failed for %s; keeping last good", mode)
                continue
            data = snap.model_dump()
            try:
                await self.store.set_json(k_snap(mode), data)
                await self._emit("snapshot", data)
                await self._maybe_alert(r, snap)
            except Exception:
                # a failed snapshot write / emit / alert must not kill the engine clock: the other modes
                # still get their snapshots, and the next pass retries this one.
                log.exception("snapshot publish failed for %s; keeping last good", mode)
        from app.engine.persist import export_book, save_book_file
        book = export_book(self.engine)
        sig = [(t["id"], t["status"], t["last_ts"]) for t in book["book"]] + [t["id"] for t in book["closed"]]
        if sig != self._book_sig:
            await self.store.set_json(K_BOOK, book)
            try:
                if self.mode_state_path and not is_mock:      # demo data must never block a real day
                    save_book_file(self.mode_state_path, book)
                self._book_sig = sig
            except OSError:
                log.exception("mode trade state write failed")
        try:
            self.journal.record(self.engine.closed_trades)
        except Exception:
            log.exception("paper journal write failed")
        try:                                    # COUNTS / extra level + pin signals -> active paper trades NOW
            events = [(e.ts, e.impact) for e in self.news.events] if self.news.enabled else []
            sigs = list(self.engine.level_signals) + self._new_m1_signals(now)    # M1 sweep signals: shadow only, same gate
            sigs += self._new_channel_signals()                                  # channel breakout-pullback: shadow only, same gate
            self.paper.ingest(gate_for_ingest(sigs, now, events, self.news.block))
            self.paper.update(self.candles.closed_list(TF.M5), int(now))
        except Exception:
            log.exception("paper level tracker write failed")
        for tf in CHART_TFS:
            bars = self.candles.with_forming(tf, self.s.history_bars)
            await self.store.set_json(k_candles(tf), [_c(c, i < len(bars) - 1 or self.candles.forming[tf] is None)
                                                      for i, c in enumerate(bars)])

    async def _maybe_alert(self, r, snap: S.SignalSnapshot) -> None:
        """Broadcast NEW when a setup first goes ACTIVE, UPDATE when it reaches TP1/TP2/SL/invalidated."""
        st = snap.setup
        trig = r.trigger
        if trig is None or st.state not in ALERT_STATES or st.entry is None or st.side is None:
            return
        sid = f"{snap.mode}:{trig.candle.ts}"
        prev = self._alerts.get(sid)
        if prev == st.state:
            return
        if prev is None and st.state != "ACTIVE":
            return                                   # first seen already resolved (e.g. after restart): stay quiet
        exec_close = trig.candle.ts + trig.tf.seconds
        z = r.refined_zone
        neck = trig.kind == "NECKLINE_RETEST"
        if prev is None and st.state == "ACTIVE" and z is not None and \
                pattern_conflict_find(st.side, trig.tf.value, z.top, z.bottom, self.engine.gate_patterns) is not None:
            # defence in depth: the mode engine already gates this, but an alert must never go out for a
            # fresh ACTIVE entry a CONFIRMED opposing pattern demotes (the live card says NO TRADE).
            # Updates to an already-booked trade (TP1 / TP2 / SL) are not suppressed.
            log.warning("alert suppressed for %s: CONFIRMED opposing pattern gates the entry (pattern-conflict gate)", sid)
            return
        touch_n = 0 if neck else trig.touch_n or (len(z.touches) if z else 0)
        label = ("Neckline pullback retest" if neck else
                 f"{_ordinal(touch_n)} touch of {z.tf.value if z else trig.tf.value} zone" if touch_n else
                 f"{z.tf.value if z else trig.tf.value} zone")
        alert = S.SignalAlert(
            label=label,
            id=sid, event="NEW" if prev is None else "UPDATE", status=st.state, mode=snap.mode, side=st.side,
            kind=trig.kind, tf=trig.tf.value, entry=st.entry.price, sl=st.sl, tp1=st.tp1, tp2=st.tp2,
            rr_tp1=st.rr_tp1 or 0.0, confidence=snap.bias.confidence,
            zone_tf=z.tf.value if z else trig.tf.value, zone_bottom=z.bottom if z else st.entry.price,
            zone_top=z.top if z else st.entry.price, zone_touch_n=touch_n,
            rejection_ts=trig.rejection.ts if trig.rejection else None, rejection_wick_pct=trig.wick_pct,
            confirm_ts=trig.candle.ts, why=st.why, created_at=time.time(),
            latency_ms=round(max(0.0, time.time() - exec_close) * 1000, 1),
        ).model_dump()
        self._alerts[sid] = st.state
        if len(self._alerts) > 500:
            for k in list(self._alerts)[:250]:
                self._alerts.pop(k, None)
        recent = [a for a in (await self.store.get_json(K_SIGNALS) or []) if a["id"] != sid]
        await self.store.set_json(K_SIGNALS, ([alert] + recent)[:50])
        await self._emit("signal", alert)
        log.info("signal %s %s %s %s entry=%s latency=%sms", alert["event"], sid, alert["side"], alert["status"],
                 alert["entry"], alert["latency_ms"])

    def _next(self) -> int:
        self.seq += 1
        return self.seq

    async def _emit(self, typ: str, data: dict) -> None:
        await self.store.publish(CHANNEL, {"type": typ, "seq": self._next(), "ts": time.time(), "data": data})


def _c(c, closed: bool) -> dict:
    return {"t": c.ts, "o": c.o, "h": c.h, "l": c.l, "c": c.c, "closed": closed}
