"""v5.25.6: (1) the double-top / head-and-shoulders peak tolerance is widened (0.25 ATR / 0.10 % -> 1.20 ATR / 0.45 %) so a double top
whose peaks are ~$14 apart is one level; the neckline close rule and the FORMING / CONFIRMED / FALSE lifecycle are unchanged.
(2) pattern-conflict gate: a CONFIRMED opposing pattern (Double Top / H&S vs a BUY, Double Bottom / Inverse H&S vs a SELL) on a
timeframe >= the signal's, neckline within $30 of the zone band, demotes the signal to SHADOW (counts=False, note in rr_warning, not a
live BUY/SELL card). Zones, risk, RR and the close-outside rule are not touched."""
from __future__ import annotations

import logging
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.engine.entities import Candle, Pattern, Pivot, Side, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import gate_for_ingest, live_signals, pattern_conflict_note, scan_level_signals
from app.engine.paper_tracker import PaperTracker
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.patterns import detect, double, peak_tol
from app.engine.strategy_engine import StrategyEngine

H = 3600
H1_ATR = 13.36                                           # the real H1 ATR on 24 Nov 2026


# ---- the user's double top: peaks 3,689 / 3,675 ($14 apart), neckline 3,644 (v5.25.7 M1: the trough candle's BODY bottom; its wick low is 3,640), a 1h CLOSE below it at 3,624.62 -----------------------
def C(i, o, h, l, c):
    return Candle(i * H, o, h, l, c)


USER_DT = [C(0, 3650, 3660, 3645, 3655), C(1, 3655, 3675, 3652, 3672), C(2, 3672, 3689, 3668, 3680),
           C(3, 3680, 3682, 3660, 3662), C(4, 3662, 3665, 3645, 3648), C(5, 3648, 3650, 3640, 3644),
           C(6, 3644, 3660, 3641, 3658), C(7, 3658, 3670, 3655, 3668), C(8, 3668, 3675, 3662, 3666),
           C(9, 3666, 3667, 3650, 3652), C(10, 3652, 3654, 3641, 3645),
           C(11, 3645, 3646, 3622, 3624.62),                  # the 1h close below the neckline (3640 - 0.50)
           C(12, 3624.62, 3628, 3618, 3622)]
PA, PB, PC = Pivot(2, 2 * H, "H", 3689, 3680), Pivot(5, 5 * H, "L", 3640, 3644), Pivot(8, 8 * H, "H", 3675, 3666)
OLD = replace(P, pattern_equal_tol_atr=0.25, pattern_equal_tol_pct=0.10)


def pat(kind="DOUBLE_TOP", tf=TF.H1, neck=3640.0, status="CONFIRMED") -> Pattern:
    side = Side.SELL if kind in ("DOUBLE_TOP", "HEAD_SHOULDERS") else Side.BUY
    return Pattern(kind, tf, side, status, {"a": 1.0}, [1, 2], neck)


# ---- (a) tolerance + detection -----------------------------------------------------------------------------------------------------
def test_tolerance_old_and_new_values():
    assert (OLD.pattern_equal_tol_atr, OLD.pattern_equal_tol_pct) == (0.25, 0.10)
    assert (P.pattern_equal_tol_atr, P.pattern_equal_tol_pct) == (1.20, 0.45)
    assert round(peak_tol(H1_ATR, 3625.0, OLD), 2) == 3.34 and round(peak_tol(H1_ATR, 3625.0, P), 2) == 16.03


def test_the_users_double_top_is_confirmed_on_h1_with_the_new_tolerance_and_was_rejected_with_the_old():
    pt, why = double(USER_DT, TF.H1, PA, PB, PC, H1_ATR, P)
    assert pt is not None and pt.type == "DOUBLE_TOP" and pt.status == "CONFIRMED" and pt.direction is Side.SELL, why
    assert pt.neckline == 3644 and pt.break_ts == 11 * H and pt.key_prices == {"top1": 3689, "top2": 3675}
    assert [x.type for x in detect(USER_DT, TF.H1, [PA, PB, PC], H1_ATR, [], P)] == ["DOUBLE_TOP"]
    old, why_old = double(USER_DT, TF.H1, PA, PB, PC, H1_ATR, OLD)
    assert old is None and "$14.00 apart (limit $3.34)" in why_old


def test_the_neckline_close_rule_and_lifecycle_are_unchanged():
    wick_only = USER_DT[:11] + [C(11, 3645, 3646, 3622, 3644.5), C(12, 3644.5, 3646, 3630, 3644.2)]     # wick below, every close above 3643.50
    pt, _ = double(wick_only, TF.H1, PA, PB, PC, H1_ATR, P)
    assert pt is not None and pt.status == "FORMING" and pt.needs_close == "1h close below 3,643.50"
    inside_buffer = USER_DT[:11] + [C(11, 3645, 3646, 3630, 3643.7), C(12, 3643.7, 3645, 3635, 3643.8)]   # closes under 3644 but not by $0.50
    assert double(inside_buffer, TF.H1, PA, PB, PC, H1_ATR, P)[0].status == "FORMING"
    back_above = USER_DT[:12] + [C(12, 3624.62, 3660, 3624, 3655)]                                 # closes back above the neckline after the break
    assert double(back_above, TF.H1, PA, PB, PC, H1_ATR, P)[0].status == "FALSE"
    higher_peak = USER_DT[:9] + [C(9, 3666, 3700, 3650, 3695)] + USER_DT[10:]                      # closes above the higher peak before the break
    assert double(higher_peak, TF.H1, PA, PB, PC, H1_ATR, P)[0].status == "FALSE"


def test_peaks_beyond_the_new_tolerance_are_still_rejected():
    far = Pivot(8, 8 * H, "H", 3689 - 30.0, 3666)                                                   # $30 apart > $16.03
    pt, why = double(USER_DT, TF.H1, PA, PB, far, H1_ATR, P)
    assert pt is None and "$30.00 apart (limit $16.03)" in why


def test_engine_gate_patterns_returns_only_confirmed_ones_from_the_engines_own_detector():
    eng = StrategyEngine()
    an = SimpleNamespace(candles=USER_DT, structure=SimpleNamespace(pivots=[PA, PB, PC]), atr=H1_ATR)
    assert [(x.type, x.tf, x.status) for x in eng._gate_patterns({TF.H1: an}, {})] == [("DOUBLE_TOP", TF.H1, "CONFIRMED")]
    forming = SimpleNamespace(candles=USER_DT[:11], structure=SimpleNamespace(pivots=[PA, PB, PC]), atr=H1_ATR)
    assert eng._gate_patterns({TF.H1: forming}, {}) == []                                           # FORMING never gates


def test_a_failing_pattern_gate_is_logged_and_gates_nothing(monkeypatch, caplog):
    from app.engine import strategy_engine as se
    monkeypatch.setattr(se, "detect_patterns", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    an = SimpleNamespace(candles=USER_DT, structure=SimpleNamespace(pivots=[PA, PB, PC]), atr=H1_ATR)
    with caplog.at_level(logging.ERROR, logger="engine"):
        assert se.StrategyEngine()._gate_patterns({TF.H1: an}, {}) == []
    assert any("pattern-conflict gate patterns failed" in r.message and r.exc_info for r in caplog.records)


# ---- the gate rule itself ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("side,kind,expect", [
    ("BUY", "DOUBLE_TOP", True), ("BUY", "HEAD_SHOULDERS", True), ("BUY", "DOUBLE_BOTTOM", False), ("BUY", "INV_HEAD_SHOULDERS", False),
    ("SELL", "DOUBLE_BOTTOM", True), ("SELL", "INV_HEAD_SHOULDERS", True), ("SELL", "DOUBLE_TOP", False), ("SELL", "HEAD_SHOULDERS", False)])
def test_only_the_opposing_pattern_types_conflict(side, kind, expect):
    note = pattern_conflict_note(side, "M15", 3618.409, 3601.008, [pat(kind)])
    assert (note is not None) is expect


def test_pattern_timeframe_status_and_neckline_distance_conditions():
    z = (3618.409, 3601.008)
    ok = pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, 3640.0)])
    assert ok == "pattern conflict: Double Top H1 confirmed, neckline 3,640.00"
    assert pattern_conflict_note("BUY", "H1", *z, [pat("DOUBLE_TOP", TF.H1)]) is not None            # equal timeframe counts
    assert pattern_conflict_note("BUY", "H1", *z, [pat("DOUBLE_TOP", TF.M30)]) is None               # pattern timeframe BELOW the signal's
    assert pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, status="FORMING")]) is None
    assert pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, status="FALSE")]) is None
    assert pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, neck=3618.409 + 30.0)]) is not None   # exactly $30 away
    assert pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, neck=3618.409 + 30.01)]) is None
    assert pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, neck=3610.0)]) is not None            # neckline inside the band
    assert pattern_conflict_note("BUY", "M15", *z, [pat("DOUBLE_TOP", TF.H1, neck=3601.008 - 30.01)]) is None
    assert pattern_conflict_note("BUY", "M15", *z, None) is None and pattern_conflict_note("BUY", "M15", *z, []) is None
    both = pattern_conflict_note("BUY", "M5", *z, [pat("DOUBLE_TOP", TF.M15, 3625.0), pat("HEAD_SHOULDERS", TF.H4, 3645.0)])
    assert both == "pattern conflict: Head & Shoulders H4 confirmed, neckline 3,645.00"             # the highest timeframe is named


# ---- (b) a BUY at the 1h support zone with the double top confirmed -------------------------------------------------------------------
SUPPORT = Zone(id="H1-L-1795420800-3610", tf=TF.H1, top=3618.409, bottom=3601.008, state=ZoneState.VALID, touches=[1, 2, 3],
               pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.SUPPORT)
T0 = 1_795_000_000 // H * H
BUY_PIN = (3619.0, 3622.0, 3606.0, 3620.0)                       # 81% lower wick, 6% body, closes above the 3,618.41 band top
DT_CONFIRMED = pat("DOUBLE_TOP", TF.H1, 3640.0)


def h1_scan(patterns=None, row=BUY_PIN, zone=SUPPORT, marked=()):
    lead = [Candle(T0 + i * H, 3640.0, 3643.0, 3637.0, 3640.0) for i in range(40)]
    cs = lead + [Candle(T0 + 40 * H, *row)]
    now = cs[-1].ts + 2 * H
    return scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [zone] if zone else [], list(marked), now, P, patterns)


def test_buy_pin_at_the_h1_support_zone_without_a_pattern_is_a_normal_counts_signal():
    [s] = h1_scan()
    assert s["side"] == "BUY" and s["counts"] is True and s["tradeable"] is True and s["class"] == "counts"
    assert 10 <= s["entry"] - s["sl"] <= 17 and s["rr1"] >= 2.0 and "pattern_conflict" not in s and not s.get("rr_warning")


def test_buy_at_the_zone_with_the_double_top_confirmed_is_shadow_never_counts():
    [base] = h1_scan()
    [s] = h1_scan([DT_CONFIRMED])
    note = "pattern conflict: Double Top H1 confirmed, neckline 3,640.00"
    assert s["id"] == base["id"] and (s["entry"], s["sl"], s["tp1"], s["tp2"]) == (base["entry"], base["sl"], base["tp1"], base["tp2"])
    assert s["counts"] is False and s["tradeable"] is False and s["class"] == "extra" and s["extra"] is True
    assert s["shadow_only"] is True and s["pattern_conflict"] == note and note in s["rr_warning"] and s["blocked"] == note
    assert (s["sl_clamped"], s["risk_usd"]) == (base["sl_clamped"], base["risk_usd"])               # risk numbers untouched


def test_the_conflicted_signal_is_written_to_the_ledger_in_the_shadow_book_with_the_note(tmp_path):
    [s] = h1_scan([DT_CONFIRMED])
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    assert t.ingest(gate_for_ingest([s], s["close_ts"] + 60)) == 1
    [v] = t.views()
    assert v["book"] == "shadow" and "pattern conflict: Double Top H1 confirmed" in v["rr_warning"]
    assert t._counts_on_day(s["close_ts"] // 86400) == 0                                            # never the day's COUNTS slot


def test_a_conflicted_signal_does_not_take_the_daily_counts_slot_from_the_next_clean_one():
    lead = [Candle(T0 + i * H, 3640.0, 3643.0, 3637.0, 3640.0) for i in range(40)]
    cs = lead + [Candle(T0 + 40 * H, *BUY_PIN), Candle(T0 + 41 * H, 3640.0, 3643.0, 3637.0, 3640.0),
                 Candle(T0 + 42 * H, *BUY_PIN)]
    day = lambda s: s["close_ts"] // 86400
    out = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [SUPPORT], [], cs[-1].ts + 2 * H, P, None)
    assert [s["counts"] for s in out if day(s) == day(out[0])].count(True) == 1                      # baseline: one COUNTS a day
    gated = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [SUPPORT], [], cs[-1].ts + 2 * H, P, [DT_CONFIRMED])
    assert not any(s["counts"] for s in gated)


def live_ladder(patterns=None):
    tf5 = TF.M5.seconds
    touch = T0 + 10 * H
    lead = [Candle(touch - (40 - i) * tf5, 3640.0, 3641.0, 3639.0, 3640.0) for i in range(40)]
    cbt = {TF.M5: lead + [Candle(touch, *BUY_PIN)]}
    atr = {TF.M5: 4.0, TF.M15: 6.0, TF.M30: 8.0, TF.H1: 12.0}
    return live_signals(cbt, atr, [SUPPORT], [], 3620.0, touch + tf5 + 20, None, P, patterns)


def test_live_signal_is_a_normal_buy_without_a_pattern_and_not_a_live_buy_with_the_conflict():
    [ok] = live_ladder()
    assert ok["state"] == "CONFIRMED" and ok["side"] == "BUY" and ok["tradeable"] is True and ok["counts"] is True
    assert "pattern_conflict" not in ok
    [s] = live_ladder([DT_CONFIRMED])
    assert s["side"] == "BUY" and s["state"] == "CONFIRMED"                  # the read itself is unchanged ...
    assert s["tradeable"] is False and s["counts"] is False and s["extra"] is True and s["class"] == "extra"   # ... but it is no live card
    # v5.25.7 review F13: the live demotion is labelled exactly like the scan demotion (extra / class extra);
    # the frontend still shows "NO TRADE · pattern conflict" (liveVerdict checks pattern_conflict first).
    assert s["pattern_conflict"] == "pattern conflict: Double Top H1 confirmed, neckline 3,640.00" and s["blocked"] == s["pattern_conflict"]
    assert (s["entry"], s["sl"], s["tp1"]) == (ok["entry"], ok["sl"], ok["tp1"])


# ---- (c) a BUY with no opposing CONFIRMED pattern is unaffected ----------------------------------------------------------------------
@pytest.mark.parametrize("why,patterns", [
    ("none", None),
    ("same-direction double bottom", [pat("DOUBLE_BOTTOM", TF.H1, 3640.0)]),
    ("inverse head and shoulders", [pat("INV_HEAD_SHOULDERS", TF.H1, 3640.0)]),
    ("forming double top", [pat("DOUBLE_TOP", TF.H1, 3640.0, "FORMING")]),
    ("false double top", [pat("DOUBLE_TOP", TF.H1, 3640.0, "FALSE")]),
    ("potential double top", [pat("DOUBLE_TOP", TF.H1, 3640.0, "POTENTIAL")]),
    ("neckline more than $30 from the zone", [pat("DOUBLE_TOP", TF.H1, 3660.0)]),
    ("pattern on a lower timeframe than the signal", [pat("DOUBLE_TOP", TF.M30, 3640.0)]),
])
def test_buy_without_an_opposing_confirmed_pattern_is_unaffected(why, patterns):
    [base] = h1_scan()
    [s] = h1_scan(patterns)
    assert s == base, why
    assert s["counts"] is True and "pattern_conflict" not in s
    if "lower timeframe" not in why:          # the live read here is an M5 signal, and an M30 pattern is NOT lower than M5
        [live] = live_ladder(patterns)
        assert live["tradeable"] is True and "pattern_conflict" not in live, why


def test_the_gate_never_creates_or_promotes_a_signal_and_leaves_no_trade_rows_alone():
    assert h1_scan([DT_CONFIRMED], row=(3640.0, 3643.0, 3637.0, 3640.0)) == []                      # no pin -> still no signal
    # a candle that is no trade (plan refused) keeps its no_trade class and is not turned into a tracked shadow row
    lead = [Candle(T0 + i * H, 3640.0, 3643.0, 3637.0, 3640.0) for i in range(40)]
    cs = lead + [Candle(T0 + 40 * H, *BUY_PIN)]
    strict = replace(P, level_rr_gate="strict", level_sl_over_cap="skip")
    base = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [SUPPORT], [], cs[-1].ts + 2 * H, strict, None)
    gated = scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [SUPPORT], [], cs[-1].ts + 2 * H, strict, [DT_CONFIRMED])
    assert [s["class"] for s in base if s["class"] == "no_trade"] == [s["class"] for s in gated if s["class"] == "no_trade"]


# ---- (d) a SELL with a confirmed double bottom opposing it -------------------------------------------------------------------------
def test_sell_with_a_confirmed_double_bottom_is_flagged_the_same_way(tmp_path):
    sell_pin = (3672.3, 3682.0, 3671.5, 3672.0)                                                     # selling pin at the marked 3,672.568
    marked = [{"tf": "H1", "price": 3672.568}]
    [base] = h1_scan(None, sell_pin, None, marked)
    assert base["side"] == "SELL" and base["counts"] is True
    db = pat("DOUBLE_BOTTOM", TF.H1, 3690.0)
    [s] = h1_scan([db], sell_pin, None, marked)
    note = "pattern conflict: Double Bottom H1 confirmed, neckline 3,690.00"
    assert s["side"] == "SELL" and s["counts"] is False and s["tradeable"] is False and s["class"] == "extra"
    assert s["pattern_conflict"] == note and note in s["rr_warning"] and s["shadow_only"] is True
    [s2] = h1_scan([pat("INV_HEAD_SHOULDERS", TF.H4, 3690.0)], sell_pin, None, marked)
    assert s2["pattern_conflict"] == "pattern conflict: Inverse Head & Shoulders H4 confirmed, neckline 3,690.00"
    [s3] = h1_scan([pat("DOUBLE_TOP", TF.H1, 3690.0)], sell_pin, None, marked)                      # a SELL pattern agrees: no conflict
    assert s3 == base
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    assert t.ingest(gate_for_ingest([s], s["close_ts"] + 60)) == 1 and [v["book"] for v in t.views()] == ["shadow"]


def test_the_scan_cache_follows_the_gate_patterns_and_run_all_passes_them_to_the_scan(monkeypatch):
    """A new / changed CONFIRMED pattern must recompute the cached scan, and the scan receives the engine's gate patterns."""
    from app.engine import strategy_engine as se
    calls = []
    monkeypatch.setattr(se, "scan_level_signals", lambda *a, **k: calls.append(a[-1]) or [{"id": len(calls)}])
    eng = StrategyEngine()
    cbt = {tf: [Candle(T0, 3600.0, 3601.0, 3599.0, 3600.0)] for tf in se.LS_TFS}
    an = {tf: SimpleNamespace(atr=5.0) for tf in se.LS_TFS}
    eng._level_signals(cbt, an, {}, T0)
    eng._level_signals(cbt, an, {}, T0)
    assert len(calls) == 1 and calls[0] == []                                  # same inputs: cached
    eng.gate_patterns = [DT_CONFIRMED]
    eng._level_signals(cbt, an, {}, T0)
    assert len(calls) == 2 and calls[1] == [DT_CONFIRMED]                      # the pattern changed: recomputed, and passed in
    eng._level_signals(cbt, an, {}, T0)
    assert len(calls) == 2


def test_run_all_populates_gate_patterns_and_never_lets_the_gate_break_a_pass():
    from app.engine.params import ENGINE_TFS
    from tests.test_sweeps_v525 import bars, bearish_rows, now_after
    eng = StrategyEngine()
    data = {tf: bars(tf, bearish_rows()) for tf in ENGINE_TFS}
    eng.run_all(data, 3629.0, max(now_after(tf, cs) for tf, cs in data.items()))
    assert isinstance(eng.gate_patterns, list) and all(pt.status == "CONFIRMED" for pt in eng.gate_patterns)


# ---- v5.25.7 review: the gate must see every CONFIRMED pattern ---------------------------------------------------------------
def test_detect_keeps_a_confirmed_pattern_behind_a_newer_forming_one_of_the_same_kind(monkeypatch):
    """A newer FORMING double top used to hide an older CONFIRMED one from the gate (newest per kind won)."""
    from app.engine import patterns as pat_mod
    confirmed = Pattern("DOUBLE_TOP", TF.H1, Side.SELL, "CONFIRMED", {"top1": 3689.0, "top2": 3680.0}, [1, 2], 3640.0)
    forming = Pattern("DOUBLE_TOP", TF.H1, Side.SELL, "FORMING", {"top1": 3689.0, "top2": 3685.0}, [3, 4], 3650.0)
    pv = [Pivot(2, 2 * H, "H", 3689, 3680)]
    monkeypatch.setattr(pat_mod, "candidates", lambda *a, **k: [("DT", pv, forming, ""), ("DT", pv, confirmed, "")])
    out = detect([], TF.H1, pv, H1_ATR, [], P)
    assert [(x.type, x.status) for x in out] == [("DOUBLE_TOP", "FORMING"), ("DOUBLE_TOP", "CONFIRMED")]


def test_a_false_head_and_shoulders_does_not_suppress_a_double_top_on_the_same_swings(monkeypatch):
    """H&S beats a double top only while it is live: an invalidated (FALSE) H&S must not hide the double top."""
    from app.engine import patterns as pat_mod
    false_hs = Pattern("HEAD_SHOULDERS", TF.H1, Side.SELL, "FALSE", {"a": 1.0}, [1, 2], 3640.0)
    forming_dt = Pattern("DOUBLE_TOP", TF.H1, Side.SELL, "FORMING", {"top1": 3689.0, "top2": 3680.0}, [1, 2], 3640.0)
    pv = [Pivot(2, 2 * H, "H", 3689, 3680)]
    monkeypatch.setattr(pat_mod, "candidates", lambda *a, **k: [("HS", pv, false_hs, ""), ("DT", pv, forming_dt, "")])
    assert [x.type for x in detect([], TF.H1, pv, H1_ATR, [], P)] == ["HEAD_SHOULDERS", "DOUBLE_TOP"]


def test_tf_patterns_includes_m5_confirmed_patterns_for_the_gate():
    """A CONFIRMED M5 double top gates an M5 BUY (pattern TF >= signal TF): M5 used to be missing from the
    gate source entirely, so the rule could never fire on the execution timeframe."""
    m5 = [Candle(i * 300, c.o, c.h, c.l, c.c) for i, c in enumerate(USER_DT)]
    pivots = [Pivot(2, 2 * 300, "H", 3689, 3680), Pivot(5, 5 * 300, "L", 3640, 3644), Pivot(8, 8 * 300, "H", 3675, 3666)]
    an = SimpleNamespace(candles=m5, structure=SimpleNamespace(pivots=pivots), atr=H1_ATR)
    eng = StrategyEngine()
    assert [(x.type, x.tf, x.status) for x in eng._tf_patterns({TF.M5: an}, {})] == [("DOUBLE_TOP", TF.M5, "CONFIRMED")]
    assert [(x.type, x.tf) for x in eng._gate_patterns({TF.M5: an}, {})] == [("DOUBLE_TOP", TF.M5)]


def test_d1_pattern_stale_window_is_12_bars_not_a_flat_24_hours():
    """A D1 pattern that broke 48 h ago is still live (12 D1 bars = 12 days); one that broke 13 days ago is stale."""
    d1 = [Candle(i * 86400, c.o, c.h, c.l, c.c) for i, c in enumerate(USER_DT)]
    piv = [Pivot(2, 2 * 86400, "H", 3689, 3680), Pivot(5, 5 * 86400, "L", 3640, 3644), Pivot(8, 8 * 86400, "H", 3675, 3666)]
    pt, _ = double(d1 + [Candle(13 * 86400, 3622, 3625, 3620, 3622)], TF.D1, *piv, H1_ATR, P)
    assert pt is not None and pt.status == "CONFIRMED"                                  # broke 48 h ago: still live
    far = [Candle((13 + k) * 86400, 3622, 3625, 3620, 3622) for k in range(12)]          # 13 days after the break
    pt, why = double(d1 + far, TF.D1, *piv, H1_ATR, P)
    assert pt is None and why.startswith("stale") and "288 h" in why
