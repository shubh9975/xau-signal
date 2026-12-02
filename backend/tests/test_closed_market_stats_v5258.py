"""v5.25.8 (approved): ledger rows whose signal candle lay in closed market hours are left out of every /performance stat and listed
separately. Reporting only: the ledger file is not touched."""
import csv
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import perf
from app.engine.paper_tracker import CSV_COLUMNS


def row(i, book, tf, opened, r, outcome="SL", trigger="Zone"):
    return {**{k: "" for k in CSV_COLUMNS}, "id": i, "book": book, "side": "SELL", "tf": tf, "trigger_type": trigger,
            "opened_utc": opened, "closed_utc": opened, "entry": 3600, "sl": 3610, "tp1": 3580, "tp2": 3560, "risk_usd": 10,
            "outcome": outcome, "r": r}


ROWS = [row("open-count", "counts", "M15", "2026-11-25 10:00", 2.0, "TP1"),
        row("sunday-count", "counts", "M15", "2026-11-22 00:30", -1.0),
        row("friday-last", "counts", "M5", "2026-11-27 22:00", 1.0, "TP1"),          # candle 21:55-22:00: still open market
        row("open-shadow", "shadow", "H1", "2026-11-25 11:00", 1.0, "TP1"),
        row("sunday-shadow", "shadow", "H1", "2026-11-22 05:00", 3.0, "TP2"),
        row("break-shadow", "shadow", "M5", "2026-11-25 22:30", -1.0),               # Wednesday daily break
        row("sat-channel", "shadow", "M5", "2026-11-28 04:00", -1.0, trigger="channel_breakout")]


def client(tmp_path, monkeypatch):
    log = tmp_path / "ledger.csv"
    with open(log, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        w.writerows(ROWS)
    monkeypatch.setenv("PAPER_LEVEL_LOG_PATH", str(log))
    monkeypatch.setenv("PAPER_LEVEL_STATE_PATH", str(tmp_path / "none.json"))
    app = FastAPI()
    app.include_router(perf.router)
    app.dependency_overrides[perf.require_user] = lambda: None
    return TestClient(app), log


def test_closed_market_rows_leave_every_stat_and_are_listed_apart(tmp_path, monkeypatch):
    c, log = client(tmp_path, monkeypatch)
    before = log.read_bytes()
    d = c.get("/api/v1/performance?source=journal").json()
    assert (d["overall"]["signals"], d["overall"]["total_r"], d["overall"]["win_rate"]) == (2, 3.0, 100.0)
    assert d["shadow"]["signals"] == 1 and d["shadow_total"] == 1 and [t["id"] for t in d["shadow_trades"]] == ["open-shadow"]
    s = d["summary"]
    assert (s["live"]["signals"], s["shadow_channel"]["signals"], s["shadow_other"]["signals"]) == (2, 0, 1)
    x = d["closed_market"]
    assert x["total"] == 4 and (x["counts"]["signals"], x["counts"]["total_r"]) == (1, -1.0)
    assert (x["shadow"]["signals"], x["shadow"]["total_r"]) == (3, 1.0)
    assert [t["id"] for t in x["trades"]] == ["sat-channel", "break-shadow", "sunday-shadow", "sunday-count"]
    assert log.read_bytes() == before                                                       # the ledger is never edited


def test_the_shadow_view_is_filtered_and_a_period_filter_never_hides_the_excluded_rows(tmp_path, monkeypatch):
    c, _ = client(tmp_path, monkeypatch)
    d = c.get("/api/v1/performance?source=journal&book=shadow&days=1").json()
    assert d["closed_market"]["total"] == 4
    assert c.get("/api/v1/performance?source=journal&book=shadow").json()["overall"]["signals"] == 1


def test_an_unknown_timeframe_is_never_excluded():
    ts = int(datetime(2026, 11, 28, 4, tzinfo=timezone.utc).timestamp())
    assert perf.from_closed_market({"tf": "M5", "opened_ts": ts})
    assert not perf.from_closed_market({"tf": "", "opened_ts": ts}) and not perf.from_closed_market({"opened_ts": ts})
