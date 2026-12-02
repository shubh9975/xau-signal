"""Features adopted from the Muse AI apps: sizing, spread guard, daily loss guard, low-liquidity penalty,
higher-TF pin agreement, MAE. Your stated rules (stop $10 floor / $15 warning / $17 cap, early exit off) must hold."""
from dataclasses import replace

from app.engine import confluence
from app.engine.entities import Candle, SetupState, Side, TF, Trend
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.risk import build_plan, position_size_oz
from app.engine.strategy_engine import OpenTrade, StrategyEngine, _htf_pin, _low_liquidity, trade_r

from tests.test_review_fixes import T0, ZONE, _cand, bars


def test_locked_rules_unchanged():
    assert (P.sl_min_usd, P.sl_warn_usd, P.sl_max_usd) == (10.0, 15.0, 17.0)
    assert P.invalidate_on_close_inside is False


def test_position_size():
    assert position_size_oz(10_000, 1.0, 12.0) == 8.33
    assert position_size_oz(0, 1.0, 12.0) is None            # off by default
    c = _cand()
    plan, _ = build_plan(Side.BUY, c.trigger, ZONE, [], 1.0, p=replace(P, account_equity_usd=10_000))
    assert plan is not None and plan.size_oz == round(100 / (plan.entry - plan.sl), 2)
    assert abs(plan.entry - plan.sl) >= P.sl_min_usd            # $10 floor still applied


def test_low_liquidity_window_wraps_midnight():
    day = (T0 // 86400) * 86400
    assert _low_liquidity(day + 23 * 3600, P) and _low_liquidity(day + 1 * 3600, P)
    assert not _low_liquidity(day + 2 * 3600, P) and not _low_liquidity(day + 12 * 3600, P)
    assert not _low_liquidity(day, replace(P, low_liq_start_utc=0, low_liq_end_utc=0))


def test_new_components_move_score():
    base = confluence.components(Trend.UP, Side.BUY, ZONE, None, None, None, P)
    pin = confluence.components(Trend.UP, Side.BUY, ZONE, None, None, None, P, htf_pin=True)
    liq = confluence.components(Trend.UP, Side.BUY, ZONE, None, None, None, P, low_liq=True)
    r = confluence.raw_score(base, None, P)
    assert confluence.raw_score(pin, None, P) == r + P.w_htf_pin
    assert confluence.raw_score(liq, None, P) == max(0.0, r - P.w_low_liq_penalty)


def test_htf_pin_detects_same_rejection_on_cross_tf():
    # M30 bar with a long lower wick into the 4000–4005 support, green body closing above it
    pin = Candle(T0, 4007.0, 4009.0, 4000.5, 4008.5)          # 76% lower wick
    assert _htf_pin([pin], TF.M30, ZONE, Side.BUY, T0 + 1800, 5.0, P)
    assert not _htf_pin([pin], TF.M30, ZONE, Side.BUY, T0 + 1799, 5.0, P)    # still forming
    assert not _htf_pin([pin], TF.M30, ZONE, Side.SELL, T0 + 1800, 5.0, P)


def _closed(eng, status, at, i):
    ot = OpenTrade(f"intraday:{i}", "intraday", _cand(), at - 600, at - 600, status=status, closed_at=at)
    eng.closed_trades.append(ot)


def test_daily_loss_guard():
    eng = StrategyEngine()
    day = (T0 // 86400) * 86400 + 10 * 3600
    _closed(eng, SetupState.STOPPED, day, 1)
    assert eng._day_guard("intraday", day + 60) is None
    _closed(eng, SetupState.STOPPED, day + 120, 2)
    assert eng._day_guard("intraday", day + 180) is None              # −2R: still trading (limit is −3R)
    _closed(eng, SetupState.TP1_HIT, day + 150, 9)                     # a win in between: no 3-loss streak
    _closed(eng, SetupState.STOPPED, day + 160, 3)
    _closed(eng, SetupState.STOPPED, day + 170, 4)
    msg = eng._day_guard("intraday", day + 180)
    assert msg is None or "−3R" in msg
    eng2 = StrategyEngine(replace(P, max_consec_losses=0))
    for k in range(3):
        _closed(eng2, SetupState.STOPPED, day + 10 * k, 20 + k)
    assert "−3R" in eng2._day_guard("intraday", day + 180)             # −3R → paused
    assert eng._day_guard("swing", day + 180) is None                 # per mode
    assert eng._day_guard("intraday", day + 86400) is None            # resets next UTC day
    off = StrategyEngine(replace(P, daily_loss_pause_r=0, max_consec_losses=0))
    off.closed_trades.extend(eng.closed_trades)
    assert off._day_guard("intraday", day + 180) is None


def test_consecutive_loss_guard_and_trade_r():
    eng = StrategyEngine(replace(P, daily_loss_pause_r=0))
    day = (T0 // 86400) * 86400 + 10 * 3600
    _closed(eng, SetupState.TP1_HIT, day, 0)
    for i in range(1, 4):
        _closed(eng, SetupState.STOPPED, day + i * 60, i)
    assert "3 losses in a row" in eng._day_guard("intraday", day + 600)
    assert trade_r(eng.closed_trades[0]) == _cand().plan.rr_tp1


def test_mae_tracked_and_capped():
    eng = StrategyEngine()
    c = _cand()                                  # BUY 4011, SL 3999
    ot = OpenTrade("intraday:x", "intraday", c, T0, T0)
    eng._advance(ot, bars([4008, 4012], wiggle=1.0), T0 + 3600)
    assert ot.mae_usd == 4.0                     # low 4007 → $4 against
    eng._advance(ot, bars([3990], start=T0 + 3 * 900), T0 + 7200)
    assert ot.status is SetupState.STOPPED and ot.mae_usd == 12.0   # capped at the stop distance


def test_rule_chips_and_live_wiring():
    from app.config import Settings
    from app.core.cache import Store
    from app.engine.strategy_engine import _rules_for
    from app.workers.engine_runner import EngineRunner
    c = _cand()
    c.comps = {"htf_pin": 1.0, "low_liq": 1.0}
    r = _rules_for(c)
    assert "E12" in r and "G1" in r
    run = EngineRunner(Settings(feeds=["mock"], account_equity_usd=5000, risk_pct=0.5, max_spread_usd=0.4), Store(""))
    p = run.engine.p
    assert (p.account_equity_usd, p.risk_pct, p.max_spread_usd) == (5000, 0.5, 0.4)
    assert p.invalidate_on_close_inside is False and p.sl_max_usd == 17.0


def test_paper_journal_logs_resolved_trades_once(tmp_path):
    import csv
    from app.engine.journal import Journal
    path = tmp_path / "j" / "paper.csv"
    j = Journal(str(path))
    done = OpenTrade("intraday:1", "intraday", _cand(), T0, T0, status=SetupState.STOPPED,
                     closed_at=T0 + 900, exit_price=3999.0, mae_usd=12.0)
    live = OpenTrade("intraday:2", "intraday", _cand(), T0, T0)
    assert j.record([done, live]) == 1 and j.record([done]) == 0
    assert Journal(str(path)).record([done]) == 0                 # dedup survives restart
    rows = list(csv.DictReader(open(path)))
    assert len(rows) == 1 and rows[0]["outcome"] == "SL" and float(rows[0]["r"]) == -1.0
    assert Journal("").record([done]) == 0                        # "" = off


def test_single_candle_rejection_option_and_refine_anchor_default():
    from app.engine.confirmation import find_confirmations
    from tests.test_confirmation import ATR, SUP, _buy_sequence
    cs = _buy_sequence()[:-1]                     # 70/30 rejection candle that itself closes cleanly above the zone
    t = find_confirmations(cs, TF.M15, SUP, Side.BUY, ATR)
    assert len(t) == 1 and t[0].rejection_idx == t[0].idx and t[0].kind == "REJECTION_CLOSE"
    assert P.anchor_refine_zones is True


def test_stop_above_17_is_rejected_and_15_to_17_warns():
    from app.engine.entities import Trigger
    from app.engine.candle_score import score
    c = _cand()
    # BUY whose rejection wick needs an $18 stop: 4012.5 − (3995.3 − 0.8) = $18.00 → above the $17 cap → skipped
    deep = Candle(T0, 4012.0, 4013.0, 3995.3, 4012.5)
    t18 = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, deep, 0, score(deep), 0.9, rejection=deep, rejection_idx=0)
    plan, reason = build_plan(Side.BUY, t18, ZONE, [], 1.0, p=P)
    assert plan is None and "$18.00" in reason and "$17" in reason
    # same trade with a $16 stop: allowed, flagged as a wide stop
    mid = Candle(T0, 4012.0, 4013.0, 3997.0, 4012.5)          # 15.5 + 0.8 buffer = $16.30
    t16 = Trigger("REJECTION_CLOSE", TF.M15, Side.BUY, mid, 0, score(mid), 0.9, rejection=mid, rejection_idx=0)
    plan, _ = build_plan(Side.BUY, t16, ZONE, [], 1.0, p=P)
    assert plan is not None and 15 < plan.entry - plan.sl <= 17 and "wide stop" in plan.sl_note
