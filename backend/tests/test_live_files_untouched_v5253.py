"""v5.25.3: the test suite must never write the developer's live ledger / state / journal / backtest files.
(Before this, every mock-fed engine test appended to backend/data/paper_level_trades.csv: ~400 off-feed rows.)"""
from __future__ import annotations

import csv
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.engine.entities import Candle
from app.main import create_app
from app.workers.engine_runner import EngineRunner
from tests.conftest import BACKEND, LIVE_PATHS, SESSION_TMP, live_fingerprint
from tests.test_pin_paper_v524 import sig

LIVE_LEDGER = BACKEND / "data" / "paper_level_trades.csv"


def _inside_tmp(p: str) -> bool:
    """Outside the project tree entirely (the journal uses pytest's per-test tmp_path, the rest the session temp dir)."""
    return not Path(p).resolve().is_relative_to(BACKEND.parent.resolve())


def test_default_settings_resolve_every_writable_path_into_the_temp_dir():
    s = Settings()
    for p in (s.paper_log_path, s.paper_level_log_path, s.paper_level_state_path):
        assert p and _inside_tmp(p), p
    from app.api import perf
    assert _inside_tmp(str(perf.REPORT)) and _inside_tmp(str(perf.DATA_CSV))
    assert not any(_inside_tmp(str(p)) for p in LIVE_PATHS)         # sanity: the guard watches the real files, not tmp
    assert _inside_tmp(s.paper_level_log_path) and Path(s.paper_level_log_path).resolve().is_relative_to(SESSION_TMP.resolve())


def test_a_full_engine_run_leaves_every_live_file_byte_identical_same_mtime_no_new_files():
    before = live_fingerprint()
    assert str(LIVE_LEDGER) in before or not LIVE_LEDGER.exists()
    s = Settings(feeds=["mock"], history_bars=300, engine_refresh_s=1.0, rate_limit_per_min=6000)
    with TestClient(create_app(s)) as c:
        for _ in range(100):                                          # bootstrap + first engine runs on the mock feed
            if c.get("/readyz").status_code == 200:
                break
            time.sleep(0.1)
        runner: EngineRunner = c.app.state.runner
        assert runner is not None and runner.engine.level_signals is not None
        assert _inside_tmp(runner.paper.path) and _inside_tmp(runner.paper.state_path)
        ts = int(time.time()) // 300 * 300 - 900
        assert runner.paper.ingest([sig("PROBE-1", ts)]) == 1         # a real COUNTS trade ...
        runner.paper.update([Candle(ts, 100, 100, 80, 85)], ts + 300)  # ... stopped out: ledger append + state write
        time.sleep(1.5)                                               # let the engine loop run again with the tracker live
        tmp_rows = list(csv.DictReader(open(runner.paper.path)))
        assert any(r["id"] == "PROBE-1" for r in tmp_rows)            # it DID write, just not to the live ledger
    after = live_fingerprint()
    assert set(after) == set(before), f"files created/removed: {sorted(set(after) ^ set(before))}"      # no new file at all
    assert {k: v[0] for k, v in after.items()} == {k: v[0] for k, v in before.items()}, "a live file's BYTES changed"
    # mtime too (a rewrite with identical bytes, e.g. a no-op header migration, is still a rewrite) -- except the running
    # dev server's own active-state churn: it re-saves paper_level_active.json(.bak) every engine cycle with identical bytes.
    churn = ("paper_level_active.json", "paper_level_active.json.bak")
    moved = sorted(k for k in before if before[k][1] != after[k][1] and not k.endswith(churn))
    assert not moved, f"live file(s) rewritten (mtime changed): {moved}"


def test_the_live_ledger_header_is_never_rewritten_by_a_migration_in_tests():
    """A migration (old header -> current) always leaves a *.premigrate*.bak next to the live ledger: none may appear."""
    names = {p.name for p in (BACKEND / "data").glob("paper_level_trades.csv.premigrate*")}
    s = Settings(feeds=["mock"], history_bars=300, engine_refresh_s=1.0)
    from app.engine.paper_tracker import PaperTracker
    PaperTracker(s.paper_level_log_path, s.paper_level_state_path)._ensure_csv_header()
    assert {p.name for p in (BACKEND / "data").glob("paper_level_trades.csv.premigrate*")} == names
