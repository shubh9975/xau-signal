"""Performance panel: stats from the paper journal and the backtest report."""
import json
import time

from app.api import perf


def _rows():
    now = time.time()
    return [
        {"ts": now - 3600, "mode": "intraday", "side": "SELL", "entry": 1, "sl": 2, "tp1": 0, "outcome": "TP1", "r": 2.5, "kind": "REJECTION_CLOSE", "zone_tf": "M30", "tags": ["round"]},
        {"ts": now - 7200, "mode": "intraday", "side": "BUY", "entry": 1, "sl": 0, "tp1": 3, "outcome": "SL", "r": -1.0, "kind": "ENGULFING", "zone_tf": "H1", "tags": []},
        {"ts": now - 10 * 86400, "mode": "scalp", "side": "BUY", "entry": 1, "sl": 0, "tp1": 3, "outcome": "SL", "r": -1.0, "kind": "ENGULFING", "zone_tf": "M15", "tags": []},
        {"ts": now - 60, "mode": "swing", "side": "BUY", "entry": 1, "sl": 0, "tp1": 3, "outcome": "OPEN", "r": 0.0, "kind": "ENGULFING", "zone_tf": "H4", "tags": []},
    ]


def test_summary_stats_and_period_filter():
    s = perf.summarize(_rows())
    o = s["overall"]
    assert (o["signals"], o["closed"], o["open"], o["wins"]) == (4, 3, 1, 1)
    assert o["win_rate"] == 33.3 and o["avg_r"] == 0.167 and o["total_r"] == 0.5
    assert s["by_mode"]["intraday"]["win_rate"] == 50.0
    assert s["by_tag"]["Round $100 (Z17)"]["with"]["avg_r"] == 2.5
    d1 = perf.summarize(_rows(), days=1)["overall"]
    assert d1["signals"] == 3 and d1["closed"] == 2                 # the 10-day-old trade is filtered out
    assert perf.summarize(_rows())["overall"]["max_dd_r"] == -2.0


def test_readers(tmp_path):
    from app.engine.journal import COLUMNS
    j = tmp_path / "p.csv"
    j.write_text(",".join(COLUMNS) + "\n" + "a,intraday,SELL,2026-11-19 09:00,2026-11-19 10:00,1,2,0,-1,1,2,TP1,0,2.0,3,70,REJECTION_CLOSE,M30,3,round htf_pin\n")
    r = perf.journal_rows(str(j))
    assert r[0]["outcome"] == "TP1" and r[0]["r"] == 2.0 and r[0]["tags"] == ["round", "htf_pin"]
    assert perf.journal_rows(str(tmp_path / "missing.csv")) == []
    rep = tmp_path / "report.json"
    rep.write_text(json.dumps({"config": {"data": "x"}, "trades": [{"trigger_ts": 1, "mode": "scalp", "side": "BUY", "entry": 1, "sl": 0, "tp1": 3, "outcome": "SL", "r_multiple": -1.0, "trigger_kind": "ENGULFING", "zone_tf": "M15", "comps": {"zone": 1.0, "xset": 1.0}}]}))
    rows, meta = perf.backtest_rows(rep)
    assert rows[0]["tags"] == ["xset"] and meta["data"] == "x"


def test_endpoint(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    monkeypatch.setattr(perf, "REPORT", tmp_path / "none.json")
    app = create_app(Settings(feeds=["mock"], role="api", environment="development", twelvedata_api_key=""))
    with TestClient(app) as c:
        b = c.get("/api/v1/performance?source=backtest&days=7").json()
        assert b["overall"]["signals"] == 0 and b["job"]["state"] == "idle"
        assert c.get("/api/v1/performance?source=journal").status_code == 200
        r = c.post("/api/v1/performance/backtest?months=3")
        assert r.status_code == 400                                 # no Twelve Data key configured


def test_backtest_start_is_local_dev_only(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException
    from app.config import Settings
    app = SimpleNamespace(state=SimpleNamespace(settings=Settings(_env_file=None, environment="development",
                                                                   twelvedata_api_key="k")))
    remote = SimpleNamespace(app=app, client=SimpleNamespace(host="203.0.113.9"))
    with pytest.raises(HTTPException) as e:
        asyncio.run(perf.start_backtest(remote, 3))
    assert e.value.status_code == 403

