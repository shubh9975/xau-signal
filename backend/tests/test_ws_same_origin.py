"""The dashboard served by ./start.sh (http://localhost:8000) must be able to open its own live stream,
even though CORS_ORIGINS lists only http://localhost:3000. Other websites stay blocked."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app


def _app():
    return create_app(Settings(_env_file=None, feeds=["mock"], allow_mock_fallback=True, history_bars=300,
                               cors_origins=["http://localhost:3000"]))


def test_same_origin_dashboard_can_stream():
    with TestClient(_app()) as c:
        with c.websocket_connect("/ws/v1/stream?mode=intraday",
                                 headers={"origin": "http://testserver", "host": "testserver"}) as ws:
            ws.send_json({"action": "ping"})
            assert ws.receive_json()["type"]                    # connected, receiving


def test_other_website_is_still_blocked():
    with TestClient(_app()) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/v1/stream", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()
