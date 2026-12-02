"""WebSocket admission (v5.25.2). A real incident: 5 Chrome sockets on 127.0.0.1 filled `ws_max_per_ip` (5), so every
further handshake was closed BEFORE accept, which uvicorn reports as HTTP 403 ("Live stream interrupted. Reconnecting...")
while GET /api/v1/snapshots kept returning 200. Locked behaviour below."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.ws import Hub, _is_loopback, _origin_ok, ip_limit
from app.config import Settings
from app.main import create_app

URL = "/ws/v1/stream?mode=intraday"


def _settings(**kw):
    return Settings(_env_file=None, feeds=["mock"], allow_mock_fallback=True, history_bars=300,
                    cors_origins=["http://localhost:3000"], client_ip_header="true-client-ip", **kw)


def _hdr(ip, origin="http://testserver"):
    return {"origin": origin, "host": "testserver", "true-client-ip": ip}


class _S:                                   # minimal settings stub for the pure helpers
    def __init__(self, env="development", per_ip=5, loop=50, cors=("http://localhost:3000",)):
        self.environment, self.ws_max_per_ip, self.ws_max_per_loopback = env, per_ip, loop
        self.ws_allowed_origins, self.cors_origins = [], list(cors)


class _WS:
    def __init__(self, origin, host):
        self.headers = {k: v for k, v in (("origin", origin), ("host", host)) if v is not None}


def test_loopback_helper():
    assert all(_is_loopback(h) for h in ("localhost", "127.0.0.1", "::1", "[::1]", "127.0.0.2"))
    assert not any(_is_loopback(h) for h in ("example.com", "192.168.1.5", "8.8.8.8", "evil.localhost.example"))


def test_dev_loopback_gets_a_high_cap_everyone_else_keeps_the_low_one():
    hub = Hub(None, 5, _S("development"))
    assert ip_limit(hub, "127.0.0.1") == 50 and ip_limit(hub, "::1") == 50
    assert ip_limit(hub, "203.0.113.9") == 5                                   # a remote address is still capped at 5
    prod = Hub(None, 5, _S("production"))
    assert ip_limit(prod, "127.0.0.1") == 5                                    # behind a proxy 127.0.0.1 is EVERYONE
    assert ip_limit(Hub(None, 5, None), "127.0.0.1") == 5


def test_six_local_streams_all_connect_in_development():
    """The incident: the 6th stream from 127.0.0.1 used to be refused (403)."""
    with TestClient(create_app(_settings(ws_max_per_ip=5))) as c:
        sockets = [c.websocket_connect(URL, headers=_hdr("127.0.0.1")) for _ in range(7)]
        opened = [s.__enter__() for s in sockets]
        try:
            for ws in opened:
                ws.send_json({"action": "ping"})
                assert ws.receive_json()["type"]
            assert c.app.state.hub.per_ip["127.0.0.1"] == 7
        finally:
            for s in sockets:
                s.__exit__(None, None, None)
        assert dict(c.app.state.hub.per_ip) == {}                              # every slot released


def test_remote_address_over_the_cap_gets_a_clean_1013_not_an_opaque_403():
    with TestClient(create_app(_settings(ws_max_per_ip=2))) as c:
        a = c.websocket_connect(URL, headers=_hdr("203.0.113.9")).__enter__()
        b = c.websocket_connect(URL, headers=_hdr("203.0.113.9")).__enter__()
        # the handshake itself now SUCCEEDS (no pre-accept close = no HTTP 403) and then closes with 1013 + a reason
        with c.websocket_connect(URL, headers=_hdr("203.0.113.9")) as third:
            with pytest.raises(WebSocketDisconnect) as e:
                third.receive_json()
        assert e.value.code == 1013 and "too many" in (e.value.reason or "")
        assert c.app.state.hub.per_ip["203.0.113.9"] == 2                      # the refused one took no slot
        a.__exit__(None, None, None)
        with c.websocket_connect(URL, headers=_hdr("203.0.113.9")) as again:    # a slot freed -> connects, no flapping
            again.send_json({"action": "ping"})
            assert again.receive_json()["type"]
        b.__exit__(None, None, None)


def test_connect_disconnect_cycles_never_leak_slots():
    with TestClient(create_app(_settings(ws_max_per_ip=2))) as c:
        for _ in range(15):
            with c.websocket_connect(URL, headers=_hdr("203.0.113.9")) as ws:
                ws.send_json({"action": "ping"})
                ws.receive_json()
        assert dict(c.app.state.hub.per_ip) == {} and c.app.state.hub.count == 0


@pytest.mark.parametrize("origin,host,ok", [
    ("http://localhost:8000", "localhost:8000", True),            # the dashboard served by ./start.sh
    ("http://127.0.0.1:8000", "localhost:8000", True),           # opened via 127.0.0.1, bundle built with localhost
    ("http://localhost:8000", "127.0.0.1:8000", True),
    ("http://[::1]:8000", "localhost:8000", True),
    ("http://localhost:3000", "localhost:8000", True),           # CORS_ORIGINS dev server
    ("http://127.0.0.1:3000", "localhost:8000", False),          # a different local port that is not allow-listed
    ("https://evil.example", "localhost:8000", False),
    ("http://localhost.evil.example:8000", "localhost:8000", False),
    (None, "localhost:8000", True),                              # non-browser client (no Origin)
])
def test_origin_rules_in_development(origin, host, ok):
    assert _origin_ok(_WS(origin, host), _S("development")) is ok


def test_loopback_aliases_are_not_trusted_in_production():
    assert _origin_ok(_WS("http://127.0.0.1:8000", "localhost:8000"), _S("production")) is False
    assert _origin_ok(_WS("https://evil.example", "app.example.com"), _S("production")) is False
