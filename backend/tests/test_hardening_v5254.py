"""v5.25.4 hardening: (1) scan->ingest gate (news embargo + staleness) and strict clamped stops, (2) /performance COUNTS only
from the level ledger (journal in its own bucket), (3) sweep_context across the sweep's whole active life."""
from __future__ import annotations

import csv

import pytest

from app.api import perf
from app.engine.entities import Candle, TF
from app.engine.level_signals import (CLAMP_SHADOW_NOTE, NEWS_EMBARGO_S, STALE_AFTER_S, embargo_reason, gate_for_ingest,
                                      stale_reason)
from app.engine.paper_tracker import PaperTracker, closed_rows
from app.engine.sweeps import annotate_signals, detect_sweeps, sweep_matches
from tests.test_pin_paper_v524 import sig
from tests.test_sweeps_v525 import ATR, bars, bearish_rows, now_after

DAY = 1_800_000_000 // 86400 * 86400
NOW = DAY + 12 * 3600


def fresh(i="F", tf="M5", close_ts=NOW - 120, **kw):
    return sig(i, close_ts, tf=tf, tradeable=True, **kw)


def book(t: PaperTracker) -> dict:
    return {v["id"]: v["book"] for v in t.views()}


# ---- 1. gate ---------------------------------------------------------------------------------------------------------------
def test_staleness_constants_are_the_v15_limits():
    assert STALE_AFTER_S["M5"] == 3600 and STALE_AFTER_S["M15"] == 3 * 3600          # v15: 1 h for 5m, 3 h for 15m
    assert STALE_AFTER_S["M30"] == 6 * 3600 and STALE_AFTER_S["H1"] == 12 * 3600    # 12 closed bars each: confirmed
    assert NEWS_EMBARGO_S == 1800


@pytest.mark.parametrize("tf,limit", [("M5", 3600), ("M15", 3 * 3600), ("M30", 6 * 3600), ("H1", 12 * 3600)])
def test_stale_boundary_per_timeframe(tf, limit):
    assert stale_reason({"tf": tf, "close_ts": NOW - limit}, NOW) is None             # exactly at the limit: still fresh
    assert "stale" in stale_reason({"tf": tf, "close_ts": NOW - limit - 1}, NOW)


def test_a_fresh_tradeable_signal_is_offered_as_counts_and_takes_the_slot(tmp_path):
    t = PaperTracker(str(tmp_path / "c.csv"), str(tmp_path / "s.json"))
    t.ingest(gate_for_ingest([fresh()], NOW))
    assert book(t) == {"F": "counts"}


def test_a_stale_signal_never_counts_but_is_tracked_in_shadow_and_does_not_burn_the_slot(tmp_path):
    t = PaperTracker(str(tmp_path / "c.csv"), str(tmp_path / "s.json"))
    old = fresh("OLD", close_ts=NOW - 5 * 3600, counts=True)                           # scan said COUNTS: server was down
    new = fresh("NEW", close_ts=NOW - 60)
    out = gate_for_ingest([old, new], NOW)
    assert next(s for s in out if s["id"] == "OLD")["counts"] is False and "stale" in next(s for s in out if s["id"] == "OLD")["gate"]
    t.ingest(out)
    assert book(t) == {"OLD": "shadow", "NEW": "counts"}                              # routed, not dropped; the slot is free


def test_a_restart_replay_of_a_whole_day_creates_no_counts_trade(tmp_path):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    replay = [fresh(f"R{i}", tf="M15", close_ts=NOW - 4 * 3600 - i * 900, counts=(i == 0)) for i in range(4)]
    t = PaperTracker(log, st)
    t.ingest(gate_for_ingest(replay, NOW))
    assert set(book(t).values()) == {"shadow"} and len(book(t)) == 4


def test_news_embargo_blocks_counts_inside_the_window_and_routes_to_shadow(tmp_path):
    ev = [(NOW, "HIGH")]
    inside = [fresh("IN-", close_ts=NOW - 600), fresh("IN+", close_ts=NOW + 1200), fresh("EDGE", close_ts=NOW - 1800)]
    outside = fresh("OUT", close_ts=NOW - 1801 - 600)
    for s in inside:
        assert "news embargo" in embargo_reason(s, ev)
    assert embargo_reason(outside, ev) is None
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    t.ingest(gate_for_ingest(inside + [outside], NOW + 1000, ev))
    b = book(t)
    assert [b[i] for i in ("IN-", "IN+", "EDGE")] == ["shadow"] * 3 and b["OUT"] == "counts"


def test_only_high_impact_events_embargo_and_no_events_means_no_embargo():
    assert embargo_reason(fresh(close_ts=NOW), [(NOW, "MEDIUM"), (NOW, "LOW")]) is None
    assert embargo_reason(fresh(close_ts=NOW), []) is None and embargo_reason(fresh(close_ts=NOW), None) is None


def test_non_tradeable_and_sub_rr_signals_are_untouched_by_the_gate():
    extra = sig("X", NOW - 10, counts=False, extra=True)
    assert gate_for_ingest([extra], NOW) == [extra]


def test_the_runner_really_calls_the_gate_on_the_scan_to_ingest_path():
    import inspect
    from app.workers import engine_runner
    src = inspect.getsource(engine_runner.EngineRunner)
    assert "self.paper.ingest(gate_for_ingest(" in src and "self.news.events" in src and "self.news.enabled" in src


# ---- Option A: a clamped stop is never COUNTS ----------------------------------------------------------------------------
def test_clamped_stop_goes_to_shadow_even_with_structural_rr_over_2(monkeypatch):
    """The wick needs > $17, a far TP gives structural RR >= 2 (v5.24 would COUNT it): Option A files it in SHADOW."""
    import dataclasses
    from app.engine import level_signals as LS
    from tests.test_pin_paper_v524 import hbars, scan
    real = LS.build_plan

    def far_target(*a, **k):
        plan, why = real(*a, **k)
        return (dataclasses.replace(plan, rr_warning=None, rr_structural=2.4) if plan is not None else plan), why
    monkeypatch.setattr(LS, "build_plan", far_target)
    s = scan(hbars([(3551.36, 3556.36, 3515.78, 3548.78)]), 3532.107)[0]
    assert s["sl_clamped"] and s["sl_structural_usd"] > 17 and s["risk_usd"] == 17.0 and s["rr_structural"] == 2.4
    assert s["counts"] is False and s["tradeable"] is False and s["extra"] is True and s["class"] == "extra"
    assert CLAMP_SHADOW_NOTE.format(cap=17.0, need=s["sl_structural_usd"]) == s["rr_warning"] == s["blocked"]
    t = PaperTracker("", "")
    t.ingest(gate_for_ingest([s], s["close_ts"] + 60))
    assert [v["book"] for v in t.views()] == ["shadow"]                              # tracked, never dropped, never COUNTS


def test_an_unclamped_stop_inside_the_10_to_17_band_can_still_count():
    from tests.test_pin_paper_v524 import hbars, scan
    s = scan(hbars([(3538.0, 3540.0, 3530.0, 3539.0)]), 3532.107)[0]
    assert 10.0 <= s["risk_usd"] <= 17.0 and (not s["sl_structural_usd"] or s["sl_structural_usd"] <= 17.0)
    assert s["counts"] is True and s["class"] == "counts"


# ---- 2. /performance --------------------------------------------------------------------------------------------------------
def _write_journal(path):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["opened_utc", "mode", "side", "entry", "sl", "tp1", "outcome", "r", "trigger_kind", "zone_tf", "rules"])
        w.writeheader()
        for i, (o, r) in enumerate([("TP2", 3.0), ("TP2", 3.0), ("SL", -1.0)]):
            w.writerow({"opened_utc": f"2026-11-1{i} 10:00", "mode": "intraday", "side": "BUY", "entry": 100, "sl": 90, "tp1": 120,
                        "outcome": o, "r": r, "trigger_kind": "x", "zone_tf": "H1", "rules": ""})


def test_performance_counts_ignore_the_journal_and_the_journal_has_its_own_bucket(tmp_path):
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    journal, ledger, state = tmp_path / "paper_trades.csv", tmp_path / "paper_level_trades.csv", tmp_path / "a.json"
    _write_journal(journal)
    t = PaperTracker(str(ledger), str(state))
    t.ingest([sig("L1", DAY + 3600)])
    t.update([Candle(DAY + 3600, 100, 100, 80, 85)], DAY + 4000)                    # one COUNTS loss in the level ledger
    s = Settings(feeds=["mock"], role="api", environment="development", twelvedata_api_key="", paper_log_path=str(journal),
                 paper_level_log_path=str(ledger), paper_level_state_path=str(state))
    with TestClient(create_app(s)) as c:
        b = c.get("/api/v1/performance?source=journal&book=counts").json()
    assert (b["overall"]["signals"], b["overall"]["closed"], b["overall"]["wins"]) == (1, 1, 0)   # the 3 journal rows are NOT here
    assert b["overall"]["total_r"] == -1.0 and b["by_mode"]["level"]["signals"] == 1
    assert b["by_mode"]["intraday"]["signals"] == 0
    j = b["journal"]                                                                 # ... they are here, in their own bucket
    assert (j["signals"], j["wins"], j["total_r"]) == (3, 2, 5.0) and "NOT part of COUNTS" in j["source"]
    assert {"overall", "by_mode", "by_trigger", "by_tag", "recent", "shadow_trades", "shadow", "book", "daily_cap", "active", "job", "meta"} <= set(b)
    assert csv.DictReader(open(journal)) is not None and len(list(csv.DictReader(open(journal)))) == 3   # nothing deleted


def test_performance_shadow_book_view_still_carries_the_journal_bucket(tmp_path):
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    journal = tmp_path / "paper_trades.csv"
    _write_journal(journal)
    s = Settings(feeds=["mock"], role="api", environment="development", twelvedata_api_key="", paper_log_path=str(journal),
                 paper_level_log_path=str(tmp_path / "l.csv"), paper_level_state_path=str(tmp_path / "a.json"))
    with TestClient(create_app(s)) as c:
        b = c.get("/api/v1/performance?source=journal&book=shadow").json()
    assert b["overall"]["signals"] == 0 and b["journal"]["signals"] == 3


# ---- 3. sweep window -------------------------------------------------------------------------------------------------------
def _bearish():
    cs = bars(TF.H1, bearish_rows(tail=2))
    sw = detect_sweeps(cs, TF.H1, ATR, now_after(TF.H1, cs))
    return cs, sw


def _pin(i, ts, **kw):
    return {**sig(i, ts + 3600, side="SELL", tf="H1", zone_top=3636.0, zone_bottom=3630.0, **kw), "ts": ts}


@pytest.mark.parametrize("bars_after", [3, 4, 5, 7, 10])
def test_a_pin_confirming_3_to_10_bars_after_the_sweep_gets_sweep_context(bars_after):
    cs, sw = _bearish()
    (w,) = sw
    ts = w["confirm_ts"] + bars_after * 3600
    assert ts <= w["valid_until_ts"] and w["valid_until_ts"] == w["confirm_ts"] + 12 * 3600
    (out,) = annotate_signals([_pin("P", ts)], sw)
    assert out["sweep_context"]["id"] == w["id"]


def test_window_ends_at_confirm_plus_expiry_and_needs_the_same_level_and_direction():
    cs, sw = _bearish(); (w,) = sw
    end = w["valid_until_ts"]
    assert "sweep_context" in annotate_signals([_pin("A", end)], sw)[0]
    assert "sweep_context" not in annotate_signals([_pin("B", end + 3600)], sw)[0]               # past its active life
    assert "sweep_context" not in annotate_signals([_pin("C", w["sweep_ts"] - 3600)], sw)[0]       # before the sweep
    assert "sweep_context" not in annotate_signals([{**_pin("D", w["confirm_ts"] + 3 * 3600), "side": "BUY"}], sw)[0]
    far = {**_pin("E", w["confirm_ts"] + 3 * 3600), "zone_top": 3700.0, "zone_bottom": 3690.0}      # a different level
    assert "sweep_context" not in annotate_signals([far], sw)[0]
    assert not sweep_matches(w, {**_pin("F", w["confirm_ts"] + 3600), "tf": "M15"})                 # other timeframe


def test_attachment_is_context_only_nothing_else_about_the_signal_changes():
    cs, sw = _bearish(); (w,) = sw
    s = _pin("G", w["confirm_ts"] + 5 * 3600, counts=True)
    (o,) = annotate_signals([s], sw)
    assert {k: v for k, v in o.items() if k != "sweep_context"} == s
    assert (w["counts"], w["creates_trade"], w["role"]) == (False, False, "context")
    assert "score" not in w and "confidence" not in w


def test_sweep_context_reaches_the_paper_ledger_csv_for_a_late_pin(tmp_path):
    cs, sw = _bearish(); (w,) = sw
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    ts = w["confirm_ts"] + 6 * 3600
    payload = annotate_signals([_pin("LATE", ts)], sw)
    assert payload[0]["sweep_context"]["id"] == w["id"]                              # in the signal payload
    t = PaperTracker(log, st)
    t.ingest(gate_for_ingest([{**payload[0], "close_ts": NOW - 60}], NOW))
    t.update([Candle(NOW - 300, 100, 100, 80, 85), Candle(NOW, 100, 100, 100, 100)], NOW + 300)
    row = next(r for r in csv.DictReader(open(log)) if r["id"] == "LATE")
    assert row["sweep_context"] == w["id"]                                           # ... and in paper_level_trades.csv
    assert next(r for r in closed_rows(log) if r["id"] == "LATE")["sweep_context"] == w["id"]


# ---- v5.25.4 follow-up: live ladder shares Option A; gate reason is persisted; sweep status is checked ---------------------------
def _live_wide_wick(monkeypatch, far_target=True):
    import dataclasses
    from app.engine import level_signals as LS
    from tests.test_pin_paper_v524 import hbars
    if far_target:
        real = LS.build_plan

        def far(*a, **k):
            plan, why = real(*a, **k)
            return (dataclasses.replace(plan, rr_warning=None, rr_structural=2.4) if plan is not None else plan), why
        monkeypatch.setattr(LS, "build_plan", far)
    cs = hbars([(3551.36, 3556.36, 3515.78, 3548.78)])
    now = cs[-1].ts + 3600 + 600
    return LS.live_signals({TF.H1: cs}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": 3532.107}], 3548.0, now, history=[])


def test_live_ladder_clamped_stop_is_shadow_only_with_the_same_badge(monkeypatch):
    (s,) = _live_wide_wick(monkeypatch)
    assert s["sl_clamped"] and s["sl_structural_usd"] > 17 and s["risk_usd"] == 17.0
    assert s["counts"] is False and s["tradeable"] is False and s["extra"] is True and s["class"] == "extra"
    assert s["rr_warning"] == s["blocked"] == CLAMP_SHADOW_NOTE.format(cap=17.0, need=s["sl_structural_usd"])
    assert str(s["id"]).startswith("live-")                                          # display only: never ingested
    t = PaperTracker("", "")
    assert t.ingest(gate_for_ingest([s], s["close_ts"] + 60)) == 0 and t.trades == {}


def test_scan_and_live_ladder_cannot_drift_on_clamped_stops(monkeypatch):
    import dataclasses
    from app.engine import level_signals as LS
    from tests.test_pin_paper_v524 import hbars, scan
    real = LS.build_plan

    def far(*a, **k):
        plan, why = real(*a, **k)
        return (dataclasses.replace(plan, rr_warning=None, rr_structural=2.4) if plan is not None else plan), why
    monkeypatch.setattr(LS, "build_plan", far)
    sc = scan(hbars([(3551.36, 3556.36, 3515.78, 3548.78)]), 3532.107)[0]
    (lv,) = _live_wide_wick(monkeypatch, far_target=False)             # build_plan is already patched above
    for k in ("counts", "tradeable", "extra", "class", "rr_warning", "blocked", "risk_usd", "sl_structural_usd"):
        assert sc[k] == lv[k], k


def test_clamp_helper_threshold_is_sl_max_plus_1e9():
    from types import SimpleNamespace
    from app.engine.level_signals import clamp_shadow_note
    from app.engine.params import DEFAULT_PARAMS as P
    mk = lambda v: SimpleNamespace(sl_structural_usd=v)
    assert clamp_shadow_note(mk(17.0), P) is None and clamp_shadow_note(mk(17.0 + 5e-10), P) is None
    assert clamp_shadow_note(mk(17.01), P) is not None
    assert clamp_shadow_note(mk(None), P) is None and clamp_shadow_note(None, P) is None
    assert clamp_shadow_note(mk(9.0), P) is None                                     # widened UP to $10 is not a clamp-over-cap


def test_live_ladder_unclamped_pin_still_counts(monkeypatch):
    from tests.test_pin_paper_v524 import hbars
    from app.engine.level_signals import live_signals
    cs = hbars([(3538.0, 3540.0, 3530.0, 3539.0)])
    (s,) = live_signals({TF.H1: cs}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": 3532.107}], 3539.0, cs[-1].ts + 4200, history=[])
    assert s["counts"] is True and s["class"] == "counts"


def test_gate_reason_is_visible_in_the_shadow_ledger_row(tmp_path):
    log = str(tmp_path / "c.csv")
    t = PaperTracker(log, "")
    t.ingest(gate_for_ingest([fresh("OLD", close_ts=NOW - 5 * 3600), fresh("NEWS", close_ts=NOW - 100)], NOW, [(NOW, "HIGH")]))
    t.update([Candle(NOW - 5 * 3600, 100, 100, 80, 85), Candle(NOW, 100, 100, 80, 85)], NOW + 600)
    rows = {r["id"]: r for r in csv.DictReader(open(log))}
    assert rows["OLD"]["book"] == rows["NEWS"]["book"] == "shadow"
    assert "stale" in rows["OLD"]["rr_warning"] and "news embargo" in rows["NEWS"]["rr_warning"]
    v = {x["id"]: x for x in t.views("shadow")}
    assert "stale" in v["OLD"]["rr_warning"]                                         # and in the audit view the UI reads
    both = gate_for_ingest([fresh("B", close_ts=NOW - 5 * 3600, rr_warning="RR 1.2:1 (<2:1 target)")], NOW)[0]
    assert both["rr_warning"].startswith("RR 1.2:1") and "stale" in both["rr_warning"]    # an existing warning is kept


def test_sweep_matcher_requires_an_active_sweep_and_treats_a_missing_status_as_active():
    cs, sw = _bearish(); (w,) = sw
    s = _pin("ST", w["confirm_ts"] + 3 * 3600)
    assert sweep_matches(w, s)
    legacy = {k: v for k, v in w.items() if k != "status"}
    assert sweep_matches(legacy, s)                                                  # older payloads without the field
    for st in ("expired", "invalidated"):
        assert not sweep_matches({**w, "status": st}, s)
    assert "sweep_context" not in annotate_signals([s], [{**w, "status": "expired"}])[0]
