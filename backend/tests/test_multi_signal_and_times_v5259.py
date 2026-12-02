"""v5.25.9 (approved by the user): the 1 trade/day cap is gone by default (every setup that passes the quality gates counts, a per-level / candle
cooldown still stops duplicates) and pattern rows carry the bar times the UI turns into "Confirmed 08:00 IST (18m ago)"."""
from dataclasses import replace

from app.config import Settings
from app.engine.entities import Candle, Pattern, Side, TF
from app.engine.level_signals import scan_level_signals
from app.engine.params import DEFAULT_PARAMS
from app.engine.paper_tracker import PaperTracker
from app.engine.pattern_view import build_patterns_by_tf, build_potential_rows
from app.engine.radar_patterns import _row
from tests.test_pin_paper_v524 import H, T0, hbars, sig

NO_CAP = replace(DEFAULT_PARAMS, max_trades_per_day=0)
TWO = [(3538.0, 3540.0, 3530.0, 3539.0), (3558.0, 3560.0, 3550.0, 3559.0)]          # two pins, two different marked levels, same UTC day
LEVELS = [{"tf": "H1", "price": 3532.107}, {"tf": "H1", "price": 3552.0}]


def scan(p, levels=LEVELS, spec=TWO):
    cs = hbars(spec)
    return scan_level_signals({TF.H1: cs}, {TF.H1: 25.0}, [], levels, cs[-1].ts + 2 * H, p)


def test_settings_default_is_no_cap(monkeypatch):
    for k in ("MAX_TRADES_PER_DAY", "DAILY_CAP_MODE"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.max_trades_per_day == 0 and s.daily_cap_mode == "override"
    effective = s.max_trades_per_day if s.daily_cap_mode == "override" else 1               # the engine_runner expression
    assert effective == 0


def test_two_qualifying_signals_on_one_day_both_count_without_a_cap():
    sigs = scan(NO_CAP)
    assert len(sigs) == 2 and len({s["close_ts"] // 86400 for s in sigs}) == 1
    assert all(s["tradeable"] and s["counts"] and s["daily_cap"] == 0 for s in sigs)


def test_the_cap_can_still_be_restored_by_configuration():
    sigs = scan(replace(DEFAULT_PARAMS, max_trades_per_day=1))
    assert sorted(s["counts"] for s in sigs) == [False, True]                                # explicit cap 1: unchanged behaviour


def test_cooldown_same_level_same_hour_is_one_signal_even_without_a_cap():
    # two timeframes' worth of candles at the same level in the same hour must not become two alerts: one per level + side + UTC hour
    sigs = scan(NO_CAP, levels=[{"tf": "H1", "price": 3532.107}, {"tf": "H1", "price": 3532.2}], spec=TWO[:1])
    assert len([s for s in sigs if s["side"] == "BUY"]) <= 2
    assert len({(s["zone_id"], s["side"], s["ts"] // 3600) for s in sigs}) == len(sigs)


def test_paper_tracker_counts_every_signal_with_cap_zero_and_ignores_a_repeat_id():
    t = PaperTracker("", "", max_trades_per_day=0)
    ts = 1_800_000_000 // 300 * 300
    assert t.ingest([sig("a", ts), sig("b", ts + 600), sig("c", ts + 1200)]) == 3
    assert sorted(v["id"] for v in t.views("counts")) == ["a", "b", "c"] and t.views("shadow") == []
    assert t.ingest([sig("a", ts), sig("b", ts + 600)]) == 0                                  # same candle / id: never fires twice


def test_pattern_rows_carry_bar_times():
    pt = Pattern("DOUBLE_TOP", TF.M15, Side.SELL, "CONFIRMED", {"top1": 3620.0, "top2": 3621.0}, [1000, 2800], 3600.0)
    pt.break_ts = 4600
    row = build_patterns_by_tf([pt], 3590.0, [], [], [], 5000.0)["M15"][0]
    assert row["swing_ts"] == [1000, 2800] and row["break_ts"] == 4600
    pp = Pattern("DOUBLE_TOP", TF.M15, Side.SELL, "POTENTIAL", {"top1": 3620.0, "top2": 3619.0}, [1000, 4000], 3600.0)
    assert build_potential_rows([pp])["M15"][0]["swing_ts"] == [1000, 4000]
    r = _row(pt, "CONFIRMED", 4.0)
    assert r["swing_ts"] == [1000, 2800] and r["break_ts"] == 4600
