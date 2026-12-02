import atexit
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Demo (mock) data is allowed ONLY in the test suite and in an explicit `make demo` run. The app default is
# ALLOW_MOCK_FALLBACK=false + FEEDS=["twelvedata_bars"]. Set at import so module-scoped fixtures see it too;
# tests of live-only startup pass allow_mock_fallback=False explicitly.
os.environ["ALLOW_MOCK_FALLBACK"] = "true"

# v5.25.3 TEST ISOLATION: no test may write the developer's live ledger / state / journal / backtest files.
# The mock-fed engine tests build real EngineRunners whose default paths are backend/data/*, and module-scoped fixtures
# are built BEFORE any function-scoped fixture runs, so these are redirected at IMPORT time (like the line above) to a
# throw-away session directory (removed at exit). The live files are fingerprinted at session start and compared at the end.
SESSION_TMP = Path(tempfile.mkdtemp(prefix="xau-tests-"))
atexit.register(shutil.rmtree, SESSION_TMP, ignore_errors=True)
os.environ["PAPER_LOG_PATH"] = str(SESSION_TMP / "paper_trades.csv")                  # resolved-trade journal
os.environ["PAPER_LEVEL_LOG_PATH"] = str(SESSION_TMP / "paper_level_trades.csv")      # level/pin closed-trade ledger
os.environ["PAPER_LEVEL_STATE_PATH"] = str(SESSION_TMP / "paper_level_active.json")   # level/pin active state (+ .bak/.tmp)
os.environ["MODE_STATE_PATH"] = ""      # mode trade book file: off, so no runner restores another test's trades

BACKEND = Path(__file__).resolve().parents[1]
# every live file a test run could possibly touch (the files and, for directories, their whole listing)
LIVE_PATHS = [BACKEND / "data", BACKEND.parent / "data", BACKEND / "backtest" / "report.json", BACKEND / "marked_levels.json",
              BACKEND / "app" / "calibration"]


def live_fingerprint() -> dict[str, tuple[str, int]]:
    """path -> (sha256, mtime_ns) for every live file, so a test can prove nothing was created, appended or rewritten."""
    out: dict[str, tuple[str, int]] = {}
    for p in LIVE_PATHS:
        for f in ([p] if p.is_file() else sorted(p.rglob("*")) if p.is_dir() else []):
            if f.is_file() and "__pycache__" not in f.parts:
                out[str(f)] = (hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns)
    return out


_LIVE_AT_START: dict = {}


def pytest_sessionstart(session):
    _LIVE_AT_START.update(live_fingerprint())


def pytest_sessionfinish(session, exitstatus):
    """Loud, not fatal: a running dev server legitimately appends to its own ledger while the suite runs."""
    now = live_fingerprint()
    changed = sorted(k for k in set(now) | set(_LIVE_AT_START) if now.get(k) != _LIVE_AT_START.get(k))
    if changed:
        print("\n!! live data files changed while the suite ran (a test wrote them, or a running server did):\n   "
              + "\n   ".join(changed))


@pytest.fixture(autouse=True, scope="session")
def _no_live_backtest_files():
    """The dev backtest job downloads to data/xau_m5.csv and writes backtest/report.json: send both to the temp dir."""
    from app.api import perf
    mp = pytest.MonkeyPatch()
    mp.setattr(perf, "REPORT", SESSION_TMP / "report.json")
    mp.setattr(perf, "DATA_CSV", SESSION_TMP / "xau_m5.csv")
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def _no_bundled_calibration(monkeypatch, tmp_path):
    """Tests must not depend on whatever app/calibration/calibration.json a developer last produced."""
    from app.engine.confluence import Calibrator
    monkeypatch.setattr(Calibrator, "BUNDLED", tmp_path / "no-calibration.json")


@pytest.fixture(autouse=True)
def _no_paper_journal(monkeypatch, tmp_path):
    """Tests must never write the developer's paper-trade journal."""
    monkeypatch.setenv("PAPER_LOG_PATH", str(tmp_path / "paper_trades.csv"))

