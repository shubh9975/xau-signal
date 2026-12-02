"""v5.24: pin-candle entries with clamped SL + TP1/TP2, RR warn gate, COUNTS/shadow paper tracker, daily cap config."""
from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.engine.entities import Candle, Side, TF, Trigger, Zone, ZoneRole, ZoneState
from app.engine.level_signals import live_signals, scan_level_signals
from app.engine.paper_tracker import PaperTracker, closed_rows
from app.engine.params import DEFAULT_PARAMS
from app.engine.risk import build_plan

H = 3600
T0 = 1_795_000_000 // H * H


def hbars(spec):
    lead = [Candle(T0 + i * H, 3600.0, 3603.0, 3597.0, 3600.0) for i in range(40)]
    return lead + [Candle(T0 + (40 + i) * H, *row) for i, row in enumerate(spec)]


def scan(cs, level, p=DEFAULT_PARAMS):
    return scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [], [{"tf": "H1", "price": level}], cs[-1].ts + 2 * H, p)


def zone(top, bottom):
    return Zone(id="z", tf=TF.H1, top=top, bottom=bottom, state=ZoneState.VALID, touches=[], pokes=0, breaks=0,
                first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)


def trig(c):
    return Trigger("REJECTION_CLOSE", TF.H1, Side.BUY, c, 0, 1.0, 0.6, rejection=c, rejection_idx=0)


# ---- risk -------------------------------------------------------------------------------------------------------
def test_sub_2_to_1_is_allowed_with_a_badge_when_gate_is_warn_but_blocked_when_strict():
    c = Candle(T0, 3538.0, 3540.0, 3530.0, 3539.0)
    tgt = [zone(3548.0, 3546.0)]                                              # next opposing zone ~$7 away -> RR < 2
    strict, why = build_plan(Side.BUY, trig(c), zone(3532, 3531), tgt, 25.0)
    assert strict is None and "R4" in why                                     # mode engine default: unchanged
    p = replace(DEFAULT_PARAMS, rr_gate="warn")
    plan, _ = build_plan(Side.BUY, trig(c), zone(3532, 3531), tgt, 25.0, p=p)
    assert plan and plan.rr_tp1 < 2 and plan.rr_warning == f"RR {plan.rr_tp1:.1f}:1 (<2:1 target)"
    assert plan.tp1 and plan.tp2 and plan.tp2 != plan.tp1


def test_stop_over_17_is_clamped_with_metadata_and_never_below_10():
    wide = Candle(T0, 3551.0, 3556.0, 3515.0, 3548.0)
    p = replace(DEFAULT_PARAMS, sl_over_cap="clamp", rr_gate="warn")        # projected TP1 = 2R of $17 = ~1R structural
    plan, _ = build_plan(Side.BUY, trig(wide), zone(3532, 3531), [], 25.0, p=p)
    assert abs(plan.entry - plan.sl) == 17.0 and plan.sl_clamped and plan.sl_structural_usd > 17
    assert build_plan(Side.BUY, trig(wide), zone(3532, 3531), [], 25.0)[0] is None   # default skip still locked
    tight = Candle(T0, 3538.0, 3539.5, 3537.0, 3539.0)
    plan, _ = build_plan(Side.BUY, trig(tight), zone(3532, 3531), [], 25.0, p=p)
    assert abs(plan.entry - plan.sl) == 10.0 and plan.sl_clamped


# ---- pin-candle is detected as a real entry trigger -------------------------------------------------------------
def test_pin_candle_at_marked_level_is_an_actual_entry_with_sl_tp1_tp2():
    sigs = scan(hbars([(3538.0, 3540.0, 3530.0, 3539.0)]), 3532.107)          # 80% lower wick, closes above the line
    s = sigs[0]
    assert s["kind"] == "REJECTION_CLOSE" and s["trigger_type"] == "Pin-Candle" and s["side"] == "BUY"
    assert s["entry"] == 3539.0 and 10.0 <= s["risk_usd"] <= 17.0 and s["sl"] < s["entry"] < s["tp1"] < s["tp2"]
    assert s["counts"] is True and s["class"] == "counts" and s["rr_warning"] is None


def test_wide_wick_pin_becomes_a_clamped_entry_not_a_skip():
    s = scan(hbars([(3551.36, 3556.36, 3515.78, 3548.78)]), 3532.107)[0]
    assert s["risk_usd"] == 17.0 and s["sl_clamped"] and s["sl_structural_usd"] > 17 and s["tp1"] and s["tp2"]


# ---- paper tracker ----------------------------------------------------------------------------------------------
def sig(i, ts, counts=True, extra=False, **kw):
    d = {"id": i, "side": "BUY", "entry": 100.0, "sl": 88.0, "tp1": 124.0, "tp2": 136.0, "rr1": 2.0, "rr2": 3.0,
         "close_ts": ts, "tf": "H1", "kind": "REJECTION_CLOSE", "trigger_type": "Pin-Candle", "counts": counts,
         "extra": extra, "rr_warning": "RR 1.2:1 (<2:1 target)" if extra else None}
    return {**d, **kw}


def bar(ts, o, h, l, c):
    return Candle(ts, o, h, l, c)


def test_counts_signal_is_active_immediately_and_tracks_mfe_then_tp2(tmp_path):
    t = PaperTracker(str(tmp_path / "c.csv"), str(tmp_path / "s.json"))
    ts = 1_800_000_000 // 300 * 300
    assert t.ingest([sig("BUY-H1-1", ts)]) == 1
    assert len(t.active("counts")) == 1 and t.active("shadow") == []          # active before any bar arrives
    t.update([bar(ts, 100, 110, 99, 105)], ts + 300)
    v = t.active("counts")[0]
    assert v["mfe_usd"] == 10.0 and v["mfe_pips"] == 100.0 and v["mae_usd"] == 1.0
    t.update([bar(ts + 300, 105, 140, 104, 138)], ts + 600)
    v = t.views("counts")[0]
    assert v["status"] == "TP2" and v["r"] == 3.0 and v["pnl_usd"] == 36.0 and v["pnl_pips"] == 360.0
    assert closed_rows(str(tmp_path / "c.csv"))[0]["status"] == "TP2"          # logged on close


def test_stop_first_tp1_kept_and_expiry(tmp_path):
    ts = 1_800_000_000 // 300 * 300
    t = PaperTracker("", "")
    t.ingest([sig("a", ts), sig("b", ts + 3600, counts=False, extra=True)])
    t.update([bar(ts, 100, 125, 99, 120), bar(ts + 300, 120, 121, 80, 85)], ts + 600)   # TP1 then stop
    a = next(v for v in t.views() if v["id"] == "a")
    assert a["status"] == "TP1" and a["r"] == 2.0
    t2 = PaperTracker("", "")
    t2.ingest([sig("c", ts)])
    t2.update([bar(ts, 100, 101, 87, 90)], ts + 300)                                     # SL and wick same bar: SL
    assert t2.views()[0]["status"] == "SL" and t2.views()[0]["r"] == -1.0
    t3 = PaperTracker("", "")
    t3.ingest([sig("d", ts)])
    t3.update([bar(ts, 100, 104, 98, 103)], ts + 25 * 3600)
    assert t3.views()[0]["status"] == "EXP"


def test_extra_signals_go_to_shadow_and_never_touch_counts_stats(tmp_path):
    ts = 1_800_000_000 // 300 * 300
    t = PaperTracker("", "")
    t.ingest([sig("a", ts), sig("x", ts + 600, counts=False, extra=True),
              sig("y", ts + 1200, counts=True)])                                         # 2nd counts same day -> cap -> shadow
    assert [v["id"] for v in t.views("counts")] == ["a"]
    assert {v["id"] for v in t.views("shadow")} == {"x", "y"}
    capped = PaperTracker("", "", max_trades_per_day=2)
    capped.ingest([sig("a", ts), sig("y", ts + 1200)])
    assert len(capped.views("counts")) == 2                                              # explicit override


def test_active_trade_survives_restart_and_is_not_reopened(tmp_path):
    ts = 1_800_000_000 // 300 * 300
    args = (str(tmp_path / "c.csv"), str(tmp_path / "s.json"))
    t = PaperTracker(*args)
    t.ingest([sig("a", ts)])
    t.update([bar(ts, 100, 105, 99, 102)], ts + 300)
    t2 = PaperTracker(*args)
    assert len(t2.active("counts")) == 1
    t2.update([bar(ts + 300, 102, 140, 101, 139)], ts + 600)
    t3 = PaperTracker(*args)
    assert t3.active() == [] and t3.ingest([sig("a", ts)]) == 0


# ---- API --------------------------------------------------------------------------------------------------------
def test_performance_api_merges_counts_into_live_paper_and_keeps_shadow_separate(tmp_path, monkeypatch):
    from app.api import perf
    from app.core.auth import require_user
    ts = 1_800_000_000 // 300 * 300
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    t.ingest([sig("a", ts), sig("x", ts + 600, counts=False, extra=True)])
    t.update([bar(ts, 100, 140, 99, 138), bar(ts + 600, 100, 105, 99, 101), bar(ts + 900, 101, 102, 80, 85)], ts + 1200)
    t.ingest([sig("o", ts + 3 * 86400)])                         # still open; Monday (+1 day is a Saturday: closed-market rows
    t.update([], ts + 3 * 86400)                                 # are excluded from stats, see test_closed_market_stats_v5258)
    monkeypatch.setenv("PAPER_LOG_PATH", str(tmp_path / "none.csv"))
    monkeypatch.setenv("PAPER_LEVEL_LOG_PATH", log)
    monkeypatch.setenv("PAPER_LEVEL_STATE_PATH", st)
    app = FastAPI()
    app.include_router(perf.router)
    app.dependency_overrides[require_user] = lambda: None
    c = TestClient(app)
    d = c.get("/api/v1/performance?source=journal").json()
    o = d["overall"]
    assert o["signals"] == 2 and o["closed"] == 1 and o["open"] == 1 and o["outcomes"]["TP2"] == 1
    assert o["total_usd"] == 36.0 and o["max_dd_r"] == 0 and d["daily_cap"] == 1 and len(d["active"]) == 1
    assert d["shadow"]["signals"] == 1 and d["shadow"]["outcomes"]["SL"] == 1             # kept out of COUNTS stats
    sh = c.get("/api/v1/performance?source=journal&book=shadow").json()["overall"]
    assert sh["signals"] == 1 and sh["total_usd"] == -12.0 and sh["max_mfe_usd"] == 5.0           # moved +$5 before the stop


# ---- v5.24.1 review fixes ---------------------------------------------------------------------------------------
def test_h1_tradeable_signal_over_the_daily_cap_lands_in_shadow_not_dropped():
    ts = 1_800_000_000 // 300 * 300
    scan_shaped = sig("cap", ts, counts=False, extra=False, tradeable=True, **{"class": "counts"})
    t = PaperTracker("", "")
    assert t.ingest([scan_shaped]) == 1
    assert [v["id"] for v in t.views("shadow")] == ["cap"] and t.views("counts") == []
    nt = PaperTracker("", "")                                                # a no-trade (not tradeable) stays untracked
    assert nt.ingest([sig("nt", ts, counts=False, extra=False, tradeable=False, **{"class": "no_trade"})]) == 0


def test_h2_clamped_stop_with_structural_rr_under_2_is_extra_not_counts():
    wide = Candle(T0, 3551.0, 3556.0, 3515.0, 3548.0)                        # wick needs ~$33.6, clamped to $17
    p = replace(DEFAULT_PARAMS, sl_over_cap="clamp", rr_gate="warn")
    near = [zone(3592.0, 3590.0)]                                            # TP1 ~$42 away: 2.5R executed, 1.25R structural
    plan, _ = build_plan(Side.BUY, trig(wide), zone(3532, 3531), near, 25.0, p=p)
    assert plan.sl_clamped and plan.rr_tp1 >= 2 and plan.rr_structural < 2
    assert "Structural RR" in plan.rr_warning and "$17 clamp" in plan.rr_warning and "wick stop" in plan.rr_warning
    far = [zone(3640.0, 3638.0)]                                             # ~$90 away: structural RR >= 2 -> clean
    plan, _ = build_plan(Side.BUY, trig(wide), zone(3532, 3531), far, 25.0, p=p)
    assert plan.sl_clamped and plan.rr_structural >= 2 and plan.rr_warning is None
    strict, why = build_plan(Side.BUY, trig(wide), zone(3532, 3531), near, 25.0,
                             p=replace(DEFAULT_PARAMS, sl_over_cap="clamp"))
    assert strict is None and "R4" in why


def test_h3_tp1_then_stop_records_exit_at_tp1_with_consistent_pnl_and_r():
    ts = 1_800_000_000 // 300 * 300
    t = PaperTracker("", "")
    t.ingest([sig("a", ts)])
    t.update([bar(ts, 100, 125, 99, 120), bar(ts + 300, 120, 121, 80, 85)], ts + 600)
    v = t.views()[0]
    assert v["status"] == "TP1" and v["exit"] == 124.0 and v["r"] == 2.0 and v["pnl_usd"] == 24.0
    assert v["pnl_pips"] == 240.0 and v["mae_usd"] == 20.0                   # uncapped: the stop bar went $20 against us
    t.update([], ts + 25 * 3600)
    assert t.views()[0]["exit"] == 124.0                                      # expiry path agrees


def test_h4_tradeable_m15_beats_a_sub_2r_h1_extra_on_same_level_side_and_hour():
    h1 = hbars([(3536.0, 3540.0, 3531.0, 3539.0)])                            # H1 pin, entry 3539
    hr = h1[-1].ts
    m15 = [Candle(hr - 40 * 900 + i * 900, 3600.0, 3603.0, 3597.0, 3600.0) for i in range(40)]
    m15 += [Candle(hr, 3531.0, 3533.0, 3524.0, 3532.0)]                       # M15 pin in the SAME UTC hour, entry 3532
    target = Zone(id="t", tf=TF.H1, top=3555.0, bottom=3553.0, state=ZoneState.VALID, touches=[], pokes=0,
                  breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.RESISTANCE)
    now = hr + 2 * H
    out = scan_level_signals({TF.H1: h1, TF.M15: m15}, {TF.H1: 25.0, TF.M15: 10.0}, [target],
                             [{"tf": "H1", "price": 3532.107}], now)
    by_tf = {s["tf"]: s for s in out}
    assert len(out) == 1, [(s["tf"], s["rr1"], s["tradeable"]) for s in out]
    assert out[0]["tf"] == "M15" and out[0]["tradeable"] is True and out[0]["rr1"] >= 2 and out[0]["counts"] is True


def test_m1_live_counts_uses_same_utc_day_history_before_the_signal_close():
    cs = hbars([(3538.0, 3540.0, 3530.0, 3539.0)])
    pin = cs[-1]
    close_ts = pin.ts + H
    now = close_ts + 600
    kw = dict(candles_by_tf={TF.H1: cs}, atr_by_tf={TF.H1: 25.0}, zones=[], marked=[{"tf": "H1", "price": 3532.107}],
              price=3539.0, now=now)
    assert close_ts // 86400 == (close_ts - 1) // 86400                       # same UTC day as the history row below
    free = live_signals(**kw, history=[])[0]
    assert free["counts"] is True
    earlier = {"counts": True, "close_ts": close_ts - 1}                      # counted earlier the same UTC day
    assert live_signals(**kw, history=[earlier])[0]["counts"] is False
    twin = {"counts": True, "close_ts": close_ts}                             # its own scan twin: excluded
    assert live_signals(**kw, history=[twin])[0]["counts"] is True


def test_m2_m3_m7_m8_ledger_hygiene(tmp_path):
    ts = 1_800_000_000 // 300 * 300
    log, st = tmp_path / "c.csv", tmp_path / "s.json"
    log.write_text("")                                                        # 0-byte file: header must still be written
    t = PaperTracker(str(log), str(st))
    t.ingest([sig("a", ts, sl_structural_usd=33.6, sl_clamped=True)])
    assert st.exists()                                                        # ingest persists immediately
    t.update([bar(ts, 100, 101, 70, 90)], ts + 300)                           # went $30 against a $12 stop: MAE uncapped
    rows = closed_rows(str(log))
    assert rows[0]["sl_structural_usd"] == 33.6 and rows[0]["mae_usd"] == 30.0 and rows[0]["mae_points"] == 30.0
    assert t.views()[0]["mae_points"] == 30.0 and t.views()[0]["sl_structural_usd"] == 33.6
    # older CSV (no new columns) is migrated, old rows keep their data, a copy is kept
    old = tmp_path / "old.csv"
    old.write_text("id,book,side,opened_utc,outcome,entry,sl\nold1,counts,BUY,2026-11-22 02:00,SL,100,88\n")
    t2 = PaperTracker(str(old), "")
    t2.ingest([sig("b", ts)])
    t2.update([bar(ts, 100, 101, 80, 85)], ts + 300)
    ids = [r["id"] for r in closed_rows(str(old))]
    assert ids == ["old1", "b"] and (tmp_path / "old.csv.premigrate.bak").exists()
    # corrupt state falls back to .bak and is logged, not swallowed
    t3 = PaperTracker("", str(st))
    t3.ingest([sig("c", ts + 86400)])
    t3.ingest([sig("d", ts + 2 * 86400)])                                     # second save makes a .bak of the first
    st.write_text("{not json")
    assert {v["id"] for v in PaperTracker("", str(st)).active()} == {"c"}


def test_shadow_audit_list_comes_from_the_same_ledger_and_never_touches_counts_stats(tmp_path, monkeypatch):
    from app.api import perf
    from app.core.auth import require_user
    ts = 1_800_000_000 // 300 * 300
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    zone = {"zone_top": 3532.107, "zone_bottom": 3532.107, "zone_tf": "H1"}
    t.ingest([sig("a", ts, **zone),                                                           # COUNTS, wins TP2
              sig("x1", ts + 600, counts=False, extra=True, **zone),                         # sub-2:1 extra -> SL
              sig("x2", ts + 1200, counts=False, extra=False, tradeable=True, **zone),       # over the daily cap -> shadow
              sig("x3", ts + 1800, counts=False, extra=True, **zone)])                       # stays open
    t.update([bar(ts, 100, 140, 99, 138), bar(ts + 600, 100, 101, 80, 85), bar(ts + 1200, 100, 101, 80, 85)], ts + 1500)
    monkeypatch.setenv("PAPER_LOG_PATH", str(tmp_path / "none.csv"))
    monkeypatch.setenv("PAPER_LEVEL_LOG_PATH", log)
    monkeypatch.setenv("PAPER_LEVEL_STATE_PATH", st)
    app = FastAPI()
    app.include_router(perf.router)
    app.dependency_overrides[require_user] = lambda: None
    c = TestClient(app)
    for book in ("counts", "shadow"):                                                        # works with the book toggle
        d = c.get(f"/api/v1/performance?source=journal&book={book}").json()
        assert d["shadow_total"] == 3 and [v["id"] for v in d["shadow_trades"]] == ["x3", "x2", "x1"]   # newest first
        assert all(v["book"] == "shadow" for v in d["shadow_trades"])                        # never a COUNTS trade
    d = c.get("/api/v1/performance?source=journal").json()
    assert d["overall"]["signals"] == 1 and d["overall"]["total_usd"] == 36.0 and d["overall"]["wins"] == 1   # COUNTS only
    by = {v["id"]: v for v in d["shadow_trades"]}
    assert by["x1"]["status"] == "SL" and by["x1"]["r"] == -1.0 and by["x1"]["open"] is False
    assert by["x3"]["open"] is True and by["x3"]["status"] == "OPEN"
    assert by["x1"]["zone_top"] == 3532.107 and by["x1"]["zone_tf"] == "H1" and by["x1"]["tp2"] == 136.0
    assert "mae_usd" in by["x1"] and "mfe_usd" in by["x1"] and by["x1"]["pnl_pips"] == -120.0
    assert by["x1"]["rr_warning"] and by["x2"]["rr_warning"] is None
    assert len(open(log).read().splitlines()) == 4                                           # header + 3 closed: no duplicates
    assert PaperTracker(log, st).ingest([sig("x1", ts + 600, counts=False, extra=True)]) == 0   # not re-ingested


def test_csv_header_gains_the_zone_columns_in_place_with_a_premigrate_backup(tmp_path):
    import csv
    from app.engine.paper_tracker import CSV_COLUMNS
    ts = 1_800_000_000 // 300 * 300
    zone_cols = ["zone_top", "zone_bottom", "zone_tf"]
    old_head = [c for c in CSV_COLUMNS if c not in zone_cols]                  # the ledger header before the zone columns
    path = tmp_path / "c.csv"
    path.write_text(",".join(old_head) + "\n" + "old1,shadow,BUY,Zone,FULL_CANDLE,H1,2026-11-22 02:00,2026-11-22 06:05,"
                    "4043.55,4033.55,4048.96,4051.17,10.0,0.54,0.76,RR 0.5:1,1,TP2,4051.17,0.76,7.6,76.0,8.18,81.8,4.12,41.2,4.12,\n")
    before = path.read_text()
    t = PaperTracker(str(path), "")
    t.ingest([sig("new1", ts, counts=False, extra=True, zone_top=3532.107, zone_bottom=3532.107, zone_tf="H1")])
    t.update([bar(ts, 100, 101, 80, 85)], ts + 300)                           # closes on the next update -> logs a row
    with open(path, newline="") as f:
        rd = csv.DictReader(f)
        rows = list(rd)
        assert rd.fieldnames == CSV_COLUMNS                                    # header rewritten in place
    assert (tmp_path / "c.csv.premigrate.bak").read_text() == before           # untouched copy of the old file
    assert [r["id"] for r in rows] == ["old1", "new1"]
    assert rows[0]["zone_top"] == "" and rows[0]["entry"] == "4043.55"         # old row kept, zone blank
    assert rows[1]["zone_top"] == "3532.107" and rows[1]["zone_tf"] == "H1"
    assert closed_rows(str(path))[1]["zone_top"] == 3532.107
