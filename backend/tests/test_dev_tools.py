"""Dev tools: test-signal endpoint (dev only) and mock disconnect drill."""
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.cache import Store
from app.main import create_app
from app.workers.engine_runner import EngineRunner


def _ready(c):
    for _ in range(100):
        if c.get("/readyz").status_code == 200:
            return
        time.sleep(0.1)


def test_test_signal_is_absent_by_default():
    with TestClient(create_app(Settings(feeds=["mock"], history_bars=150))) as c:
        assert c.post("/api/v1/dev/test-signal").status_code in (404, 405)


def test_production_refuses_dev_tools():
    with pytest.raises(RuntimeError, match="DEV_TOOLS"):
        create_app(Settings(environment="production", dev_tools=True, feeds=["oanda_stream"],
                            allow_mock_fallback=False, oanda_api_token="x", oanda_account_id="y",
                            cors_origins=["https://app.example.com"]))


def test_test_signal_reaches_websocket_clients():
    s = Settings(feeds=["mock"], history_bars=150, dev_tools=True, engine_refresh_s=1.0, rate_limit_per_min=6000)
    with TestClient(create_app(s)) as c:
        _ready(c)
        with c.websocket_connect("/ws/v1/stream?mode=scalp") as ws:
            r = c.post("/api/v1/dev/test-signal", params={"side": "SELL", "mode": "intraday"})
            assert r.status_code == 200 and r.json()["test"] is True
            for _ in range(200):
                m = ws.receive_json()
                if m["type"] == "signal":
                    assert m["data"]["test"] is True and m["data"]["side"] == "SELL"
                    assert m["data"]["tp1"] < m["data"]["entry"] < m["data"]["sl"]
                    break
            else:
                pytest.fail("test signal never arrived")
        assert not any(a.get("test") for a in c.get("/api/v1/signals").json())   # test alerts never stored


def test_mock_disconnect_drill_is_wired():
    r = EngineRunner(Settings(feeds=["mock"], mock_fail_every_s=30), Store(""))
    src = r._build_sources()[0]
    assert src.fail_after_s == 30
