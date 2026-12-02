"""Channel (parallel trendline) breakout-pullback signals: SHADOW ONLY.

(a) bullish breakout + pullback + M5 confirmation -> shadow signal (trigger_type channel_breakout, SL $10-17, channel logged)
(b) bearish mirror
(c) breakout with no pullback -> no signal
(d) a close back inside the channel after the breakout -> invalidated, no signal
(e) a wick beyond the line without a close -> not a breakout
(f) a CONFIRMED opposing pattern near the broken line -> blocked by the unchanged pattern-conflict gate
plus: expiry after 12 channel bars, Option A clamp, the ingest gate + paper tracker file it in SHADOW (never COUNTS), the engine wiring.
"""
from __future__ import annotations

from app.engine.channels import DEFAULT_CH, detect_channel, scan_channels
from app.engine.entities import Candle, Pattern, Side, TF, Zone, ZoneRole, ZoneState
from app.engine.level_signals import gate_for_ingest
from app.engine.paper_tracker import PaperTracker
from app.engine.params import DEFAULT_PARAMS as P
from app.engine.structure import atr_series, reference_atr
from app.engine.zones import zone_pivots, zone_swing_k

H, M5 = 3600, 300
T0 = 1_800_000_000 // 86400 * 86400                 # a UTC day boundary
K = 7400.0                                          # mirror constant for the bearish cases


def L(x: float) -> float:                           # lower (support) trendline: +$1 per H1 bar
    return 3600.0 + 1.0 * x


def U(x: float) -> float:                           # upper (resistance) trendline, $40 above
    return L(x) + 40.0


WICK = 0.3


def h1_series(after: list[tuple[int, float]]) -> list[Candle]:
    """Channel bars 0..55 (lows touch L at 5/25/45, highs touch U at 15/35/55; wicks land exactly on the lines), then the
    waypoints in `after` (bar index, close)."""
    pts = [(0, L(0) + 20)] + [(i, (L(i) + WICK) if (i // 10) % 2 == 0 else (U(i) - WICK)) for i in (5, 15, 25, 35, 45, 55)]
    pts += after
    closes: dict[int, float] = {}
    for (i0, p0), (i1, p1) in zip(pts, pts[1:]):
        for i in range(i0, i1 + 1):
            closes[i] = p0 + (p1 - p0) * (i - i0) / (i1 - i0)
    tops, bots = {15, 35, 55}, {5, 25, 45}
    out, prev = [], closes[0]
    for i in range(max(closes) + 1):
        c = closes[i]
        out.append(Candle(T0 + i * H, prev, max(prev, c) + (WICK if i in tops else 0.1),
                          min(prev, c) - (WICK if i in bots else 0.1), c))
        prev = c
    return out


BREAK = 68
BULL_AFTER = [(62, L(62) + 15), (BREAK, U(BREAK) + 3), (69, U(69) + 1.5), (70, U(70) + 1.0), (71, U(71) + 6), (73, U(73) + 12)]


def m5_at(x: float, o_off: float, h_off: float, l_off: float, c_off: float) -> Candle:
    """An M5 candle opening at channel bar position `x` (fractional H1 index), prices relative to U(x)."""
    u = U(x)
    return Candle(int(T0 + x * H), u + o_off, u + h_off, u + l_off, u + c_off)


PIN = (2.0, 2.2, -0.2, 1.5)                          # buying pin: wick to just below the line, close $1.5 above it
CONF_X = 70.5


def zone(top, bottom, role, tf=TF.H1) -> Zone:
    return Zone(id=f"z-{tf.value}-{bottom}", tf=tf, top=top, bottom=bottom, state=ZoneState.VALID, touches=[1, 2, 3], pokes=0,
                breaks=0, first_touch_ts=0, last_touch_idx=0, role=role)


TP_ZONE = zone(3780.0, 3770.0, ZoneRole.RESISTANCE)


def now_after(h1: list[Candle]) -> int:
    return h1[-1].ts + H + 5


def structure(h1: list[Candle]) -> dict:
    atrs = atr_series(h1, P.atr_period)
    from app.engine.structure import read_structure
    st = read_structure(h1, P, atrs)
    return {TF.H1: (h1, atrs, zone_pivots(h1, atrs, TF.H1, P, st.pivots), reference_atr(atrs), zone_swing_k(TF.H1, P))}


def run(h1, m5, zones=(TP_ZONE,), patterns=None, atr_m5=2.0):
    return scan_channels(structure(h1), {TF.M5: m5, TF.M15: []}, atr_m5, list(zones), now_after(h1), P, patterns)


def mirror_c(c: Candle) -> Candle:
    return Candle(c.ts, K - c.o, K - c.l, K - c.h, K - c.c)


def mirror_z(z: Zone) -> Zone:
    return zone(K - z.bottom, K - z.top, ZoneRole.SUPPORT, z.tf)


# ---- detection ---------------------------------------------------------------------------------------------------------------------
def test_channel_detected_with_three_touches_each_and_parallel_lines():
    h1 = h1_series(BULL_AFTER)
    s = structure(h1)[TF.H1]
    ch = detect_channel(h1, TF.H1, s[1], s[2], s[3], s[4], P)
    assert ch is not None
    assert len(ch.upper.touches) >= DEFAULT_CH.min_touches and len(ch.lower.touches) >= DEFAULT_CH.min_touches
    assert abs(ch.upper.m - 1.0) < 0.05 and abs(ch.lower.m - 1.0) < 0.05
    assert abs(ch.width - 40.0) < 1.5 and ch.drift <= DEFAULT_CH.parallel_tol * ch.width


# ---- (a) bullish ------------------------------------------------------------------------------------------------------------------
def test_a_bullish_breakout_pullback_m5_confirmation_is_a_shadow_signal():
    h1 = h1_series(BULL_AFTER)
    chans, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    assert len(chans) == 1 and chans[0]["status"] == "PULLBACK_ENTRY"
    b = chans[0]["breakout"]
    assert b["direction"] == "BULLISH" and b["trendline"] == "upper" and b["ts"] == h1[BREAK].ts
    assert b["close"] > b["line_value"] + P.clean_close_buffer_usd
    assert len(sigs) == 1
    s = sigs[0]
    assert s["trigger_type"] == "channel_breakout" and s["side"] == "BUY" and s["tf"] == "M5"
    assert s["counts"] is False and s["shadow_only"] is True and s["class"] == "extra"
    assert P.sl_min_usd <= s["risk_usd"] <= P.sl_max_usd and s["sl"] < s["zone_bottom"] < s["entry"]
    assert s["rr1"] >= 2 and s["tradeable"] is True and s["blocked"] is None
    assert s["tp1"] == round(TP_ZONE.bottom - P.spread_usd, 2)
    ch = s["channel"]
    assert ch["tf"] == "H1" and ch["direction"] == "BULLISH" and ch["trendline"] == "upper"
    assert abs(ch["line_at_entry"] - (U(CONF_X) + 1 / 12)) < 0.05 and abs(ch["measured_move"] - (U(BREAK) + ch["width"])) < 0.05
    # line_at_entry is the line value at the ENTRY CANDLE'S CLOSE (v5.25.7 review MEDIUM-1): the M5 close sits
    # 300 s after the open, and the line rises $1/H1 bar, so it is $1/12 above U(CONF_X), not U(CONF_X) itself.
    assert s["tp2"] >= max(ch["measured_move"], s["tp1"])


def test_a_signal_goes_to_the_shadow_book_never_counts():
    h1 = h1_series(BULL_AFTER)
    _, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    gated = gate_for_ingest(sigs, now_after(h1))
    assert gated[0]["counts"] is False
    pt = PaperTracker(max_trades_per_day=1)
    assert pt.ingest(gated) == 1
    t = next(iter(pt.trades.values()))
    assert t.book == "shadow" and t.trigger_type == "channel_breakout" and t.zone_tf == "H1"


# ---- (b) bearish ------------------------------------------------------------------------------------------------------------------
def test_b_bearish_breakout_pullback_mirror():
    h1 = [mirror_c(c) for c in h1_series(BULL_AFTER)]
    chans, sigs = run(h1, [mirror_c(m5_at(CONF_X, *PIN))], zones=[mirror_z(TP_ZONE)])
    assert chans[0]["breakout"]["direction"] == "BEARISH" and chans[0]["breakout"]["trendline"] == "lower"
    assert len(sigs) == 1
    s = sigs[0]
    assert s["side"] == "SELL" and s["trigger_type"] == "channel_breakout" and s["counts"] is False and s["shadow_only"]
    assert P.sl_min_usd <= s["risk_usd"] <= P.sl_max_usd and s["entry"] < s["zone_top"] < s["sl"]
    assert s["rr1"] >= 2 and s["channel"]["direction"] == "BEARISH"


# ---- (c) no pullback --------------------------------------------------------------------------------------------------------------
def test_c_breakout_without_pullback_no_signal():
    h1 = h1_series(BULL_AFTER)
    far = (8.0, 8.5, 6.0, 8.2)                           # M5 never comes back to the line
    chans, sigs = run(h1, [m5_at(CONF_X, *far), m5_at(71.2, *far)])
    assert sigs == [] and chans[0]["status"] == "BREAKOUT"


def test_c_expired_after_12_channel_bars():
    h1 = h1_series(BULL_AFTER[:-1] + [(BREAK + 14, U(BREAK + 14) + 15)])
    chans, sigs = run(h1, [m5_at(BREAK + 13.5, *PIN)])    # a "pullback" that comes after the 12-bar window
    assert sigs == [] and chans[0]["status"] == "EXPIRED"


# ---- (d) close back inside -------------------------------------------------------------------------------------------------------
def test_d_close_back_inside_invalidates():
    after = [(62, L(62) + 15), (BREAK, U(BREAK) + 3), (69, U(69) - 3), (70, U(70) + 1.0), (73, U(73) + 12)]
    h1 = h1_series(after)
    chans, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    assert sigs == [] and chans[0]["status"] == "INVALIDATED"
    assert chans[0]["breakout"]["invalidated_ts"] == h1[69].ts + H


# ---- (e) wick only ----------------------------------------------------------------------------------------------------------------
def test_e_wick_beyond_line_without_close_is_not_a_breakout():
    after = [(62, L(62) + 15), (BREAK, U(BREAK) - 2), (72, U(72) - 8)]
    h1 = h1_series(after)
    h1[BREAK] = Candle(h1[BREAK].ts, h1[BREAK].o, U(BREAK) + 6.0, h1[BREAK].l, h1[BREAK].c)   # wick $6 above, close $2 below
    chans, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    assert sigs == [] and chans[0]["status"] == "INSIDE" and chans[0]["breakout"] is None


# ---- (f) pattern-conflict gate ----------------------------------------------------------------------------------------------------
def pat(kind, neck, tf=TF.H1, status="CONFIRMED") -> Pattern:
    side = Side.SELL if kind in ("DOUBLE_TOP", "HEAD_SHOULDERS") else Side.BUY
    return Pattern(kind, tf, side, status, {"a": 1.0}, [1, 2], neck)


def test_f_confirmed_opposing_pattern_blocks_the_channel_signal():
    h1 = h1_series(BULL_AFTER)
    _, sigs = run(h1, [m5_at(CONF_X, *PIN)], patterns=[pat("DOUBLE_TOP", U(CONF_X) + 12)])
    s = sigs[0]
    assert s["tradeable"] is False and s["counts"] is False and s["shadow_only"] and s["class"] == "extra"
    assert s["pattern_conflict"].startswith("pattern conflict: Double Top H1 confirmed")
    assert s["blocked"] == s["pattern_conflict"] and s["pattern_conflict"] in s["rr_warning"]
    pt = PaperTracker(max_trades_per_day=1)
    pt.ingest(gate_for_ingest(sigs, now_after(h1)))
    assert next(iter(pt.trades.values())).book == "shadow"


def test_f_gate_ignores_far_forming_or_same_side_patterns():
    h1 = h1_series(BULL_AFTER)
    for pts in ([pat("DOUBLE_TOP", U(CONF_X) + 45)], [pat("DOUBLE_TOP", U(CONF_X), status="FORMING")],
                [pat("DOUBLE_BOTTOM", U(CONF_X))]):
        _, sigs = run(h1, [m5_at(CONF_X, *PIN)], patterns=pts)
        assert sigs[0]["tradeable"] is True and "pattern_conflict" not in sigs[0]


# ---- Option A clamp ---------------------------------------------------------------------------------------------------------------
def test_clamped_stop_is_shadow_with_option_a_note():
    h1 = h1_series(BULL_AFTER)
    deep = m5_at(70.25, 3.0, 3.2, -16.0, -1.0)          # a pullback leg bar $16 under the line (M5: no H1 close inside)
    _, sigs = run(h1, [deep, m5_at(CONF_X - 1 / 12, 0.0, 1.0, -0.5, 0.8), m5_at(CONF_X, *PIN)])
    s = sigs[0]
    assert s["sl_clamped"] and s["sl_structural_usd"] > P.sl_max_usd and s["risk_usd"] == P.sl_max_usd
    assert s["tradeable"] is False and "Stop clamped to $17" in s["rr_warning"]


def test_unclosed_m5_candle_is_never_used():
    h1 = h1_series(BULL_AFTER)
    c = m5_at(CONF_X, *PIN)
    st = structure(h1)
    _, sigs = scan_channels(st, {TF.M5: [c], TF.M15: []}, 2.0, [TP_ZONE], c.ts + M5 - 1, P, None)
    assert sigs == []


# ---- engine wiring ----------------------------------------------------------------------------------------------------------------
def test_engine_exposes_channels_and_shadow_signals_in_snapshot():
    from app.engine.strategy_engine import StrategyEngine
    from app.models.schemas import SignalSnapshot
    h1 = h1_series(BULL_AFTER)
    base = [m5_at(67.5 + k / 12, 4.0, 4.6, 3.4, 4.2) for k in range(36)]        # 36 quiet M5 bars above the line (engine needs 30)
    m5 = sorted(base + [m5_at(CONF_X, *PIN)], key=lambda c: c.ts)
    eng = StrategyEngine(P)
    eng.run_all({TF.H1: h1, TF.M5: m5}, price=m5[-1].c, now=now_after(h1))
    assert [c["tf"] for c in eng.channels] == ["H1"]
    assert [s["trigger_type"] for s in eng.channel_signals] == ["channel_breakout"]
    assert all(s["counts"] is False for s in eng.channel_signals)
    assert all(s["trigger_type"] != "channel_breakout" for s in eng.level_signals)       # zone signals untouched
    assert "channels" in SignalSnapshot.model_fields and "channel_signals" in SignalSnapshot.model_fields


def test_channel_payload_carries_atr_and_expiry_countdown():
    h1 = h1_series(BULL_AFTER)
    chans, _ = run(h1, [m5_at(CONF_X, *PIN)])
    c = chans[0]
    assert c["atr"] > 0 and c["expiry_bars"] == DEFAULT_CH.expiry_bars == 12
    assert c["bars_since_breakout"] == len(h1) - 1 - BREAK and c["expiry_bars_left"] == 12 - c["bars_since_breakout"]
    h1i = h1_series([(62, L(62) + 15), (72, L(72) + 20)])                     # never breaks out
    ci = run(h1i, [])[0][0]
    assert ci["status"] == "INSIDE" and ci["expiry_bars_left"] is None and ci["bars_since_breakout"] is None


def test_channel_payload_has_chart_anchor_points_exact_across_time_gaps():
    h1 = h1_series(BULL_AFTER)
    gap = 3 * H                                                       # a 3-bar hole (weekend-like) after bar 30
    h1 = [Candle(c.ts + (gap if i > 30 else 0), c.o, c.h, c.l, c.c) for i, c in enumerate(h1)]
    chans, _ = run(h1, [])
    c = chans[0]
    assert c["now_ts"] == now_after(h1) and c["last_bar_ts"] == h1[-1].ts
    for key, f in (("upper", U), ("lower", L)):
        pts = c[key]["points"]
        assert pts[0]["ts"] == c[key]["anchor_ts"] and pts[-1]["ts"] == h1[-1].ts
        assert len(pts) == len({p["ts"] for p in pts}) and [p["ts"] for p in pts] == sorted(p["ts"] for p in pts)
        by_ts = {x.ts: i for i, x in enumerate(h1)}
        for p in pts:                                                   # every anchor sits exactly on the line in bar-index space
            assert abs(p["price"] - f(by_ts[p["ts"]])) < 0.06
        assert any(p["ts"] == h1[30].ts for p in pts) and any(p["ts"] == h1[31].ts for p in pts)   # both sides of the gap
        assert len(pts) < 12                                            # compact: not one point per bar


# ---- v5.25.7 review: SL anchor, dead channels, sloping-line close ------------------------------------------------------------
def test_high1_pullback_extreme_more_than_3_bars_before_entry_sets_the_stop():
    # the pullback dips $16 under the line 5 M5 bars before the entry pin: the stop must come from that extreme
    # ($18.80 structural -> clamped $17, shadow-only), not from the last 3 bars ($2.50 -> a $10 stop inside
    # a range price already traded through, wrongly tradeable).
    h1 = h1_series(BULL_AFTER)
    far = (8.0, 8.5, 6.0, 8.2)                                            # never comes back to the line
    deep = m5_at(70.0, 3.0, 3.2, -16.0, -1.0)                             # dips $16 under, closes back below the line
    m5 = [deep] + [m5_at(70.1 + k / 12, *far) for k in range(4)] + [m5_at(CONF_X, *PIN)]
    _, sigs = run(h1, m5)
    assert len(sigs) == 1
    s = sigs[0]
    assert s["sl_clamped"] and s["sl_structural_usd"] > P.sl_max_usd and s["risk_usd"] == P.sl_max_usd
    assert s["tradeable"] is False and "Stop clamped to $17" in s["rr_warning"]


def test_high2_invalidated_channel_backfills_its_pre_invalidation_confirm_into_the_shadow_log():
    # breakout at 68, M5 confirm at 70.5, then H1 bar 71 closes back inside. The channel stays INVALIDATED (never flips to
    # PULLBACK_ENTRY), and the confirm that was real at the time is backfilled, tagged, shadow-only (v5.25.7 decision #15).
    after = [(62, L(62) + 15), (BREAK, U(BREAK) + 3), (69, U(69) + 1.5), (70, U(70) + 1.0),
             (71, U(71) - 3), (73, U(73) + 12)]
    h1 = h1_series(after)
    chans, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    assert chans[0]["status"] == "INVALIDATED" and chans[0]["breakout"]["invalidated_ts"] == h1[71].ts + H
    assert len(sigs) == 1
    s = sigs[0]
    assert s["backfill"] == "pre_invalidation" and s["channel"]["resolution"] == "INVALIDATED" and s["note"].startswith("pre-invalidation:")
    assert (s["counts"], s["shadow_only"], s["trigger_type"], s["class"]) == (False, True, "channel_breakout", "extra")
    assert s["close_ts"] <= h1[71].ts                                         # the confirm closed before the invalidating bar opened
    assert chans[0]["signal_id"] == s["id"]


def test_high2_expired_channel_backfills_its_in_window_confirm_as_pre_expiry():
    # the pullback confirmed at 70.5 (inside the 12-bar window) but the series runs 14 bars past the breakout: the channel is
    # EXPIRED and stays EXPIRED; the in-window confirm is backfilled and tagged pre_expiry.
    h1 = h1_series(BULL_AFTER[:-1] + [(BREAK + 14, U(BREAK + 14) + 15)])
    chans, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    assert chans[0]["status"] == "EXPIRED" and len(sigs) == 1
    assert sigs[0]["backfill"] == "pre_expiry" and sigs[0]["counts"] is False and sigs[0]["shadow_only"] is True


def test_a_live_breakout_signal_is_not_tagged_and_a_channel_with_no_confirm_backfills_nothing():
    h1 = h1_series(BULL_AFTER)
    _, sigs = run(h1, [m5_at(CONF_X, *PIN)])
    assert len(sigs) == 1 and "backfill" not in sigs[0]
    after = [(62, L(62) + 15), (BREAK, U(BREAK) + 3), (69, U(69) + 1.5), (70, U(70) + 1.0), (71, U(71) - 3), (73, U(73) + 12)]
    chans, none = run(h1_series(after), [])
    assert chans[0]["status"] == "INVALIDATED" and none == []


# ---- v5.25.7 decision #16: a projected-TP1 (2.0R, no opposing zone) channel row is measured but never tradeable --------------------
def test_projected_tp1_channel_row_stays_in_the_shadow_log_but_is_not_tradeable():
    h1 = h1_series(BULL_AFTER)
    _, sigs = run(h1, [m5_at(CONF_X, *PIN)], zones=())                        # no opposing zone anywhere
    assert len(sigs) == 1
    s = sigs[0]
    assert s["tp1_projected"] is True and s["rr1"] == 2.0
    assert s["tradeable"] is False and "projected TP1" in s["blocked"] and "projected TP1" in s["rr_warning"]
    assert (s["counts"], s["shadow_only"], s["class"]) == (False, True, "extra")          # still logged, never COUNTS


def test_a_real_zone_target_keeps_the_row_tradeable_even_when_only_tp2_is_projected():
    h1 = h1_series(BULL_AFTER)
    _, sigs = run(h1, [m5_at(CONF_X, *PIN)])                                  # TP_ZONE is the only zone: TP1 real, TP2 projected
    s = sigs[0]
    assert s["tp1_projected"] is False and s["tradeable"] is True and s["blocked"] is None
    assert s["tp1"] == round(TP_ZONE.bottom - P.spread_usd, 2)


def _m15_at(x, o_off, h_off, l_off, c_off):
    """An M15 candle opening at channel bar position `x` (fractional H1 index), prices relative to U(x)."""
    u = U(x)
    return Candle(int(T0 + x * H), u + o_off, u + h_off, u + l_off, u + c_off)


def test_medium1_entry_close_is_judged_against_the_line_at_the_close_time():
    # the line rises $0.25 during one M15 candle: a close $0.10 above the line at the OPEN but $0.15 below the
    # line at the CLOSE is not a confirmation (the old code accepted it against the open-time line).
    h1 = h1_series(BULL_AFTER)
    st = structure(h1)
    close_call = _m15_at(CONF_X, 0.05, 0.20, -0.10, 0.10)
    _, sigs = scan_channels(st, {TF.M5: [], TF.M15: [close_call]}, 2.0, [TP_ZONE], now_after(h1), P, None)
    assert sigs == []
    above = _m15_at(CONF_X, 0.05, 0.40, -0.10, 0.30)                       # closes $0.05 above the close-time line
    _, sigs = scan_channels(st, {TF.M5: [], TF.M15: [above]}, 2.0, [TP_ZONE], now_after(h1), P, None)
    assert len(sigs) == 1 and sigs[0]["side"] == "BUY" and sigs[0]["tf"] == "M15"
