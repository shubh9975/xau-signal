"""API + WebSocket smoke tests against the real app running on the mock feed."""
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture(scope="module")
def client():
    s = Settings(feeds=["mock"], history_bars=300, engine_refresh_s=1.0, rate_limit_per_min=6000)
    with TestClient(create_app(s)) as c:
        for _ in range(100):                      # wait for bootstrap + first engine run
            if c.get("/readyz").status_code == 200:
                break
            time.sleep(0.1)
        yield c


def test_ready_and_status(client):
    r = client.get("/readyz").json()
    assert r["ready"] and r["snapshots"]
    st = client.get("/api/v1/status").json()
    assert st["is_mock"] is True                  # mock data is always labelled


def test_snapshots_all_modes_schema(client):
    body = client.get("/api/v1/snapshots").json()
    assert set(body["snapshots"]) == {"scalp", "intraday", "swing"}
    for s in body["snapshots"].values():
        assert s["bias"]["direction"] in ("BULLISH", "BEARISH", "NEUTRAL")
        assert s["setup"]["why"]
        assert "educational" in s["disclaimer"]
        for z in s["zones"]:
            assert z["bottom"] < z["top"]
            assert z["style"] == ("dashed" if z["state"] == "FORMING" else "solid")


def test_candles_and_validation_errors(client):
    r = client.get("/api/v1/candles", params={"tf": "M15", "limit": 50})
    assert r.status_code == 200 and len(r.json()["candles"]) == 50
    bad = client.get("/api/v1/candles", params={"tf": "M7"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    assert "x-request-id" in bad.headers


def test_websocket_initial_snapshot_and_mode_switch(client):
    with client.websocket_connect("/ws/v1/stream?mode=scalp") as ws:
        seen = {}
        for _ in range(10):
            m = ws.receive_json()
            seen.setdefault(m["type"], m)
            if "snapshot" in seen and "feed_status" in seen:
                break
        assert seen["snapshot"]["data"]["mode"] == "scalp"
        ws.send_json({"action": "subscribe", "mode": "swing"})
        for _ in range(50):
            m = ws.receive_json()
            if m["type"] == "snapshot":
                assert m["data"]["mode"] == "swing"
                break
        else:
            pytest.fail("no swing snapshot after subscribe")


def test_production_refuses_mock():
    with pytest.raises(RuntimeError, match="Unsafe production config"):
        create_app(Settings(environment="production", feeds=["mock"], allow_mock_fallback=True))


def test_marked_levels_endpoint():
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    with TestClient(create_app(Settings(feeds=["mock"], role="api"))) as c:
        lv = c.get("/api/v1/levels").json()["levels"]
    h1_lines = (3532.11, 3514.80, 3695.20, 3672.57)                                         # your 1h TradingView lines
    assert {round(x["top"], 2) for x in lv} == {3501.50, 3254.34, 3402.59, 3201.51, *h1_lines}
    assert {x["tf"] for x in lv if round(x["top"], 2) in h1_lines} == {"H1"}
    assert all(x["tf"] == "W1" for x in lv if round(x["top"], 2) not in h1_lines)


def test_app_version_is_5_25_5_everywhere(client):
    from app.models import schemas as S
    assert S.APP_VERSION == "5.25.9"
    assert client.get("/api/v1/status").json()["app_version"] == "5.25.9"
