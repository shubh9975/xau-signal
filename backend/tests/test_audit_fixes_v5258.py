"""v5.25.8 external audit fixes (approved): report path hygiene, sweep / pool equal-level consistency, mode daily cap across restarts,
channel id collisions (see test_channel_timeframes_v5258), live CONFLICT never counts, /levels errors, m1_backfill in the status."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.cache import Store
from app.engine.entities import Candle, TF
from app.engine.persist import export_book, import_book, load_book_file, save_book_file
from app.engine.strategy_engine import StrategyEngine
from app.engine.sweeps import detect_pools, detect_sweeps
from app.main import create_app
from app.workers.engine_runner import EngineRunner
from backtest.runner import data_label
from tests.test_live_ladder_v522 import H, SELL_CLOSE_5M, TOUCH, lead, run

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 1. no local path in the backtest report
def test_report_data_label_keeps_the_file_name_only():
    cs = [Candle(1_795_000_000, 1, 1, 1, 1), Candle(1_795_090_000, 1, 1, 1, 1)]
    label = data_label("/some/private/data/xau_m5.csv", cs)
    assert label.startswith("xau_m5.csv (2 bars, ") and "/" not in label


def test_shipped_report_has_no_local_machine_path():
    report = ROOT / "backtest" / "report.json"
    if not report.is_file():
        pytest.skip("report.json is generated output (git-ignored); data_label is tested above")
    text = report.read_text()
    assert not any(s in text for s in ("/Users/", "/home/", "C:\\"))


# ---------------------------------------------------------------- 2. an equal high / low is a second touch, not a sweep
ATR = 4.0                                       # sweep floor 0.5, equal-level tolerance 0.6
T0 = 1_795_000_000 // 3600 * 3600


def series(second_high: float, tail: int = 4, tf: TF = TF.M15, mirror: bool = False) -> tuple[list[Candle], int]:
    base = Candle(0, 100.0, 101.0, 99.0, 100.0)
    rows = [base] * 6 + [Candle(0, 100.0, 110.0, 99.5, 103.0)] + [base] * 6 + [Candle(0, 101.0, second_high, 100.0, 102.0)] + [base] * tail
    out = []
    for i, c in enumerate(rows):
        o, h, l, cl = c.o, c.h, c.l, c.c
        if mirror:
            o, h, l, cl = 200 - o, 200 - l, 200 - h, 200 - cl
        out.append(Candle(T0 + i * tf.seconds, o, h, l, cl))
    return out, out[-1].ts + tf.seconds


def levels(cs, now, tf=TF.M15):
    return [(s["type"], s["level"]) for s in detect_sweeps(cs, tf, ATR, now)]


def test_a_later_equal_high_is_one_resting_pool_and_no_sweep():
    cs, now = series(110.55)                                     # 0.55 above: past the floor, inside the 0.6 tolerance
    assert levels(cs, now) == []
    high = [p for p in detect_pools(cs, TF.M15, ATR, now) if p["type"] == "high"]
    assert [(p["level"], p["touches"], p["status"]) for p in high] == [(110.55, 2, "RESTING")]


def test_a_later_equal_low_mirrors_it():
    cs, now = series(110.55, mirror=True)
    assert levels(cs, now) == []


def test_a_poke_beyond_the_equal_tolerance_is_still_a_sweep():
    cs, now = series(111.5)
    assert levels(cs, now) == [("bearish", 110.0)]


def test_before_the_later_bar_is_a_confirmed_pivot_it_is_still_a_sweep_like_the_pool():
    cs, now = series(110.55, tail=1)
    assert levels(cs, now) == [("bearish", 110.0)]


def test_m1_has_no_pools_so_its_sweeps_are_unchanged():
    cs, now = series(110.55, tf=TF.M1)
    assert levels(cs, now, TF.M1) == [("bearish", 110.0)]


# ---------------------------------------------------------------- 3a. the mode daily cap survives a restart
def trade_row(ts: int, closed: bool = True) -> dict:
    candle = [ts, 100.0, 101.0, 99.0, 100.5]
    return {"id": f"scalp:{ts}", "mode": "scalp", "opened_at": ts + 300, "last_ts": ts, "tp1_hit": False,
            "status": "STOPPED" if closed else "ACTIVE", "closed_at": ts + 900 if closed else None, "exit_price": 90.0 if closed else None,
            "note": None, "exit_reason": "sl" if closed else None, "mae_usd": 4.2,
            "cand": {"side": "BUY", "zone": None, "refined": None, "exec_zone": None, "reject": None, "distance": 0.0, "comps": {}, "raw": 50.0,
                     "trigger": {"kind": "WICK_70_30", "tf": "M5", "side": "BUY", "candle": candle, "idx": 1,
                                 "read": [50, 50, 20, 30, 50, "BUY", False], "quality": 0.6, "rejection": candle, "rejection_idx": 1,
                                 "wick_pct": 60.0, "strong_wick": False, "cross_tf": [], "touch_n": 1},
                     "plan": {"side": "BUY", "entry": 100.0, "limit_alt": 99.0, "sl": 90.0, "tp1": 120.0, "tp2": 130.0, "rr_tp1": 2.0,
                              "rr_tp2": 3.0, "tp_projected": False, "sl_note": ""}}}


def test_resolved_trades_still_fill_the_daily_cap_after_a_restart(tmp_path):
    ts = T0 + 3600
    a = StrategyEngine()
    assert import_book(a, {"v": 1, "book": [], "closed": [trade_row(ts)], "closed_ids": {"scalp": [f"scalp:{ts}"]}}) == 0
    path = str(tmp_path / "state" / "mode_state.json")
    save_book_file(path, export_book(a))
    b = StrategyEngine()
    assert b._trades_on_day(ts // 86400, None) == 0                     # a fresh process starts empty ...
    import_book(b, load_book_file(path))
    import_book(b, load_book_file(path))                                # ... and importing twice never double counts
    assert b._trades_on_day(ts // 86400, None) == 1 and len(b.closed_trades) == 1
    assert b.closed_trades[0].mae_usd == 4.2 and list(b.closed_ids["scalp"]) == [f"scalp:{ts}"]


def test_an_unreadable_state_file_is_kept_aside_not_overwritten(tmp_path, caplog):
    path = tmp_path / "mode_state.json"
    path.write_text("{broken")
    assert load_book_file(str(path)) is None
    assert (tmp_path / "mode_state.json.corrupt").read_text() == "{broken" and not path.exists()
    assert "unreadable" in caplog.text


def test_the_runner_restores_the_cap_from_its_file_on_start(tmp_path, monkeypatch):
    ts = T0 + 3600
    path = str(tmp_path / "mode_state.json")
    save_book_file(path, {"v": 1, "book": [trade_row(ts, closed=False)], "closed": [], "closed_ids": {}})
    r = EngineRunner(Settings(_env_file=None, feeds=["twelvedata_bars"], twelvedata_api_key="k" * 32, mode_state_path=path), Store(""))

    class Stop(Exception):
        pass

    async def stop():                                       # start() restores first, then reaches the network: stop there
        raise Stop

    monkeypatch.setattr(r.news, "refresh", stop)
    try:
        asyncio.run(r.start())
    except Stop:
        pass
    assert r.engine._trades_on_day(ts // 86400, None) == 1


def one_engine_pass(tmp_path, monkeypatch, history=None) -> Path:
    """A real runner pass holding one resolved trade; returns the state file path."""
    from app.models import schemas as S
    path = tmp_path / "mode_state.json"
    r = EngineRunner(Settings(_env_file=None, feeds=["twelvedata_bars"], twelvedata_api_key="k" * 32, mode_state_path=str(path)), Store(""))
    import_book(r.engine, {"v": 1, "book": [], "closed": [trade_row(T0 + 3600)], "closed_ids": {}})
    monkeypatch.setattr(r, "_price", lambda: S.Price(mid=3600.0))
    monkeypatch.setattr(r.engine, "run_all", lambda *a: {})
    r.history = history
    asyncio.run(r._run_once())
    return path


def test_an_engine_pass_writes_the_state_file(tmp_path, monkeypatch):
    saved = load_book_file(str(one_engine_pass(tmp_path, monkeypatch)))
    assert [t["id"] for t in saved["closed"]] == [f"scalp:{T0 + 3600}"]


def test_a_pass_on_mock_data_never_writes_it(tmp_path, monkeypatch):
    from app.data.adapters.mock import MockHistory, MockMarket
    assert not one_engine_pass(tmp_path, monkeypatch, MockHistory(MockMarket(seed=1), days=1)).exists()


# ---------------------------------------------------------------- 3c. a live CONFLICT read never counts
def test_live_conflict_never_carries_counts_true():
    h1_pin = Candle(TOUCH, 3680.0, 3681.0, 3668.0, 3679.5)
    m5 = lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M] + [Candle(TOUCH + k * 300, 3679, 3680, 3678, 3679.5) for k in range(1, 12)]
    [s] = run({TF.M5: m5, TF.H1: lead(TF.H1, 10, TOUCH) + [h1_pin]}, TOUCH + H + 20, price=3679.5)
    assert s["state"] == "CONFLICT" and s["tradeable"] is True         # it would have counted before the fix
    assert s["counts"] is False


# ---------------------------------------------------------------- 3d / 3e. status and /levels
def test_the_engine_loader_drops_non_numeric_prices_instead_of_crashing_later(tmp_path):
    from app.engine.level_signals import load_marked
    path = tmp_path / "m.json"
    path.write_text('[{"tf": "H1", "price": 3600}, {"price": "x"}, {"price": null}, {"price": NaN}, {"price": "3610.5"}]')
    assert [float(r["price"]) for r in load_marked(str(path))] == [3600.0, 3610.5]


def client(tmp_path, content: str | None) -> TestClient:
    path = tmp_path / "marked_levels.json"
    if content is not None:
        path.write_text(content)
    return TestClient(create_app(Settings(feeds=["mock"], history_bars=150, marked_levels_path=str(path))))


def levels_response(tmp_path, content):
    with client(tmp_path, content) as c:
        r = c.get("/api/v1/levels")
    assert r.status_code == 200
    assert str(tmp_path) not in r.text                                   # never the local path
    return r.json()


def test_levels_reports_malformed_missing_and_dropped_rows(tmp_path, monkeypatch):
    from app.api import routes
    logged: list[str] = []                       # the app installs its own log handlers, so capture at the logger
    monkeypatch.setattr(routes.log, "warning", lambda fmt, *a: logged.append(fmt % a))
    assert levels_response(tmp_path, "[{oops")["error"] == "marked_levels.json is not valid JSON"
    assert levels_response(tmp_path, json.dumps({"price": 1}))["error"] == "marked_levels.json is not a list"
    got = levels_response(tmp_path, '[{"tf": "H1", "price": 3600}, "text", 5, {"price": "x"}, {"price": NaN}]')
    assert [x["top"] for x in got["levels"]] == [3600.0] and got["error"] == "marked_levels.json: 4 of 5 rows skipped (bad or missing price)"
    assert any(m.startswith("GET /levels: marked_levels.json") for m in logged)
    (tmp_path / "marked_levels.json").unlink()
    assert levels_response(tmp_path, None) == {"levels": [], "error": "marked_levels.json not found"}


def test_a_good_levels_file_has_no_error(tmp_path):
    assert levels_response(tmp_path, '[{"tf": "H1", "price": 3600, "label": "a"}]') == {
        "levels": [{"tf": "H1", "top": 3600.0, "bottom": 3600.0, "label": "a"}], "error": None}


def test_status_schema_keeps_m1_backfill():
    from app.models import schemas as S
    stats = {"calls": 2, "bars_fetched": 240, "errors": 0}
    out = S.FeedStatusOut(status="LIVE", source=None, last_tick_ts=None, age_s=None, is_mock=False, reconnects=0, rejected_ticks=0,
                          message="", m1_backfill=stats)
    assert out.model_dump()["m1_backfill"] == stats
