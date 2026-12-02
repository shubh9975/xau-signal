"""Live-only startup: with ALLOW_MOCK_FALLBACK=false the app never serves demo candles, zones or signals."""
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, live_config_error
from app.core.cache import Store
from app.main import create_app
from app.workers.engine_runner import EngineRunner

LINES = ['FEEDS=["twelvedata_bars"]', "TWELVEDATA_API_KEY=", "TWELVEDATA_PLAN=basic", "ALLOW_MOCK_FALLBACK=false"]


@pytest.mark.parametrize("feeds", [["mock"], ["twelvedata_bars"]])          # FEEDS still mock / no key
def test_no_live_feed_fails_loudly_instead_of_serving_mock(feeds, capsys):
    s = Settings(_env_file=None, feeds=feeds, twelvedata_api_key="", allow_mock_fallback=False)
    with TestClient(create_app(s)) as c:
        assert c.app.state.runner is None                                   # no engine, no mock feed started
        st = c.get("/api/v1/status").json()
        assert st["status"] == "NOT_CONFIGURED" and not st["is_mock"]
        assert all(x in st["message"] for x in LINES)                       # says exactly what to put in .env
        for path in ("/api/v1/candles?tf=M15", "/api/v1/snapshots", "/api/v1/zones", "/api/v1/context"):
            r = c.get(path)
            assert r.status_code == 503 and "NOT STARTED" in r.text         # no candles / zones at all
        assert c.get("/readyz").status_code == 503
    err = capsys.readouterr().err
    assert "NOT STARTED" in err and all(x in err for x in LINES)            # and loud in the terminal


def test_runner_never_builds_mock_sources_when_not_allowed():
    r = EngineRunner(Settings(_env_file=None, feeds=["mock"], allow_mock_fallback=False), Store(""))
    with pytest.raises(RuntimeError):
        r._build_sources()
    with pytest.raises(RuntimeError):
        r._build_histories()


def test_configured_live_feed_starts_and_key_is_never_in_the_message():
    key = "FAKEKEY123" + "x" * 22
    ok = Settings(_env_file=None, feeds=["twelvedata_bars"], twelvedata_api_key=key, allow_mock_fallback=False)
    assert live_config_error(ok) is None
    bad = Settings(_env_file=None, feeds=["twelvedata_bars", "mock"], twelvedata_api_key=key,
                   allow_mock_fallback=False)
    msg = live_config_error(bad)
    assert msg and '"mock"' in msg and key not in msg


def test_defaults_are_live_only():
    s = Settings(_env_file=None, allow_mock_fallback=False)
    assert s.feeds == ["twelvedata_bars"]
    import app.config as cfg
    assert cfg.Settings.model_fields["allow_mock_fallback"].default is False


def test_start_script_is_live_only_whatever_env_says():
    from pathlib import Path
    sh = (Path(__file__).resolve().parents[2] / "start.sh").read_text()
    assert "export ALLOW_MOCK_FALLBACK=false" in sh                          # overrides backend/.env
    assert sh.index("export ALLOW_MOCK_FALLBACK=false") < sh.index("exec .venv/bin/uvicorn")
    s = Settings(_env_file=None, feeds=["mock"], allow_mock_fallback=False)  # what start.sh now enforces
    assert live_config_error(s)
