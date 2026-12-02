"""v5.25.7 Signal & Performance summary: Live (COUNTS) vs Shadow channel_breakout vs other shadow, never mixed."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import perf
from app.core.auth import require_user
from app.engine.paper_tracker import PaperTracker
from tests.test_pin_paper_v524 import bar, sig

TS = 1_800_000_000 // 300 * 300


def ledger(tmp_path, monkeypatch):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    t.ingest([sig("live1", TS),                                                                          # COUNTS -> TP2 (+3R)
              sig("ch-loss", TS + 600, counts=False, trigger_type="channel_breakout", tradeable=True),                   # channel shadow -> SL (-1R)
              sig("other", TS + 1800, counts=False, extra=True),                                         # other shadow -> SL
              sig("ch-win", TS + 2400, counts=False, trigger_type="channel_breakout", tradeable=True),                   # channel shadow -> TP2 (+3R)
              sig("ch-open", TS + 4000, counts=False, trigger_type="channel_breakout", tradeable=True)])                 # channel shadow, still open
    t.update([bar(TS, 100, 140, 99, 138), bar(TS + 600, 100, 105, 99, 101), bar(TS + 900, 101, 102, 80, 85),
              bar(TS + 1800, 100, 101, 80, 85), bar(TS + 2400, 100, 140, 99, 138), bar(TS + 4000, 100, 101, 99, 100)], TS + 4300)
    monkeypatch.setenv("PAPER_LOG_PATH", str(tmp_path / "none.csv"))
    monkeypatch.setenv("PAPER_LEVEL_LOG_PATH", log)
    monkeypatch.setenv("PAPER_LEVEL_STATE_PATH", st)
    app = FastAPI()
    app.include_router(perf.router)
    app.dependency_overrides[require_user] = lambda: None
    return TestClient(app)


def test_summary_keeps_live_and_channel_shadow_and_other_shadow_apart(tmp_path, monkeypatch):
    d = ledger(tmp_path, monkeypatch).get("/api/v1/performance?source=journal").json()
    s = d["summary"]
    live, ch, oth = s["live"], s["shadow_channel"], s["shadow_other"]
    assert (live["signals"], live["closed"], live["wins"], live["win_rate"]) == (1, 1, 1, 100.0) and live["avg_r"] == 3.0
    assert (ch["signals"], ch["closed"], ch["open"], ch["wins"], ch["win_rate"]) == (3, 2, 1, 1, 50.0) and ch["avg_r"] == 1.0
    assert (oth["signals"], oth["closed"], oth["wins"], oth["win_rate"]) == (1, 1, 0, 0.0) and oth["avg_r"] == -1.0
    assert live["signals"] + ch["signals"] + oth["signals"] == 5                                         # nothing dropped, nothing double counted


def test_summary_never_changes_the_counts_stats_or_the_cap(tmp_path, monkeypatch):
    c = ledger(tmp_path, monkeypatch)
    d = c.get("/api/v1/performance?source=journal").json()
    assert d["overall"]["signals"] == d["summary"]["live"]["signals"] == 1                             # COUNTS stats = live only
    assert d["shadow"]["signals"] == 4 and d["daily_cap"] == 1                                         # whole shadow book + the 1/day cap untouched
    sh = c.get("/api/v1/performance?source=journal&book=shadow").json()
    assert sh["summary"] == d["summary"]                                                               # the book toggle does not move the summary


def test_summary_period_filter_and_empty_ledger(tmp_path, monkeypatch):
    c = ledger(tmp_path, monkeypatch)
    assert c.get("/api/v1/performance?source=journal&days=1").json()["summary"]["live"]["signals"] == 1
    from app.api.perf import build_summary, level_views
    views = level_views(None)
    old = build_summary(views, 1, now=TS + 10 * 86400)                                                 # everything is > 1 day old
    assert old["live"]["signals"] == old["shadow_channel"]["signals"] == old["shadow_other"]["signals"] == 0
    assert old["live"]["win_rate"] is None and old["shadow_channel"]["avg_r"] is None
    empty = build_summary([], 0)
    assert empty["live"]["signals"] == 0 and empty["shadow_channel"]["closed"] == 0


def test_backtest_source_has_no_summary_and_still_works(tmp_path, monkeypatch):
    d = ledger(tmp_path, monkeypatch).get("/api/v1/performance?source=backtest").json()
    assert "summary" not in d and d["source"] == "backtest"
