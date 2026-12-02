"""M5-only channel fallback (approved): 2 touches per line + 16 % drift, last 36 bars, overlap >= 10 bars. Fixture = the shape the user draws:
a rising 5m channel with 2 touches per line, 6..16 bars apart, width drift 15.05 %. Other timeframes keep the strict rules."""
from __future__ import annotations

from dataclasses import replace

import pytest

from app.engine.channels import CHANNEL_TFS, DEFAULT_CH, detect_channel, resolve, scan_channels
from app.engine.entities import Candle, Pivot, TF
from app.engine.params import DEFAULT_PARAMS as P
from tests.test_channels import TP_ZONE

T0 = 1_795_000_000 // 300 * 300
ATR = 7.76
N = 60
# the traced leg as bar offsets from its first low: lows at 0 and 16, highs at 3 and 13 (15:20 / 15:35 / 16:25 / 16:40)
X0 = 40
LOW0, LOW1, HIGH0, HIGH1 = (0, 3428.78), (16, 3446.62), (3, 3456.83), (13, 3465.767)
OTHERS = [t for t in CHANNEL_TFS if t is not TF.M5]


def lower(x: float) -> float:
    return LOW0[1] + (LOW1[1] - LOW0[1]) / LOW1[0] * (x - X0)


def upper(x: float) -> float:
    return HIGH0[1] + (HIGH1[1] - HIGH0[1]) / (HIGH1[0] - HIGH0[0]) * (x - X0 - HIGH0[0])


def make(tf: TF = TF.M5, after: tuple[float, ...] = (), n_extra: int = 3, low1: float = LOW1[1], touches=(0, 16, 3, 13)):
    """Candles riding the middle of the channel; `after` = closes appended after the channel, relative to the upper line."""
    n = X0 + LOW1[0] + 1 + n_extra
    cs = []
    for i in range(n):
        mid = (upper(i) + lower(i)) / 2
        cs.append(Candle(T0 + i * tf.seconds, mid, mid + 1, mid - 1, mid))
    for j, off in enumerate(after):
        i = n + j
        c = upper(i) + off
        cs.append(Candle(T0 + i * tf.seconds, c - 1, c + 1, c - 2, c))
    a, b, c_, d = touches
    pv = [Pivot(X0 + a, 0, "L", LOW0[1], 0), Pivot(X0 + c_, 0, "H", HIGH0[1], 0), Pivot(X0 + d, 0, "H", HIGH1[1], 0), Pivot(X0 + b, 0, "L", low1, 0)]
    for x in pv:
        x.ts = cs[x.idx].ts
    return cs, sorted(pv, key=lambda x: x.idx), [ATR] * len(cs)


def detect(tf: TF = TF.M5, cp=DEFAULT_CH, **kw):
    cs, pv, atrs = make(tf, **kw)
    return cs, detect_channel(cs, tf, atrs, pv, ATR, 1.0, P, cp)


def test_the_fixture_is_the_users_shape():
    s, e = X0, X0 + 16
    ws, we = upper(s) - lower(s), upper(e) - lower(e)
    assert abs(we - ws) / ((ws + we) / 2) == pytest.approx(0.1505, abs=0.001) and upper(e) > upper(s) and lower(e) > lower(s)


def test_m5_finds_the_rising_two_touch_channel_and_marks_it():
    cs, ch = detect()
    assert ch is not None and ch.extra == {"relaxed": True}
    assert [len(ch.upper.touches), len(ch.lower.touches)] == [2, 2] and ch.upper.m > 0 and ch.lower.m > 0
    assert (ch.start, ch.end) == (X0, X0 + 16)


@pytest.mark.parametrize("tf", OTHERS, ids=lambda t: t.value)
def test_no_other_timeframe_gets_the_relaxed_rules(tf):
    assert detect(tf)[1] is None


def test_without_the_m5_fallback_the_shape_is_not_found():
    assert detect(cp=replace(DEFAULT_CH, m5_min_touches=0))[1] is None            # the pre-change detector
    assert detect(cp=replace(DEFAULT_CH, m5_parallel_tol=0.15))[1] is None        # 2 touches alone is not enough (drift 15.05 %)


def test_the_tightening_limits_hold():
    assert detect(low1=LOW1[1] + 1.0)[1] is None                                  # drift far above 16 %
    assert detect(touches=(0, 16, 4, 13))[1] is None                              # lines overlap 9 bars: below 10
    assert detect(n_extra=40)[1] is None                                          # swings older than 36 bars
    assert detect(cp=replace(DEFAULT_CH, m5_lookback_bars=150), n_extra=40)[1] is not None
    assert (DEFAULT_CH.min_touches, DEFAULT_CH.parallel_tol, DEFAULT_CH.lookback_bars, DEFAULT_CH.min_overlap_bars, DEFAULT_CH.min_touch_gap) == (3, 0.15, 150, 3, 3)


def test_a_strict_channel_still_wins_on_m5():
    from tests.test_channel_timeframes_v5258 import series, structure
    cs = series(TF.M5)
    c, atrs, pv, atr, k = structure(TF.M5, cs)[TF.M5]
    got, strict = detect_channel(c, TF.M5, atrs, pv, atr, k), detect_channel(c, TF.M5, atrs, pv, atr, k, P, replace(DEFAULT_CH, m5_min_touches=0))
    assert strict is not None and "relaxed" not in got.extra
    assert (got.start, got.end, got.width, got.touches) == (strict.start, strict.end, strict.width, strict.touches)


def test_breakout_resolves_and_the_pullback_signal_stays_shadow():
    cs, pv, atrs = make(after=(-6.0, 6.0))
    ch = detect_channel(cs[:-2], TF.M5, atrs[:-2], pv, ATR, 1.0)
    resolve(ch, cs, P)
    j = ch.breakout_idx
    assert ch.status == "BREAKOUT" and ch.side.value == "BUY" and j == len(cs) - 1
    line = upper(len(cs))
    cs.append(Candle(T0 + len(cs) * 300, line + 4.0, line + 4.4, line - 0.2, line + 4.2))        # pin back to the broken line
    channels, sigs = scan_channels({TF.M5: (cs, [ATR] * len(cs), pv, ATR, 1.0)}, {TF.M5: cs}, 2.0, [TP_ZONE], cs[-1].ts + 305, P, None)
    assert channels[0]["relaxed"] is True and channels[0]["status"] == "PULLBACK_ENTRY" and channels[0]["tf"] == "M5"
    s = sigs[0]
    assert (s["trigger_type"], s["counts"], s["shadow_only"], s["class"]) == ("channel_breakout", False, True, "extra")
    assert s["channel"]["relaxed"] is True and s["note"].startswith("2-touch 5m channel: ") and s["zone_tf"] == "M5"


# ---- fallback also runs when the only normal M5 channel is EXPIRED / INVALIDATED ------------------------------------------------
from app.engine import channels as C                                                   # noqa: E402


def stub(status: str, relaxed: bool = False) -> C.Channel:
    """A channel whose resolved status is `status` (its lines are irrelevant here)."""
    ln = C.Line("H", 0.0, 0, 1.0, [Pivot(0, 0, "H", 1.0, 0)])
    ch = C.Channel(TF.M5, ln, ln, 0, 1, 25.0, 0.0, 0)
    ch.extra["want"] = status
    return ch


def pick(monkeypatch, strict: str | None, loose: str | None, tf: TF = TF.M5):
    made = {"strict": stub(strict) if strict else None, "loose": stub(loose) if loose else None}
    monkeypatch.setattr(C, "_best_channel", lambda c, t, a, pv, atr, k, p, cp: made["loose" if cp.min_touches == 2 else "strict"])
    monkeypatch.setattr(C, "resolve", lambda ch, *a, **k: setattr(ch, "status", ch.extra["want"]))
    return made, C.detect_channel([], tf, [], [], ATR, 1.0)


@pytest.mark.parametrize("dead", ["EXPIRED", "INVALIDATED"])
@pytest.mark.parametrize("live", ["INSIDE", "BREAKOUT"])
def test_a_dead_normal_channel_gives_way_to_a_live_fallback(monkeypatch, dead, live):
    made, got = pick(monkeypatch, dead, live)
    assert got is made["loose"] and got.extra["relaxed"] is True and got.superseded is made["strict"]


@pytest.mark.parametrize("alive", ["INSIDE", "BREAKOUT", "UNCONFIRMED"])
def test_a_live_or_unconfirmed_normal_channel_still_blocks_the_fallback(monkeypatch, alive):
    made, got = pick(monkeypatch, alive, "INSIDE")
    assert got is made["strict"] and "relaxed" not in got.extra and got.superseded is None


@pytest.mark.parametrize("loose", [None, "EXPIRED", "INVALIDATED", "UNCONFIRMED"])
def test_a_dead_normal_channel_stays_when_the_fallback_has_nothing_live(monkeypatch, loose):
    made, got = pick(monkeypatch, "EXPIRED", loose)
    assert got is made["strict"] and got.superseded is None


def test_other_timeframes_never_try_the_fallback_for_a_dead_channel(monkeypatch):
    for tf in OTHERS:
        made, got = pick(monkeypatch, "EXPIRED", "INSIDE", tf)
        assert got is made["strict"] and "relaxed" not in got.extra


def expired_series():
    """A real strict channel that broke out, got its pullback confirm and expired."""
    from tests.test_channel_timeframes_v5258 import series, structure
    cs = series(TF.M5)
    last = cs[-1]
    cs += [Candle(last.ts + 300 * i, last.c, last.c + 0.5, last.c - 0.5, last.c) for i in range(1, 16)]      # run out the 12 bars
    return cs, structure(TF.M5, cs)


def test_end_to_end_the_replaced_channel_keeps_its_backfilled_shadow_row(monkeypatch):
    from tests.test_channel_timeframes_v5258 import pin
    cs, st = expired_series()
    now = cs[-1].ts + 305
    confirm = {TF.M5: [pin(TF.M5)], TF.M15: []}
    off = replace(DEFAULT_CH, m5_min_touches=0)
    before_ch, before_sigs = scan_channels(st, confirm, 2.0, [TP_ZONE], now, P, None, off)
    assert before_ch[0]["status"] == "EXPIRED" and [s["backfill"] for s in before_sigs] == ["pre_expiry"]
    live_cs, live_pv, live_atrs = make()
    alt = C._best_channel(live_cs, TF.M5, live_atrs, live_pv, ATR, 1.0, P, DEFAULT_CH.m5_fallback())
    shift = len(cs) - len(live_cs)                                             # lay the live fallback shape on this series
    for ln in (alt.upper, alt.lower):
        ln.x0 += shift
        ln.y0 += cs[-1].c - (upper(len(live_cs) - 1) + lower(len(live_cs) - 1)) / 2
        ln.touches = [Pivot(t.idx + shift, cs[t.idx + shift].ts, t.kind, t.price, 0) for t in ln.touches]
    alt.start, alt.end, alt.known = alt.start + shift, alt.end + shift, alt.known + shift
    real = C._best_channel
    monkeypatch.setattr(C, "_best_channel", lambda *a: alt if a[7].min_touches == 2 else real(*a))
    after_ch, after_sigs = scan_channels(st, confirm, 2.0, [TP_ZONE], now, P, None)
    assert [(c["tf"], c.get("relaxed")) for c in after_ch] == [("M5", True)] and after_ch[0]["status"] in ("INSIDE", "BREAKOUT")
    assert after_sigs == before_sigs and all(s["counts"] is False and s["shadow_only"] for s in after_sigs)
