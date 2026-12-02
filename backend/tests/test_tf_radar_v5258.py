"""v5.25.8 snapshot.tf_radar: per-timeframe structure, early-watch moves and signal / block reasons. Display only."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.engine.entities import TF, Touch, ZoneRole, ZoneState
from app.engine.strategy_engine import StrategyEngine
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.tf_radar import NOT_RUN_REASON, build_tf_radar, live_verdict
from app.models.schemas import SignalSnapshot
from tests.test_channels import BULL_AFTER, h1_series, now_after, zone

TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"]
CASES = json.loads((Path(__file__).parent / "fixtures" / "live_verdict_cases.json").read_text())
NOW = 1_795_000_000


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_live_verdict_precedence_and_reason(case):
    state, reason, _ = live_verdict(case["signal"])
    assert state == case["verdict"] and case["reason"] in reason


def ladder(**by_tf):
    return [{"tf": tf, "status": "WAITING", "side": None, "next_close": 1, **by_tf.get(tf, {})} for tf in ("M5", "M15", "M30", "H1")]


def radar(live=(), signals=(), channels=(), chsigs=(), patterns=None, zones=None, price=3700.0):
    return build_tf_radar(price, NOW, 10.0, list(live), list(signals), list(channels), list(chsigs), patterns or {}, zones or {})


def row(r, tf):
    return next(x for x in r["rows"] if x["tf"] == tf)


def test_one_row_per_timeframe_without_m1_and_empty_is_honest():
    r = radar()
    assert [x["tf"] for x in r["rows"]] == TFS and r["early"] == [] and r["trade"]["state"] == "NO_READ"
    for tf in ("H4", "D1", "W1"):
        assert row(r, tf)["signal"] == {**row(r, tf)["signal"], "run": False, "state": "NOT_RUN", "reason": NOT_RUN_REASON}
    assert row(r, "W1")["patterns"]["run"] is False and row(r, "M5")["patterns"]["run"] is True
    assert all(row(r, tf)["channel"]["state"] == "NONE" and row(r, tf)["broken_zone"] is None for tf in TFS)


def test_blocked_live_trade_names_the_pattern_conflict_on_its_own_timeframe():
    why = "pattern conflict: Double Top H1 confirmed, neckline 3,640.00"
    live = {"state": "CONFIRMED", "side": "BUY", "tf": "M5", "pattern_conflict": why, "tradeable": False, "counts": False,
            "ladder": ladder(M5={"status": "PIN", "side": "BUY"}, M15={"status": "NONE"})}
    r = radar(live=[live])
    assert r["trade"] == {**r["trade"], "state": "NO_TRADE", "tf": "M5", "reason": "NO TRADE · pattern conflict", "detail": why}
    assert row(r, "M5")["signal"]["detail"] == why
    assert row(r, "M15")["signal"]["state"] == "NOT_CONFIRMED"
    s = row(r, "M30")["signal"]
    assert s["state"] == "WAITING" and s["next_close"] == (NOW // 1800 + 1) * 1800 and "30m close" in s["reason"]


def test_waiting_read_and_agreeing_or_opposing_timeframes():
    w = radar(live=[{"state": "WAITING", "side": None, "waiting_for": "M15", "waiting_until": 99, "ladder": ladder()}])
    assert w["trade"]["state"] == "WAITING" and w["trade"]["waiting_for"] == "M15" and w["trade"]["waiting_until"] == 99
    d = radar(live=[{"state": "CONFIRMED", "side": "BUY", "tf": "M5", "tradeable": True, "counts": True,
                     "ladder": ladder(M5={"side": "BUY"}, M15={"side": "SELL"})}])
    assert d["trade"]["state"] == "DISAGREE" and row(d, "M15")["signal"]["state"] == "OPPOSES"


def test_last_signal_says_why_it_did_not_count():
    base = {"side": "SELL", "close_ts": NOW - 60, "tradeable": True, "counts": False}
    got = lambda o: row(radar(signals=[{**base, "tf": "M15", **o}]), "M15")["signal"]["last"]
    assert got({}) == {"side": "SELL", "close_ts": NOW - 60, "status": "not counted", "reason": "1 trade per UTC day already used"}
    assert got({"counts": True})["status"] == "counted"
    assert got({"tradeable": False, "blocked": "RR too low"}) ["reason"] == "RR too low"
    assert got({"pattern_conflict": "pattern conflict: X", "tradeable": False})["status"] == "blocked"
    assert got({"extra": True, "rr_warning": "RR 1.2:1", "tradeable": False})["status"] == "extra (shadow)"


def ch(tf, status, line=3699.0, direction="BULLISH"):
    return {"tf": tf, "status": status, "upper": {"value_now": line}, "lower": {"value_now": line - 40},
            "breakout": None if status == "INSIDE" else {"direction": direction, "trendline": "upper"}, "bars_since_breakout": 2, "expiry_bars_left": 10}


def test_channel_states_retest_uses_the_engine_pad_and_dead_channels_are_not_early_moves():
    # pad = 0.15 x M5 ATR 10 = $1.50: $1.00 from the line is at it, $5 is not
    r = radar(channels=[ch("M5", "BREAKOUT", 3699.0), ch("M15", "BREAKOUT", 3695.0), ch("M30", "PULLBACK_ENTRY"), ch("H1", "EXPIRED"),
                        ch("H4", "INVALIDATED"), ch("D1", "INSIDE", 3720.0), ch("W1", "UNCONFIRMED")])
    assert [row(r, tf)["channel"]["state"] for tf in TFS] == ["BREAKOUT", "BREAKOUT", "PULLBACK_ENTRY", "EXPIRED", "INVALIDATED", "INSIDE", "UNCONFIRMED"]
    assert row(r, "M5")["channel"]["at_line"] is True and row(r, "M15")["channel"]["at_line"] is False
    assert [(e["tf"], e["kind"], e["direction"]) for e in r["early"]] == [("M5", "retest", "UP"), ("M15", "breakout", "UP"), ("M30", "pullback", "UP")]
    assert row(r, "H1")["channel"]["at_line"] is False


def test_channel_shadow_signal_is_attached_to_its_channel_timeframe_with_its_block_reason():
    sig = {"side": "BUY", "close_ts": 5, "tradeable": False, "blocked": "projected TP1", "tf": "M5", "channel": {"tf": "H4"}}
    r = radar(chsigs=[sig])
    assert row(r, "H4")["channel"]["signal"] == {"side": "BUY", "close_ts": 5, "tradeable": False, "reason": "projected TP1", "backfill": None}
    assert row(r, "M5")["channel"]["signal"] is None and r["trade"]["state"] == "NO_READ"


def test_forming_pattern_and_neckline_retest_are_early_moves_confirmed_alone_is_not():
    p = {"name": "Double Top", "bias": "BEARISH", "status": "FORMING", "neckline": 3690.0, "at_neckline": False}
    r = radar(patterns={"M5": [p], "H1": [{**p, "status": "CONFIRMED"}], "H4": [{**p, "status": "CONFIRMED", "at_neckline": True}]})
    assert [(e["tf"], e["kind"], e["direction"]) for e in r["early"]] == [("M5", "forming", "DOWN"), ("H4", "retest", "DOWN")]
    assert row(r, "H1")["patterns"]["rows"][0]["status"] == "CONFIRMED"


def broken(top, bottom, from_side, state=ZoneState.BROKEN, tf=TF.H1):
    z = zone(top, bottom, ZoneRole.SUPPORT, tf)
    z.touches, z.flipped, z.state = [Touch(1, 1, from_side, bottom)], True, state
    return z


def test_broken_zone_direction_comes_from_the_original_side_and_the_nearest_one_wins():
    zones = {TF.H1: [broken(3600, 3590, "above"), broken(3701, 3699, "above")], TF.H4: [broken(3600, 3590, "below", ZoneState.RETESTED, TF.H4)],
             TF.M30: [zone(3701, 3699, ZoneRole.SUPPORT, TF.M30)]}                        # not broken: never listed
    r = radar(zones=zones)
    h1, h4 = row(r, "H1")["broken_zone"], row(r, "H4")["broken_zone"]
    assert (h1["direction"], h1["at_now"], h1["retested"], h1["top"]) == ("DOWN", True, False, 3701)
    assert (h4["direction"], h4["at_now"], h4["retested"], h4["distance"]) == ("UP", False, True, 100.0)
    assert row(r, "M30")["broken_zone"] is None
    assert [(e["tf"], e["kind"]) for e in r["early"]] == [("H1", "retest")]


def test_building_the_radar_changes_none_of_its_inputs():
    live = [{"state": "CONFIRMED", "side": "BUY", "tf": "M5", "tradeable": True, "counts": True, "ladder": ladder()}]
    sigs = [{"tf": "M5", "side": "BUY", "close_ts": NOW, "tradeable": True, "counts": True}]
    chans, zones = [ch("M5", "BREAKOUT")], {TF.H1: [broken(3600, 3590, "above")]}
    before = copy.deepcopy((live, sigs, chans, zones))
    radar(live=live, signals=sigs, channels=chans, zones=zones)
    assert (live, sigs, chans, zones) == before


def test_engine_exposes_the_radar_in_the_snapshot_and_it_matches_the_engine_results():
    h1 = h1_series(BULL_AFTER)
    eng = StrategyEngine(P)
    eng.run_all({TF.H1: h1}, price=h1[-1].c, now=now_after(h1))
    r = eng.tf_radar
    assert "tf_radar" in SignalSnapshot.model_fields and [x["tf"] for x in r["rows"]] == TFS
    assert eng.channels and row(r, "H1")["channel"]["state"] == eng.channels[0]["status"]
