"""WebSocket/API protection and JWT auth (Supabase/Clerk-style tokens, signed locally for the test)."""
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.core.auth import AuthError, verify_sync
from app.main import create_app

SECRET = "x" * 44                                # HS256 test key (>= 32 bytes), built here: not a secret


def tok(**over):
    c = {"sub": "user_1", "exp": int(time.time()) + 300, "aud": "authenticated",
         "iss": "https://ref.supabase.co/auth/v1", "app_metadata": {"plan": "pro"}}
    c.update(over)
    return jwt.encode(c, SECRET, algorithm="HS256")


S = Settings(auth_mode="jwt", jwt_hs_secret=SECRET, jwt_audience="authenticated",
             jwt_issuer="https://ref.supabase.co/auth/v1", plan_claim="app_metadata.plan", required_plans=["pro"])


def test_jwt_verification_and_plan_gate():
    assert verify_sync(tok(), S).plan == "pro"
    with pytest.raises(AuthError) as e:
        verify_sync(tok(exp=int(time.time()) - 100), S)
    assert e.value.status == 401
    with pytest.raises(AuthError) as e:
        verify_sync(tok(app_metadata={"plan": "free"}), S)
    assert e.value.status == 402                                    # signed in, but no subscription
    with pytest.raises(AuthError):
        verify_sync(tok(aud="other"), S)
    with pytest.raises(AuthError):
        verify_sync(jwt.encode({"sub": "x", "exp": int(time.time()) + 60}, "wrong-secret-also-32-bytes-long-xxxx", "HS256"), S)
    clerk = Settings(auth_mode="jwt", jwt_hs_secret=SECRET, jwt_authorized_parties=["https://app.example.com"])
    with pytest.raises(AuthError):
        verify_sync(jwt.encode({"sub": "user_2", "exp": int(time.time()) + 60, "azp": "https://evil.example"},
                               SECRET, algorithm="HS256"), clerk)          # Clerk azp must match our origin
    ok = jwt.encode({"sub": "user_2", "exp": int(time.time()) + 60, "azp": "https://app.example.com"},
                    SECRET, algorithm="HS256")
    assert verify_sync(ok, clerk).sub == "user_2"


@pytest.fixture(scope="module")
def secured():
    s = Settings(feeds=["mock"], history_bars=200, engine_refresh_s=1.0, rate_limit_per_min=6000,
                 cors_origins=["https://app.example.com"], auth_mode="jwt", jwt_hs_secret=SECRET,
                 jwt_audience="authenticated", plan_claim="app_metadata.plan", required_plans=["pro"],
                 ws_msg_burst=5, ws_msg_window_s=10)
    with TestClient(create_app(s)) as c:
        for _ in range(100):
            if c.get("/readyz").status_code == 200:
                break
            time.sleep(0.1)
        yield c


def test_rest_requires_valid_token(secured):
    assert secured.get("/api/v1/status").status_code == 401
    assert secured.get("/api/v1/status", headers={"Authorization": f"Bearer {tok(app_metadata={'plan': 'free'})}"}).status_code == 402
    r = secured.get("/api/v1/status", headers={"Authorization": f"Bearer {tok()}"})
    assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff"
    assert secured.get("/healthz").status_code == 200              # health stays open


def test_ws_rejects_foreign_origin(secured):
    with pytest.raises(WebSocketDisconnect) as e:
        with secured.websocket_connect("/ws/v1/stream", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert e.value.code == 1008


def test_ws_requires_auth_message_and_then_streams(secured):
    with pytest.raises(WebSocketDisconnect) as e:
        with secured.websocket_connect("/ws/v1/stream", headers={"origin": "https://app.example.com"}) as ws:
            ws.send_json({"action": "subscribe", "mode": "swing"})   # not auth → closed
            ws.receive_json()
    assert e.value.code == 4401
    with secured.websocket_connect("/ws/v1/stream?mode=scalp", headers={"origin": "https://app.example.com"}) as ws:
        ws.send_json({"action": "auth", "token": tok()})
        assert ws.receive_json()["type"] == "auth_ok"
        types = {ws.receive_json()["type"] for _ in range(3)}
        assert "snapshot" in types or "feed_status" in types


def test_ws_message_flood_is_cut_off(secured):
    with pytest.raises(WebSocketDisconnect) as e:
        with secured.websocket_connect("/ws/v1/stream", headers={"origin": "https://app.example.com"}) as ws:
            ws.send_json({"action": "auth", "token": tok()})
            ws.receive_json()
            for _ in range(20):
                ws.send_json({"action": "ping"})
            for _ in range(60):
                ws.receive_json()
    assert e.value.code == 1008


def test_production_rejects_wildcard_cors():
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        create_app(Settings(environment="production", feeds=["oanda_stream"], allow_mock_fallback=False,
                            oanda_api_token="x", oanda_account_id="y", cors_origins=["*"]))


# ---------------------------------------------------------------- Step 3: client IP and production guards
PROD = dict(environment="production", feeds=["oanda_stream"], allow_mock_fallback=False, oanda_api_token="x",
            oanda_account_id="y", cors_origins=["https://app.example.com"], client_ip_header="true-client-ip")


def test_s1_spoofed_x_forwarded_for_cannot_dodge_the_rate_limit():
    from app.core.observability import RateLimitMiddleware, TokenBucket, scope_client_ip

    async def ok(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = RateLimitMiddleware(ok, TokenBucket(60, burst=3), ip_header="true-client-ip")
    import asyncio
    statuses = []

    async def send(m):
        if m["type"] == "http.response.start":
            statuses.append(m["status"])

    for i in range(6):                         # attacker rotates X-Forwarded-For; the edge header is fixed
        scope = {"type": "http", "path": "/api/v1/snapshot", "client": ("10.0.0.7", 1234),
                 "headers": [(b"x-forwarded-for", f"1.2.3.{i}".encode()), (b"true-client-ip", b"203.0.113.9")]}
        asyncio.run(mw(scope, None, send))
    assert statuses == [200, 200, 200, 429, 429, 429]

    # the dashboard's own static files are never throttled, even with the API bucket empty
    statuses.clear()
    for path in ("/", "/assets/index-abc.js", "/assets/index-abc.css", "/api/v1/status"):
        scope = {"type": "http", "path": path, "client": ("10.0.0.7", 1234),
                 "headers": [(b"true-client-ip", b"203.0.113.9")]}
        asyncio.run(mw(scope, None, send))
    assert statuses == [200, 200, 200, 429]

    sc = {"client": ("10.0.0.7", 1), "headers": [(b"true-client-ip", b"not-an-ip")]}
    assert scope_client_ip(sc, "true-client-ip") == "10.0.0.7"            # malformed header → peer
    assert scope_client_ip({"client": ("10.0.0.7", 1), "headers": [(b"x-forwarded-for", b"9.9.9.9")]}) == "10.0.0.7"


@pytest.mark.parametrize("over,msg", [
    ({"client_ip_header": ""}, "CLIENT_IP_HEADER"),
    ({"dev_tools": True}, "DEV_TOOLS"),
    ({"feeds": ["mock"]}, "mock"),
    ({"mock_fail_every_s": 5.0}, "MOCK_FAIL_EVERY_S"),
    ({"auth_mode": "jwt", "jwt_hs_secret": "short"}, "32 characters"),
])
def test_s2_production_refuses_unsafe_config(over, msg, monkeypatch):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    with pytest.raises(RuntimeError, match=msg):
        create_app(Settings(_env_file=None, **{**PROD, **over}))


def test_s2_limits_must_be_positive():
    from pydantic import ValidationError
    for k in ("rate_limit_per_min", "ws_max_per_ip", "ws_max_total"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **{k: 0})




def test_s3_production_api_surface():
    with TestClient(create_app(Settings(_env_file=None, **{**PROD, "role": "all"}))) as c:
        for path in ("/docs", "/redoc", "/openapi.json", "/api/v1/dev/test-signal"):
            assert c.get(path).status_code == 404, path
        assert c.post("/api/v1/dev/test-signal").status_code == 404


def test_s5_production_headers_and_request_id_sanitised():
    with TestClient(create_app(Settings(_env_file=None, **PROD, role="all"))) as c:
        r = c.get("/healthz", headers={"x-request-id": "abc-1\x7f<script>"})
        assert r.headers["strict-transport-security"].startswith("max-age=63072000")
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-request-id"] == "abc-1script"
        assert "server" not in r.headers or "uvicorn" not in r.headers["server"]
