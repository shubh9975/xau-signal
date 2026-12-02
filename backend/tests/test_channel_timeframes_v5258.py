"""v5.25.8: channels on M5 / M15 / M30 / H1 / H4 / D1 / W1 (never M1), each from its own bars and ATR; rules unchanged; SHADOW only.

The series is test_channels' H1 shape laid out on the bar grid of each timeframe (same bar-index geometry, so the same channel).
"""
from __future__ import annotations

import pytest

from app.engine.channels import CHANNEL_TFS, DEFAULT_CH, scan_channels
from app.engine.entities import Candle, TF
from app.engine.level_signals import gate_for_ingest
from app.engine.paper_tracker import PaperTracker
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.strategy_engine import StrategyEngine
from app.engine.structure import atr_series, read_structure, reference_atr
from app.engine.zones import zone_pivots, zone_swing_k

from tests.test_channels import BREAK, BULL_AFTER, CONF_X, H, PIN, T0, TP_ZONE, U, h1_series

ALL = [TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1]
FAST = (TF.M5, TF.M15)                     # channel TFs that are also confirmation TFs


def series(tf: TF, after=BULL_AFTER) -> list[Candle]:
    return [Candle(T0 + ((c.ts - T0) // H) * tf.seconds, c.o, c.h, c.l, c.c) for c in h1_series(after)]


def pin(tf: TF, confirm: TF = TF.M5) -> Candle:
    """The confirming candle: on M5 / M15 channels it sits on channel bar 70, on slower ones halfway through it."""
    x = 70.0 if tf in FAST else CONF_X
    u = U(x)
    o, h, l, c = PIN
    return Candle(int(T0 + x * tf.seconds), u + o, u + h, u + l, u + c)


def structure(tf: TF, cs: list[Candle]) -> dict:
    atrs = atr_series(cs, P.atr_period)
    st = read_structure(cs, P, atrs)
    return {tf: (cs, atrs, zone_pivots(cs, atrs, tf, P, st.pivots), reference_atr(atrs), zone_swing_k(tf, P))}


def run(tf: TF, after=BULL_AFTER, confirm: bool = True):
    cs = series(tf, after)
    if not confirm:
        return scan_channels(structure(tf, cs), {}, 2.0, [TP_ZONE], cs[-1].ts + tf.seconds + 5, P, None)
    now = live_now(tf, cs)                              # a live pass: just after the confirm closed (48 h signal window)
    closed = [c for c in cs if c.ts + tf.seconds <= now]
    return scan_channels(structure(tf, closed), {TF.M5: [pin(tf)], TF.M15: []}, 2.0, [TP_ZONE], now, P, None)


def live_now(tf: TF, cs: list[Candle]) -> int:
    """Fast TFs: after the whole series (all within 48 h). Slow ones (a series bar is hours..weeks): right after the M5 confirm."""
    return cs[-1].ts + tf.seconds + 5 if tf.seconds <= TF.H4.seconds else pin(tf).ts + TF.M5.seconds + 5


def test_channel_timeframes_are_m5_to_w1_without_m1():
    assert list(CHANNEL_TFS) == ALL and TF.M1 not in CHANNEL_TFS


def test_rules_are_the_same_on_every_timeframe():
    assert (DEFAULT_CH.min_touches, DEFAULT_CH.parallel_tol, DEFAULT_CH.min_width_atr, DEFAULT_CH.min_width_usd,
            DEFAULT_CH.expiry_bars, DEFAULT_CH.lookback_bars) == (3, 0.15, 1.5, 20.0, 12, 150)
    assert P.clean_close_buffer_usd == 0.5 and P.zone_touch_pad_atr == 0.15


@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_breakout_pullback_is_a_shadow_signal_on_every_timeframe(tf):
    chans, sigs = run(tf)
    assert [(c["tf"], c["status"]) for c in chans] == [(tf.value, "PULLBACK_ENTRY")]
    assert chans[0]["breakout"]["ts"] == T0 + BREAK * tf.seconds and chans[0]["breakout"]["close_ts"] == T0 + (BREAK + 1) * tf.seconds
    assert len(chans[0]["upper"]["touches"]) >= 3 and len(chans[0]["lower"]["touches"]) >= 3
    assert len(sigs) == 1
    s = sigs[0]
    assert (s["trigger_type"], s["counts"], s["shadow_only"], s["class"]) == ("channel_breakout", False, True, "extra")
    assert s["channel"]["tf"] == s["zone_tf"] == tf.value and s["tf"] == "M5"
    pt = PaperTracker(max_trades_per_day=1)
    pt.ingest(gate_for_ingest(sigs, s["close_ts"] + 5))
    t = next(iter(pt.trades.values()))
    assert (t.book, t.zone_tf) == ("shadow", tf.value)


@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_expiry_is_12_bars_of_the_channel_timeframe(tf):
    chans, sigs = run(tf, BULL_AFTER[:-1] + [(BREAK + 14, U(BREAK + 14) + 15)], confirm=False)
    assert chans[0]["status"] == "EXPIRED" and sigs == [] and chans[0]["expiry_bars"] == 12


@pytest.mark.parametrize("tf", ALL, ids=lambda t: t.value)
def test_engine_detects_the_channel_from_that_timeframes_own_bars(tf):
    cs = series(tf)
    by_tf = {tf: cs}
    if tf is TF.M5:
        by_tf[tf] = [pin(tf) if c.ts == pin(tf).ts else c for c in cs]
    else:
        m5 = pin(tf)
        quiet = [Candle(m5.ts - 300 * k, U(CONF_X) + 4.0, U(CONF_X) + 4.6, U(CONF_X) + 3.4, U(CONF_X) + 4.2) for k in range(36, 0, -1)]
        by_tf[TF.M5] = quiet + [m5]
    eng = StrategyEngine(P)
    now = live_now(tf, cs)
    by_tf[tf] = [c for c in by_tf[tf] if c.ts + tf.seconds <= now]
    eng.run_all(by_tf, price=by_tf[tf][-1].c, now=now)
    assert tf.value in [c["tf"] for c in eng.channels]
    assert tf.value in [s["channel"]["tf"] for s in eng.channel_signals]
    assert all(s["counts"] is False and s["shadow_only"] for s in eng.channel_signals)
    assert all(s.get("trigger_type") != "channel_breakout" for s in eng.level_signals)


def test_one_confirm_candle_on_two_channel_timeframes_gives_two_distinct_ids():
    ids = {tf: run(tf)[1][0] for tf in ALL}
    for tf, s in ids.items():
        base = f"CH-BUY-M5-{s['ts']}"
        assert s["id"] == f"{base}-{tf.value}"          # every channel timeframe is part of the id (audit fix: no collisions)
    same_candle = [s["id"].replace(str(s["ts"]), "T") for s in ids.values()]
    assert len(set(same_candle)) == len(ALL)


def test_m1_bars_never_produce_a_channel():
    eng = StrategyEngine(P)
    m1 = series(TF.M1)
    eng.run_all({TF.M1: m1}, price=m1[-1].c, now=m1[-1].ts + 65)
    assert eng.channels == [] and eng.channel_signals == []
