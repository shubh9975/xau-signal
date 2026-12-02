"""v5.25.8 ICT context: FVG, BOS, External / Internal pools, and sweeps / pools on every timeframe M5..W1. Context only."""
from __future__ import annotations

import pytest

from app.engine import ict as I
from app.engine import strategy_engine as SE
from app.engine.entities import Candle, TF
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.sweeps import DEFAULT_SWEEP, detect_pools, detect_sweeps
from app.models.schemas import SignalSnapshot
from tests.test_channels import BULL_AFTER, h1_series, now_after

ALL = [TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1]
T0 = 1_700_000_000
ATR = 10.0


def series(tf: TF, hl: list[tuple]) -> list[Candle]:
    """(high, low[, close]) rows; open = previous close."""
    out, prev = [], (hl[0][0] + hl[0][1]) / 2
    for i, row in enumerate(hl):
        h, l = row[0], row[1]
        c = row[2] if len(row) > 2 else (h + l) / 2
        out.append(Candle(T0 + i * tf.seconds, min(max(prev, l), h), h, l, c))
        prev = c
    return out


def end(cs, tf):
    return cs[-1].ts + tf.seconds


FLAT = [(101, 99)] * 4


# ---- FVG ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_bullish_and_bearish_gaps_on_every_timeframe(tf):
    up = series(tf, FLAT + [(100, 98), (112, 99, 111), (115, 105, 114), (116, 108)])
    g = [x for x in I.detect_fvgs(up, tf, ATR, end(up, tf)) if x["direction"] == "bullish"]
    assert [(x["tf"], x["bottom"], x["top"], x["status"], x["filled_pct"]) for x in g] == [(tf.value, 100, 105, "open", 0)]
    assert (g[0]["start_ts"], g[0]["mid_ts"], g[0]["confirm_ts"]) == (up[4].ts, up[5].ts, up[6].ts)
    down = series(tf, FLAT + [(102, 100), (101, 88, 89), (95, 85, 86), (92, 84)])
    g = [x for x in I.detect_fvgs(down, tf, ATR, end(down, tf)) if x["direction"] == "bearish"]
    assert [(x["bottom"], x["top"], x["status"]) for x in g] == [(95, 100, "open")]
    assert all(x["role"] == "context" and x["counts"] is False and x["creates_trade"] is False for x in g)


def test_gap_fills_partially_then_fully_and_a_gap_under_the_floor_is_ignored():
    base = FLAT + [(100, 98), (112, 99, 111), (115, 105, 114)]
    part = series(TF.H1, base + [(112, 103, 110)])
    g = I.detect_fvgs(part, TF.H1, ATR, end(part, TF.H1))
    assert [(x["status"], x["filled_pct"]) for x in g if x["bottom"] == 100] == [("open", 40)]
    full = series(TF.H1, base + [(112, 103, 110), (111, 100, 101)])
    g = [x for x in I.detect_fvgs(full, TF.H1, ATR, end(full, TF.H1)) if x["bottom"] == 100]
    assert [(x["status"], x["filled_pct"], x["filled_ts"]) for x in g] == [("filled", 100, full[-1].ts)]
    tiny = series(TF.H1, [(104, 98), (106, 100), (108, 104.9)])                        # 0.9 gap < max(0.5, 0.1 x ATR) = 1.0
    wide = series(TF.H1, [(104, 98), (106, 100), (108, 105.0)])
    assert I.detect_fvgs(tiny, TF.H1, ATR, end(tiny, TF.H1)) == [] and len(I.detect_fvgs(wide, TF.H1, ATR, end(wide, TF.H1))) == 1


def test_fvg_uses_closed_candles_only():
    cs = series(TF.H1, FLAT + [(100, 98), (112, 99, 111), (115, 105, 114)])
    assert I.detect_fvgs(cs, TF.H1, ATR, end(cs, TF.H1) - 1) == []


# ---- BOS ---------------------------------------------------------------------------------------------------------------------
SWING_HIGH = [(101, 99), (101, 99), (101, 99), (110, 100), (102, 98), (101, 97), (101, 98)]      # swing high 110 at bar 3
SWING_LOW = [(101, 99), (101, 99), (101, 99), (100, 90), (102, 98), (103, 99), (102, 99)]         # swing low 90 at bar 3


@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_a_closed_candle_beyond_the_swing_is_a_break_on_every_timeframe(tf):
    up = series(tf, SWING_HIGH + [(113, 101, 111), (114, 108, 112)])
    b = I.detect_bos(up, tf, ATR, end(up, tf))
    assert [(x["tf"], x["direction"], x["level"], x["swing_ts"], x["break_ts"]) for x in b] == [(tf.value, "bullish", 110, up[3].ts, up[7].ts)]   # once
    down = series(tf, SWING_LOW + [(99, 87, 88), (90, 86, 87)])
    b = I.detect_bos(down, tf, ATR, end(down, tf))
    assert [(x["direction"], x["level"], x["break_ts"]) for x in b] == [("bearish", 90, down[7].ts)]
    assert b[0]["counts"] is False and b[0]["creates_trade"] is False


def test_a_wick_or_a_close_within_the_buffer_is_not_a_break_and_the_swing_must_be_confirmed():
    wick = series(TF.H1, SWING_HIGH + [(115, 101, 109), (111, 105, 110.4)])             # wick through; close only +0.4 (< $0.50)
    assert I.detect_bos(wick, TF.H1, ATR, end(wick, TF.H1)) == []
    early = series(TF.H1, [(101, 99)] * 3 + [(110, 100), (102, 98), (113, 101, 112)])   # only 1 bar after the high: not a swing yet
    assert I.detect_bos(early, TF.H1, ATR, end(early, TF.H1)) == []
    forming = series(TF.H1, SWING_HIGH + [(113, 101, 111)])
    assert I.detect_bos(forming, TF.H1, ATR, end(forming, TF.H1) - 1) == []


def test_scan_covers_m5_to_w1_never_m1():
    shape = SWING_HIGH + [(113, 101, 111), (118, 114, 116), (122, 117, 121)]
    data = {tf: series(tf, shape) for tf in ALL + [TF.M1]}
    fvgs, bos = I.scan_ict(data, {tf: ATR for tf in data}, T0 + 100 * TF.W1.seconds)
    assert {x["tf"] for x in fvgs} == {x["tf"] for x in bos} == {t.value for t in ALL}


# ---- sweeps and pools on every timeframe (audit) ------------------------------------------------------------------------------
BASE = [(100 + (i % 2), 95) for i in range(8)]
POOLS = BASE + [(130, 112), (110, 96), (104, 95), (103, 95), (120, 108), (108, 96), (104, 95), (103, 95), (105, 97), (104, 96), (103, 96)]


@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_a_sweep_and_the_pools_are_found_on_every_timeframe(tf):
    cs = series(tf, BASE + [(120, 108), (108, 96), (104, 95), (103, 95), (105, 97), (122, 104, 112), (106, 98)])
    sw = [s for s in detect_sweeps(cs, tf, ATR, end(cs, tf)) if s["type"] == "bearish"]
    assert [(s["tf"], s["level"]) for s in sw] == [(tf.value, 120)]
    pools = detect_pools(series(tf, POOLS), tf, ATR, end(series(tf, POOLS), tf))
    assert {(p["tf"], p["level"]) for p in pools if p["type"] == "high"} == {(tf.value, 130), (tf.value, 120)}


def test_the_range_extreme_is_external_and_a_pool_inside_the_range_is_internal():
    cs = series(TF.H1, POOLS)
    got = {p["level"]: p["liquidity"] for p in detect_pools(cs, TF.H1, ATR, end(cs, TF.H1)) if p["type"] == "high"}
    assert got == {130: "external", 120: "internal"}
    equal = series(TF.H1, POOLS[:12] + [(130.8, 112)] + POOLS[13:])                    # equal highs at the extreme (within 0.15 x ATR)
    top = [p for p in detect_pools(equal, TF.H1, ATR, end(equal, TF.H1)) if p["type"] == "high"]
    assert [(p["touches"], p["liquidity"]) for p in top] == [(2, "external")]


def test_a_swept_extreme_keeps_the_external_label_it_had_before_the_sweep():
    cs = series(TF.H1, BASE + [(120, 108), (108, 96), (104, 95), (103, 95), (105, 97), (122, 104, 112), (106, 98)])
    ids = {s["id"] for s in detect_sweeps(cs, TF.H1, ATR, end(cs, TF.H1))}
    got = [p for p in detect_pools(cs, TF.H1, ATR, end(cs, TF.H1), ids) if p["status"] == "SWEPT"]
    assert [(p["level"], p["liquidity"]) for p in got] == [(120, "external")]


# ---- the two approved pool fixes -----------------------------------------------------------------------------------------------
OLD = BASE + [(120, 108), (108, 96)] + [(104, 95)] * 70


def pools_at(rows, ids=frozenset(), level=None):
    cs = series(TF.H1, rows)
    out = [p for p in detect_pools(cs, TF.H1, ATR, end(cs, TF.H1), set(ids)) if p["type"] == "high"]
    return out if level is None else [p for p in out if p["level"] == level]


def test_a_pool_older_than_the_sweep_lookback_shows_swept_when_price_takes_it():
    rows = OLD + [(122, 104, 112), (106, 98)]
    cs = series(TF.H1, rows)
    assert DEFAULT_SWEEP.lookback == 60 and DEFAULT_SWEEP.pool_lookback == 200
    assert [s for s in detect_sweeps(cs, TF.H1, ATR, end(cs, TF.H1), include_inactive=True) if s["level"] == 120] == []   # sweeps unchanged
    got = pools_at(rows, level=120)
    assert [(p["status"], p["sweep_id"], p["swept_ts"], p["liquidity"]) for p in got] == [("SWEPT", None, cs[-2].ts, "external")]
    assert got[0]["counts"] is False and got[0]["creates_trade"] is False
    assert pools_at(rows + [(104, 95)] * 12, level=120) == []                         # like a young one: gone when the H1 sweep window (12) ends
    assert pools_at(OLD + [(122, 104, 121.5), (123, 118, 122)], level=120) == []      # accepted beyond: broken, dropped (rule unchanged)


def test_a_young_pool_still_needs_the_displayed_sweep_to_show_swept():
    rows = BASE + [(120, 108), (108, 96), (104, 95), (103, 95), (105, 97), (122, 104, 112), (106, 98)]
    assert pools_at(rows, level=120) == []                                            # no active sweep id passed: unchanged


FIRST = BASE + [(130, 112), (110, 96), (104, 95), (103, 95)]
LATER = [(108, 96), (104, 95), (103, 95), (105, 97)]


@pytest.mark.parametrize("second,want", [(130.4, 2), (131.2, 2), (131.5, 2), (128.8, 2)])
def test_equal_highs_within_the_tolerance_are_one_pool_even_beyond_the_sweep_floor(second, want):
    got = pools_at(FIRST + [(second, 108)] + LATER)                                    # tol 0.15 x ATR = 1.5, floor 1.0
    assert [(p["level"], p["touches"], p["status"]) for p in got] == [(max(130, second), want, "RESTING")]


def test_highs_further_apart_than_the_tolerance_are_not_joined_and_nor_is_a_level_taken_in_between():
    assert [(p["level"], p["touches"]) for p in pools_at(FIRST + [(131.6, 108)] + LATER)] == [(131.6, 1)]      # the first was taken
    between = FIRST + [(145, 112), (110, 96), (104, 95), (103, 95), (130.5, 108)] + LATER                      # price went far above in between
    assert [(p["level"], p["touches"]) for p in pools_at(between)] == [(130.5, 1), (145, 1)]


def test_a_poke_that_is_not_yet_a_swing_still_takes_the_pool():
    assert pools_at(FIRST + [(131.2, 108, 110)], level=130) == [] and pools_at(FIRST + [(131.2, 108, 110)], level=131.2) == []


# ---- BOS vs CHoCH --------------------------------------------------------------------------------------------------------------
TURN = SWING_HIGH + [(113, 101, 111), (114, 108, 112), (115, 109, 113), (116, 110, 114), (112, 100, 104), (113, 106, 110), (114, 107, 111),
                     (115, 108, 112), (110, 97, 98), (105, 95, 100), (106, 99, 103), (107, 100, 104), (108, 101, 105), (104, 90, 91)]


@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_with_trend_breaks_are_bos_and_the_first_counter_trend_break_is_choch(tf):
    cs = series(tf, TURN)
    got = sorted(I.detect_bos(cs, tf, ATR, end(cs, tf)), key=lambda r: r["break_ts"])
    assert [(r["kind"], r["direction"], r["level"]) for r in got] == [("bos", "bullish", 110), ("choch", "bearish", 100), ("bos", "bearish", 95)]
    assert all(r["counts"] is False and r["creates_trade"] is False for r in got)


def test_the_label_uses_breaks_older_than_the_listed_window(monkeypatch):
    cs = series(TF.H1, TURN)
    monkeypatch.setattr(I, "LOOKBACK_BARS", len(cs) - 10)                             # hides the first (bullish) break
    got = sorted(I.detect_bos(cs, TF.H1, ATR, end(cs, TF.H1)), key=lambda r: r["break_ts"])
    assert [r["kind"] for r in got] == ["choch", "bos"]


# ---- engine: surfaced, and no effect on signals -------------------------------------------------------------------------------
def run_engine():
    h1 = h1_series(BULL_AFTER)
    eng = SE.StrategyEngine(P)
    eng.run_all({TF.H1: h1}, price=h1[-1].c, now=now_after(h1))
    return eng


def test_engine_exposes_them_and_signals_do_not_depend_on_them(monkeypatch):
    on = run_engine()
    assert {"fvgs", "bos", "liquidity_pools"} <= set(SignalSnapshot.model_fields)
    assert on.bos and all(x["tf"] == "H1" for x in on.bos + on.fvgs)
    monkeypatch.setattr(SE, "scan_ict", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("off")))
    off = run_engine()
    assert off.fvgs == [] and off.bos == []
    for name in ("level_signals", "live_signals", "channel_signals", "sweep_signals", "sweeps", "pools", "channels"):
        assert getattr(on, name) == getattr(off, name), name
