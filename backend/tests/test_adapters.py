"""Provider adapters against recorded payload shapes (no network, no API keys needed)."""
import json
import time
from datetime import datetime, timezone

import httpx
import pytest

from app.context.market_hours import active_sessions, is_market_open
from app.context.news import NewsService
from app.data.adapters.base import FatalAdapterError, RateLimited
from app.data.adapters.twelvedata import TwelveDataREST, TwelveDataWS
from app.data.candle_builder import CandleStore
from app.data.ticks import Tick
from app.engine.entities import TF


def ts(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


# ---------------------------------------------------------------- Twelve Data
def test_ws_price_and_subscribe_status():
    ws = TwelveDataWS("k", "wss://x", "XAU/USD")
    t = ws._parse(json.dumps({"event": "price", "symbol": "XAU/USD", "timestamp": 1795000000,
                              "price": 4012.35, "bid": 4012.2, "ask": 4012.5}))
    assert t.mid == pytest.approx(4012.35) and t.bid == 4012.2 and t.ts == 1795000000
    assert ws._parse(json.dumps({"event": "heartbeat", "status": "ok"})) is None
    assert ws._parse(json.dumps({"event": "subscribe-status", "status": "ok", "success": [{}], "fails": []})) is None
    with pytest.raises(FatalAdapterError):
        ws._parse(json.dumps({"event": "subscribe-status", "status": "error", "fails": [{"symbol": "XAU/USD"}]}))


def _rest(handler):
    return TwelveDataREST("k", "https://api.twelvedata.com", "XAU/USD",
                          client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_rest_time_series_drops_forming_bar_and_bad_rows():
    now = int(time.time()) // 900 * 900
    def fmt(t):
        return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    values = [{"datetime": fmt(now - 1800), "open": "4000", "high": "4005", "low": "3998", "close": "4003"},
              {"datetime": fmt(now - 900), "open": "4003", "high": "4010", "low": "4001", "close": "4008"},
              {"datetime": fmt(now - 900), "open": "x", "high": "1", "low": "1", "close": "1"},       # malformed
              {"datetime": fmt(now), "open": "4008", "high": "4009", "low": "4007", "close": "4008"}]  # forming
    def handler(req):
        assert req.url.params["interval"] == "15min" and req.url.params["timezone"] == "UTC"
        return httpx.Response(200, json={"meta": {}, "values": values, "status": "ok"})
    bars = await _rest(handler).fetch(TF.M15, 3)
    assert [b.c for b in bars] == [4003.0, 4008.0]


async def test_rest_errors_are_typed():
    with pytest.raises(RateLimited):
        await _rest(lambda r: httpx.Response(200, json={"code": 429, "message": "credits", "status": "error"})).price()
    with pytest.raises(FatalAdapterError):
        await _rest(lambda r: httpx.Response(401, json={})).price()


# ---------------------------------------------------------------- news
async def test_fmp_calendar_filters_usd_and_flags_high_impact():
    rows = [
        {"date": "2026-11-20 13:30:00", "country": "US", "event": "CPI (YoY) (Oct)", "currency": "USD",
         "previous": 3.0, "estimate": 2.9, "actual": None, "impact": "High"},
        {"date": "2026-11-20 14:00:00", "country": "JP", "event": "BoJ Speech", "currency": "JPY", "impact": "High"},
        {"date": "2026-11-20 15:00:00", "country": "US", "event": "Fed Chair Powell Speaks", "currency": "USD",
         "impact": "Medium"},                               # keyword safety-net → HIGH
    ]
    tr = httpx.MockTransport(lambda r: httpx.Response(200, json=rows))
    n = NewsService("fmp", fmp_key="k", client=httpx.AsyncClient(transport=tr))
    await n.refresh()
    assert [e.title for e in n.events] == ["CPI (YoY) (Oct)", "Fed Chair Powell Speaks"]
    assert all(e.impact == "HIGH" for e in n.events)
    cpi = ts("2026-11-20T13:30:00")
    assert n.risk(cpi - 40 * 60)["level"] == "HIGH" and not n.risk(cpi - 40 * 60)["entries_blocked"]
    r = n.risk(cpi - 5 * 60)
    assert r["entries_blocked"] and r["block_from"] == cpi - 30 * 60          # 30-minute embargo
    assert n.risk(cpi - 29 * 60)["entries_blocked"]                            # 29 min before: blocked
    assert not n.risk(cpi - 31 * 60)["entries_blocked"]                        # 31 min before: allowed
    assert n.risk(cpi + 29 * 60)["entries_blocked"]                            # 29 min after: still blocked
    assert not n.risk(cpi + 31 * 60)["entries_blocked"]                        # 31 min after: allowed
    assert n.risk(cpi - 3 * 3600)["level"] == "NONE"


async def test_news_failure_keeps_last_good_calendar():
    calls = {"n": 0}
    def handler(r):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json=[{"date": "2026-11-20 13:30:00", "currency": "USD",
                                              "event": "Nonfarm Payrolls", "impact": "High"}])
        return httpx.Response(500)
    n = NewsService("fmp", fmp_key="k", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await n.refresh()
    await n.refresh()
    assert len(n.events) == 1 and n.error


# ---------------------------------------------------------------- hours & candles
def test_market_hours_and_sessions_dst():
    assert not is_market_open(ts("2026-11-21T12:00:00"))          # Saturday
    assert not is_market_open(ts("2026-11-18T22:30:00"))          # 17:30 NY daily break (EST)
    assert is_market_open(ts("2026-11-18T23:30:00"))
    assert not is_market_open(ts("2026-07-15T21:30:00"))          # 17:30 NY in summer (EDT)
    s = active_sessions(ts("2026-11-18T14:00:00"))                # London + NY overlap
    assert "LONDON" in s and "NEW_YORK" in s and "ASIAN" not in s
    assert active_sessions(ts("2026-11-18T03:00:00")) == ["ASIAN"]


def test_candle_store_builds_and_closes_on_clock():
    cs = CandleStore(tfs=(TF.M5, TF.M15))
    base = 1795000200
    for i, p in enumerate([4000, 4002, 3999, 4001]):
        cs.on_tick(Tick(base + i * 30, p))
    assert cs.closed_list(TF.M5) == []
    closed = cs.close_due(base + 300)                              # no tick needed to close the bar
    assert TF.M5 in closed
    c = cs.closed_list(TF.M5)[-1]
    assert (c.o, c.h, c.l, c.c) == (4000, 4002, 3999, 4001)


# ---------------------------------------------------------------- OANDA
from app.data.adapters.oanda import OandaREST, OandaStream


def test_oanda_stream_parses_price_and_ignores_heartbeat():
    s = OandaStream("tok", "101-001-1-001")
    t = s.parse(json.dumps({"type": "PRICE", "instrument": "XAU_USD", "time": "1795000000.123456789",
                            "tradeable": True, "bids": [{"price": "4012.20", "liquidity": 100}],
                            "asks": [{"price": "4012.50", "liquidity": 100}]}))
    assert t.bid == 4012.20 and t.ask == 4012.50 and t.mid == pytest.approx(4012.35) and t.ts == pytest.approx(1795000000.12)
    assert s.parse(json.dumps({"type": "HEARTBEAT", "time": "1795000005.0"})) is None
    assert s.parse(json.dumps({"type": "PRICE", "tradeable": False, "time": "1",
                               "bids": [{"price": "1"}], "asks": [{"price": "1"}]})) is None
    assert s.parse("") is None and s.parse("{not json") is None


async def test_oanda_candles_utc_aligned_complete_only():
    seen = {}
    def handler(req):
        seen.update(dict(req.url.params))
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"instrument": "XAU_USD", "granularity": "H1", "candles": [
            {"complete": True, "time": "1794996000.000000000", "volume": 10,
             "mid": {"o": "4000.0", "h": "4010.0", "l": "3995.0", "c": "4008.0"}},
            {"complete": False, "time": "1794999600.000000000", "volume": 3,
             "mid": {"o": "4008.0", "h": "4009.0", "l": "4007.0", "c": "4008.5"}}]})
    rest = OandaREST("tok", "practice", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    bars = await rest.fetch(TF.H1, 2)
    assert [b.c for b in bars] == [4008.0]                         # forming bar dropped (C8)
    assert seen["alignmentTimezone"] == "UTC" and seen["dailyAlignment"] == "0"
    assert seen["weeklyAlignment"] == "Monday" and seen["granularity"] == "H1"
    assert seen["auth"] == "Bearer tok"


def test_weekly_bars_open_monday_utc():
    from app.data.candle_builder import bar_open
    t = ts("2026-11-18T15:00:00")                                   # a Wednesday
    assert datetime.fromtimestamp(bar_open(t, TF.W1), tz=timezone.utc).isoformat() == "2026-11-16T00:00:00+00:00"
