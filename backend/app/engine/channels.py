"""Channel (parallel trendline) breakout-pullback signals: SHADOW ONLY (paper-logged, never COUNTS, never the 1/day slot).

A channel is two parallel trendlines on ONE timeframe (v5.25.8: M5 / M15 / M30 / H1 / H4 / D1 / W1, never M1; each from its own closed bars
and ATR): an upper resistance line through >= 3 swing highs and
a lower support line through >= 3 swing lows. Lines live in BAR-INDEX space of that timeframe (like a chart: weekend gaps do not bend
the line); an M5/M15 time is mapped onto the channel TF's bar index to read the line value there.

  1. Breakout   : a CLOSED channel-TF candle closes beyond a line by >= the $0.50 clean-close buffer (`clean_close_buffer_usd`, the
                  same buffer as the pattern neckline rule). Above the upper line = bullish, below the lower line = bearish. A wick
                  beyond the line without such a close is NOT a breakout.
  2. Invalidated: a later closed channel-TF candle closes back INSIDE the channel beyond the buffer -> no signal (an entry is only
                  accepted from candles that closed before that candle opened).
  3. Expired    : no pullback + confirmation within 12 closed channel-TF bars after the breakout -> stale, no signal.
  4. Entry      : a CLOSED M5 / M15 candle at the broken line: bullish = its low reaches the line (+ the at-zone pad, 0.15 x M5 ATR)
                  and it closes ABOVE the line; bearish mirrors it (the close-outside logic of the zone gate, on the sloping line). Its
                  pin-first direction (level_signals.candle_direction on the line) must not oppose the breakout.
  5. Plan       : risk.build_plan with the level params (warn + clamp): SL beyond the trendline / pullback swing, $10 floor, clamped to
                  $17 (Option A: a clamped stop is shadow-only, clamp_shadow_note); TP1 = the next opposing zone; RR to TP1 >= 2 for a
                  tradeable row. TP2 = the channel-width measured move from the breakout point (at least TP1 + 1R).
  6. Gate       : level_signals.pattern_conflict_find / note, unchanged: a CONFIRMED opposing pattern on a TF >= the signal TF with its
                  neckline within $30 of the broken line at the entry -> blocked (shadow row with the note).

M5 ONLY (approved): when the rules above find NO channel on M5, or only an EXPIRED / INVALIDATED one (then only a live INSIDE / BREAKOUT
result replaces it; the replaced channel still gets its shadow backfill), a second pass accepts 2 touches per line and a 16 % width drift, but only
among the last 36 bars' swings and with the two lines overlapping >= 10 bars (`ChannelParams.m5_*`). Such a channel is marked `relaxed`.
Every other timeframe, breakout / invalidation / expiry / entry / plan / gate are the same. Still SHADOW only.

Every row: trigger_type="channel_breakout", counts=False, class="extra", shadow_only=True. COUNTS promotion is a separate decision.
"""
from __future__ import annotations

import logging
from bisect import bisect_right
from dataclasses import dataclass, field, replace

from .candle_score import score
from .entities import Candle, Pattern, Pivot, Side, TF, Trigger, Zone, ZoneRole, ZoneState
from .level_signals import (_join_note, _lvl_params, _only_closed, _pattern_ref, candle_direction, clamp_shadow_note,
                            pattern_conflict_find, pattern_conflict_note, risk_meta, window_start)
from .params import DEFAULT_PARAMS, EngineParams
from .risk import build_plan
from .xpattern import confirm_index

CHANNEL_TFS: tuple[TF, ...] = (TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1)   # v5.25.8; M1 excluded (noise, extra API load)
# Signal ids of these channel TFs keep the pre-5.25.8 form (they are already in the paper ledger); the others carry the channel TF, so one
# confirm candle serving two channels of different timeframes never collides (the tracker dedupes by id).
CONFIRM_TFS: tuple[TF, ...] = (TF.M15, TF.M5)          # M15 first: on an equal close time the higher TF wins


@dataclass(frozen=True, slots=True)
class ChannelParams:
    min_touches: int = 3            # per trendline (same count as a zone)
    touch_tol_atr: float = 0.25     # a swing wick is ON the line within 0.25 x ATR(channel TF)
    parallel_tol: float = 0.15      # |width at end - width at start| <= 15 % of the mean width
    min_width_atr: float = 1.5      # channel width >= max(1.5 x ATR(channel TF), $20)
    min_width_usd: float = 20.0
    min_slope_atr: float = 0.5      # the lines travel >= 0.5 x ATR over the span (flatter = a horizontal range: zones cover it)
    min_overlap_bars: int = 3       # v5.25.7 (A4-LOW-2, approved): the two lines' touch spans must overlap by >= 3 bars (was 1)
    min_touch_gap: int = 3          # touches on one line at least 3 bars apart
    lookback_bars: int = 150        # channel-TF bars searched for swings
    expiry_bars: int = 12           # pullback + confirmation must come within 12 closed channel-TF bars of the breakout
    # M5-only fallback (approved): used ONLY when the strict rules above find no M5 channel. Never applied to another timeframe.
    m5_min_touches: int = 2         # 2 touches per line (0 = fallback off)
    m5_parallel_tol: float = 0.16   # width drift up to 16 % (the user's drawn channel drifts 15.05 %)
    m5_lookback_bars: int = 36      # tighter: only swings of the last 36 M5 bars (3 h)
    m5_min_overlap_bars: int = 10   # tighter: the two lines' touch spans overlap >= 10 bars

    def m5_fallback(self) -> "ChannelParams | None":
        if self.m5_min_touches <= 0:
            return None
        return replace(self, min_touches=self.m5_min_touches, parallel_tol=self.m5_parallel_tol,
                       lookback_bars=self.m5_lookback_bars, min_overlap_bars=self.m5_min_overlap_bars)


DEFAULT_CH = ChannelParams()

log = logging.getLogger("engine")
DEAD_STATUSES = ("EXPIRED", "INVALIDATED")
LIVE_STATUSES = ("INSIDE", "BREAKOUT")        # as set by resolve(); PULLBACK_ENTRY only comes later, from a BREAKOUT
PROJECTED_NOTE = "projected TP1 (2.0R, no opposing zone): not tradeable, shadow measurement only"


@dataclass(slots=True)
class Line:
    kind: str                       # "H" upper / "L" lower
    m: float                        # slope, $ per channel-TF bar
    x0: int                         # anchor bar index
    y0: float                       # line value at x0
    touches: list[Pivot]

    def at(self, x: float) -> float:
        return self.y0 + self.m * (x - self.x0)

    @property
    def first(self) -> int:
        return self.touches[0].idx

    @property
    def last(self) -> int:
        return self.touches[-1].idx


@dataclass(slots=True)
class Channel:
    tf: TF
    upper: Line
    lower: Line
    start: int
    end: int
    width: float
    drift: float
    known: int                      # first bar index at which every touch pivot was confirmed (no look-ahead)
    status: str = "INSIDE"          # INSIDE | UNCONFIRMED | BREAKOUT | PULLBACK_ENTRY | INVALIDATED | EXPIRED
    breakout_idx: int | None = None
    side: Side | None = None
    invalid_idx: int | None = None
    extra: dict = field(default_factory=dict)
    superseded: "Channel | None" = None     # M5 only: the dead strict channel a live fallback replaced (signal backfill, never shown)

    @property
    def touches(self) -> int:
        return len(self.upper.touches) + len(self.lower.touches)


def frac_index(candles: list[Candle], ts_list: list[int], ts: float, sec: int) -> float:
    """`ts` on the channel TF's bar-index axis (fractional inside a bar; extrapolated past the last bar)."""
    i = bisect_right(ts_list, ts) - 1
    if i < 0:
        return (ts - candles[0].ts) / sec
    f = (ts - candles[i].ts) / sec
    return i + (f if i == len(candles) - 1 else min(f, 1.0))


def _dedupe_gap(pts: list[Pivot], gap: int) -> list[Pivot]:
    out: list[Pivot] = []
    for x in pts:
        if not out or x.idx - out[-1].idx >= gap:
            out.append(x)
    return out


def _lines(pts: list[Pivot], kind: str, tol: float, cp: ChannelParams) -> list[Line]:
    """Every line through two same-kind swings that carries >= min_touches swings within `tol` and has no same-kind swing beyond
    it (outside the channel) by more than `tol` between its first and last touch."""
    out: list[Line] = []
    sign = 1.0 if kind == "H" else -1.0                  # + = outside the channel for this line
    xs, ys = [x.idx for x in pts], [x.price for x in pts]
    n, gap = len(pts), cp.min_touch_gap
    for a in range(n):
        xa, ya = xs[a], ys[a]
        for b in range(a + 1, n):
            if xs[b] - xa < gap:
                continue
            m = (ys[b] - ya) / (xs[b] - xa)
            dev = [ys[k] - (ya + m * (xs[k] - xa)) for k in range(n)]
            on_idx = [k for k in range(n) if -tol <= dev[k] <= tol]
            if len(on_idx) < cp.min_touches:
                continue
            on = _dedupe_gap([pts[k] for k in on_idx], gap)
            if len(on) < cp.min_touches:
                continue
            lo, hi = on[0].idx, on[-1].idx
            if any(sign * dev[k] > tol for k in range(n) if lo <= xs[k] <= hi):
                continue
            out.append(Line(kind, m, xa, ya, on))
    return out


def detect_channel(candles: list[Candle], tf: TF, atrs: list[float], pivots: list[Pivot], atr: float, swing_k: float,
                   p: EngineParams = DEFAULT_PARAMS, cp: ChannelParams = DEFAULT_CH) -> Channel | None:
    """The most recent confirmed channel on this timeframe (latest last touch, then the most touches, then the tightest), or None.
    `candles` = CLOSED candles of `tf`; `pivots` = that TF's zone swings (zones.zone_pivots). M5 only: if the strict rules find nothing,
    or what they find is EXPIRED / INVALIDATED, one more pass with `cp.m5_fallback()` (its result carries relaxed=True in the payload).
    A live strict channel (INSIDE / BREAKOUT, incl. one about to get its pullback entry) and an UNCONFIRMED one are never replaced."""
    ch = _best_channel(candles, tf, atrs, pivots, atr, swing_k, p, cp)
    if tf is not TF.M5 or (loose := cp.m5_fallback()) is None:
        return ch
    if ch is not None:
        resolve(ch, candles, p, cp)                              # sets the status; running it again later changes nothing
        if ch.status not in DEAD_STATUSES:
            return ch
    alt = _best_channel(candles, tf, atrs, pivots, atr, swing_k, p, loose)
    if alt is None:
        return ch
    if ch is not None:
        resolve(alt, candles, p, loose)
        if alt.status not in LIVE_STATUSES:                      # one hidden channel for another gains nothing
            return ch
        alt.superseded = ch
    alt.extra["relaxed"] = True
    return alt


def _best_channel(candles: list[Candle], tf: TF, atrs: list[float], pivots: list[Pivot], atr: float, swing_k: float,
                  p: EngineParams, cp: ChannelParams) -> Channel | None:
    n = len(candles)
    if n < 20 or atr <= 0 or not pivots:
        return None
    lo_idx = max(0, n - cp.lookback_bars)
    pv = [x for x in pivots if lo_idx <= x.idx < n]
    highs, lows = [x for x in pv if x.kind == "H"], [x for x in pv if x.kind == "L"]
    tol, buf = cp.touch_tol_atr * atr, p.clean_close_buffer_usd
    min_w = max(cp.min_width_atr * atr, cp.min_width_usd)
    best: tuple | None = None
    lower_lines = _lines(lows, "L", tol, cp)
    for u in _lines(highs, "H", tol, cp):
        for lw in lower_lines:
            if min(u.last, lw.last) - max(u.first, lw.first) < cp.min_overlap_bars:
                continue                                            # the two lines must coexist in time for >= 3 bars
            s, e = min(u.first, lw.first), max(u.last, lw.last)
            ws, we = u.at(s) - lw.at(s), u.at(e) - lw.at(e)
            if ws <= 0 or we <= 0:
                continue
            width, drift = (ws + we) / 2, abs(we - ws)
            if width < min_w or drift > cp.parallel_tol * width:
                continue
            if min(abs(u.m), abs(lw.m)) * (e - s) < cp.min_slope_atr * atr:
                continue                                            # v5.25.7 (A4-LOW-1, approved): EACH line travels >= 0.5 x ATR, not the average
            if any(x.price > u.at(x.idx) + tol for x in highs if s <= x.idx <= e) or \
                    any(x.price < lw.at(x.idx) - tol for x in lows if s <= x.idx <= e):
                continue
            if any(candles[i].c > u.at(i) + buf or candles[i].c < lw.at(i) - buf for i in range(s, e + 1)):
                continue                                            # a close through a line inside the span = not one channel
            key = (e, len(u.touches) + len(lw.touches), -drift)
            if best is None or key > best[0]:
                best = (key, u, lw, s, e, width, drift)
    if best is None:
        return None
    _, u, lw, s, e, width, drift = best
    known = max(confirm_index(candles, atrs, x, swing_k) for x in (*u.touches, *lw.touches))
    return Channel(tf, u, lw, s, e, round(width, 2), round(drift, 2), known)


def resolve(ch: Channel, candles: list[Candle], p: EngineParams = DEFAULT_PARAMS, cp: ChannelParams = DEFAULT_CH) -> None:
    """Breakout -> invalidation / expiry on the channel TF's CLOSED candles (sets status, breakout_idx, side, invalid_idx)."""
    buf, n = p.clean_close_buffer_usd, len(candles)
    for j in range(ch.end + 1, n):
        c = candles[j]
        side = Side.BUY if c.c > ch.upper.at(j) + buf else Side.SELL if c.c < ch.lower.at(j) - buf else None
        if side is None:
            continue
        if j < ch.known:                                            # broke before its own swings were confirmed: never a live channel
            ch.status, ch.breakout_idx, ch.side = "UNCONFIRMED", j, side
            return
        ch.status, ch.breakout_idx, ch.side = "BREAKOUT", j, side
        line = ch.upper if side is Side.BUY else ch.lower
        for k in range(j + 1, min(j + cp.expiry_bars, n - 1) + 1):
            ck = candles[k]
            if (side is Side.BUY and ck.c < line.at(k) - buf) or (side is Side.SELL and ck.c > line.at(k) + buf):
                ch.status, ch.invalid_idx = "INVALIDATED", k
                return
        if n - 1 >= j + cp.expiry_bars:
            ch.status = "EXPIRED"
        return


def _line_zone(ch: Channel, level: float, side: Side) -> Zone:
    return Zone(id=f"channel-{ch.tf.value}-{ch.upper.x0}-{ch.lower.x0}", tf=ch.tf, top=level, bottom=level, state=ZoneState.VALID,
                touches=[], pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0,
                role=ZoneRole.SUPPORT if side is Side.BUY else ZoneRole.RESISTANCE)


def find_entry(ch: Channel, candles: list[Candle], confirm_by_tf: dict[TF, list[Candle]], pad: float, now: int,
               p: EngineParams = DEFAULT_PARAMS, cp: ChannelParams = DEFAULT_CH) -> tuple[TF, int, Candle, float, str] | None:
    """Earliest CLOSED M5/M15 candle at the broken line inside the window (breakout close .. 12 channel bars, and before the bar that
    invalidated the setup opened). Returns (tf, idx, candle, line value, pin-first kind)."""
    if ch.breakout_idx is None or ch.side is None or ch.status == "UNCONFIRMED":
        return None
    sec, j = ch.tf.seconds, ch.breakout_idx
    ts_list = [c.ts for c in candles]
    t_from = candles[j].ts + sec
    t_to = candles[j + cp.expiry_bars].ts + sec if j + cp.expiry_bars < len(candles) else t_from + cp.expiry_bars * sec
    if ch.invalid_idx is not None:
        t_to = min(t_to, candles[ch.invalid_idx].ts)
    line, buy = (ch.upper if ch.side is Side.BUY else ch.lower), ch.side is Side.BUY
    best = None
    for tf in CONFIRM_TFS:
        for i, c in enumerate(_only_closed(confirm_by_tf.get(tf) or [], tf, now)):
            close = c.ts + tf.seconds
            if c.ts < t_from or close > t_to:
                continue
            lv = line.at(frac_index(candles, ts_list, c.ts, sec))
            # the close is judged against the line at the CLOSE time, not the open: on a sloping line the two
            # differ (a $5/bar channel misjudges an M15 close by $1.25 — more than the $0.50 buffer). The wick
            # test keeps the open-time value (the intra-bar time of the extreme is unknowable).
            lv_close = line.at(frac_index(candles, ts_list, c.ts + tf.seconds, sec))
            if not ((c.l <= lv + pad and c.c > lv_close) if buy else (c.h >= lv - pad and c.c < lv_close)):
                continue
            d = candle_direction(c, _line_zone(ch, lv_close, ch.side))
            if d is None or d[0] is not ch.side:
                continue
            if best is None or close < best[2].ts + best[0].seconds:
                best = (tf, i, c, lv_close, d[1])
    return best


def line_points(ln: Line, candles: list[Candle], sec: int, start: int) -> list[dict]:
    """Display-only chart anchors: the line's value at the channel's first bar, last bar and both sides of every time gap (weekend /
    holiday). Lines live in bar-index space, so a gap does not bend them; straight interpolation in TIME between consecutive points
    is therefore exact on any chart timeframe. (Detection / signals never read this.)"""
    n = len(candles)
    keep = [i for i in range(start, n)
            if i in (start, n - 1) or candles[i].ts - candles[i - 1].ts > 1.5 * sec or (i + 1 < n and candles[i + 1].ts - candles[i].ts > 1.5 * sec)]
    return [{"ts": candles[i].ts, "price": round(ln.at(i), 2)} for i in keep]


def _line_out(ln: Line, candles: list[Candle], ts_list: list[int], sec: int, now: int, start: int) -> dict:
    return {"slope_per_bar": round(ln.m, 4), "anchor_ts": candles[start].ts, "intercept": round(ln.at(start), 2),
            "value_last_bar": round(ln.at(len(candles) - 1), 2), "points": line_points(ln, candles, sec, start),
            "value_now": round(ln.at(frac_index(candles, ts_list, now, sec)), 2),
            "touches": [{"ts": x.ts, "price": round(x.price, 2)} for x in ln.touches]}


def channel_out(ch: Channel, candles: list[Candle], now: int, atr: float = 0.0, cp: ChannelParams = DEFAULT_CH) -> dict:
    """Snapshot row. `atr` = the channel TF's reference ATR (display: the UI shows distance in ATR, filters nothing); `expiry_bars_left` =
    closed channel-TF bars left of the 12-bar pullback window (None when there is no breakout)."""
    sec, ts_list = ch.tf.seconds, [c.ts for c in candles]
    out = {"id": f"{ch.tf.value}-{candles[ch.start].ts}-{candles[ch.end].ts}", "tf": ch.tf.value,
           "upper": _line_out(ch.upper, candles, ts_list, sec, now, ch.start),
           "lower": _line_out(ch.lower, candles, ts_list, sec, now, ch.start),
           "width": ch.width, "width_drift": ch.drift, "touches": ch.touches,
           "start_ts": candles[ch.start].ts, "end_ts": candles[ch.end].ts, "last_bar_ts": candles[-1].ts, "now_ts": now,
           "status": ch.status, "breakout": None,
           "atr": round(atr, 2), "expiry_bars": cp.expiry_bars, "bars_since_breakout": None, "expiry_bars_left": None}
    if ch.breakout_idx is not None and ch.side is not None:
        j, buy = ch.breakout_idx, ch.side is Side.BUY
        since = len(candles) - 1 - j
        out["bars_since_breakout"], out["expiry_bars_left"] = since, max(0, cp.expiry_bars - since)
        out["breakout"] = {"direction": "BULLISH" if buy else "BEARISH", "side": ch.side.value,
                           "trendline": "upper" if buy else "lower", "close": candles[j].c,
                           "line_value": round((ch.upper if buy else ch.lower).at(j), 2),
                           "ts": candles[j].ts, "close_ts": candles[j].ts + sec,
                           "invalidated_ts": None if ch.invalid_idx is None else candles[ch.invalid_idx].ts + sec}
    out.update(ch.extra)
    return out


def tp1_is_projected(entry: float, side: Side, targets: list[Zone], own: Zone) -> bool:
    """True when TP1 is the projected 2.0R target: no opposing zone lies beyond the entry (the same selection `build_plan` uses for TP1).
    `plan.tp_projected` is broader (it is also set when only TP2 is projected, i.e. with exactly one zone), so it is not used for this."""
    if side is Side.BUY:
        return not any(z.bottom > entry and z is not own for z in targets)
    return not any(z.top < entry and z is not own for z in targets)


def build_channel_signal(ch: Channel, candles: list[Candle], entry: tuple, confirm_by_tf: dict[TF, list[Candle]],
                         zones: list[Zone], atr_conf: float, p: EngineParams = DEFAULT_PARAMS,
                         patterns: list[Pattern] | None = None) -> dict | None:
    tf, i, c, lv, kind = entry
    side, buy = ch.side, ch.side is Side.BUY
    sec = ch.tf.seconds
    brk_close = candles[ch.breakout_idx].ts + sec
    # SL anchor: beyond the trendline AND the pullback swing — every confirm-TF bar of the pullback move, from
    # the breakout close to the entry candle. The old 3-bar window missed pullback extremes that formed more than
    # 3 confirm bars before the entry and understated the structural stop (a $19.60 true stop was reported as
    # $2.85 and widened to a $10 stop inside the pullback range). An earlier separate dip in the same window
    # also widens the stop: conservative — it can only push a row to clamped/shadow, never understate risk.
    cs = _only_closed(confirm_by_tf.get(tf) or [], tf, c.ts + tf.seconds)
    leg = [b for b in cs if brk_close <= b.ts <= c.ts] or [c]
    if buy:
        anchor = Candle(c.ts, c.o, c.h, min([b.l for b in leg] + [lv]), c.c)
    else:
        anchor = Candle(c.ts, c.o, max([b.h for b in leg] + [lv]), c.l, c.c)
    trig = Trigger(kind, tf, side, anchor, i, score(c, p), 0.6, rejection=anchor, rejection_idx=i)
    lz = _line_zone(ch, lv, side)
    targets = [z for z in zones if z.state is not ZoneState.RETIRED]
    plan, why = build_plan(side, trig, lz, targets, atr_conf, p=_lvl_params(p))
    if plan is None:
        log.warning("channel signal dropped: build_plan refused %s %s entry candle %s (%s)", ch.tf.value, side.value, c.ts, why)
        return None
    risk = abs(plan.entry - plan.sl)
    j = ch.breakout_idx
    mm = ch.upper.at(j) + ch.width if buy else ch.lower.at(j) - ch.width       # measured move from the breakout point
    tp2 = max(mm, plan.tp1 + risk) if buy else min(mm, plan.tp1 - risk)
    tradeable = plan.rr_warning is None
    why = plan.rr_warning
    # the clamp note is joined to an RR failure instead of hiding it (a sub-2:1 AND clamped row names both reasons)
    clamp_note = clamp_shadow_note(plan, p)
    if clamp_note:
        tradeable, why = False, _join_note(why, clamp_note) if why else clamp_note
    # v5.25.7 (A4-LOW-6, approved): TP1 projected at exactly 2.0R because no opposing zone exists is NOT a real target: the row stays in
    # the shadow log (so it is measured) but is marked not tradeable. It never COUNTS either way.
    tp1_projected = tp1_is_projected(plan.entry, side, targets, lz)
    if tp1_projected:
        tradeable, why = False, _join_note(why, PROJECTED_NOTE) if why else PROJECTED_NOTE
    level = round(lv, 2)
    ch_info = {"tf": ch.tf.value, "direction": "BULLISH" if buy else "BEARISH", "trendline": "upper" if buy else "lower",
               "line_at_entry": level, "breakout_close": candles[j].c, "breakout_ts": candles[j].ts,
               "breakout_line": round((ch.upper if buy else ch.lower).at(j), 2), "width": ch.width,
               "upper_slope": round(ch.upper.m, 4), "lower_slope": round(ch.lower.m, 4),
               "upper_touches": len(ch.upper.touches), "lower_touches": len(ch.lower.touches),
               "measured_move": round(mm, 2)}
    sig = {
        "id": f"CH-{side.value}-{tf.value}-{c.ts}-{ch.tf.value}", "side": side.value, "source": "CHANNEL", "zone_id": lz.id,
        "zone_top": level, "zone_bottom": level, "zone_tf": ch.tf.value, "tf": tf.value,
        "ts": c.ts, "close_ts": c.ts + tf.seconds, "o": c.o, "h": c.h, "l": c.l, "c": c.c, "kind": kind, "strength": 0,
        "entry": plan.entry, "sl": plan.sl, "tp1": plan.tp1, "tp2": round(tp2, 2), "rr1": plan.rr_tp1,
        "rr2": round(abs(tp2 - plan.entry) / risk, 2) if risk else plan.rr_tp2, "tp1_projected": tp1_projected,
        "note": f"beyond the trendline / pullback swing; {plan.sl_note}", **risk_meta(plan, side.value),
        "counts": False, "tradeable": tradeable, "blocked": None if tradeable else why,
        "trigger_type": "channel_breakout", "shadow_only": True, "daily_cap": p.max_trades_per_day, "channel": ch_info,
    }
    sig.update({"class": "extra", "extra": True, "rr_warning": why})
    if ch.extra.get("relaxed"):                              # M5 fallback channel: say so on the row
        sig["channel"]["relaxed"] = True
        sig["note"] = f"2-touch 5m channel: {sig['note']}"
    pt_c = pattern_conflict_find(side.value, tf.value, level, level, patterns)   # the unchanged v5.25.6 gate, on the broken line
    if pt_c:
        why_p = pattern_conflict_note(side.value, tf.value, level, level, [pt_c])
        sig.update({"tradeable": False, "blocked": why_p, "pattern_conflict": why_p, "pattern_ref": _pattern_ref(pt_c),
                    "rr_warning": _join_note(sig.get("rr_warning"), why_p)})
    return sig


def _backfill_signal(ch: Channel, candles: list[Candle], confirm_by_tf: dict[TF, list[Candle]], pad: float, zones: list[Zone], atr_m5: float,
                     now: int, p: EngineParams, patterns: list[Pattern] | None, cp: ChannelParams) -> dict | None:
    """The tagged shadow row of an INVALIDATED / EXPIRED channel whose confirm fired inside its window, or None."""
    got = find_entry(ch, candles, confirm_by_tf, pad, now, p, cp)
    if got is None:
        return None
    sig = build_channel_signal(ch, candles, got, confirm_by_tf, zones, atr_m5, p, patterns)
    if sig is None:
        return None
    tag = "pre_invalidation" if ch.status == "INVALIDATED" else "pre_expiry"
    sig["backfill"] = tag
    sig["channel"]["resolution"] = ch.status
    sig["note"] = f"{tag.replace('_', '-')}: the channel later {'closed back inside' if tag == 'pre_invalidation' else 'ran out its 12 bars'}; {sig['note']}"
    ch.extra["signal_id"] = sig["id"]
    return sig


def scan_channels(structure: dict[TF, tuple[list[Candle], list[float], list[Pivot], float, float]],
                  confirm_by_tf: dict[TF, list[Candle]], atr_m5: float, zones: list[Zone], now: int,
                  p: EngineParams = DEFAULT_PARAMS, patterns: list[Pattern] | None = None,
                  cp: ChannelParams = DEFAULT_CH) -> tuple[list[dict], list[dict]]:
    """`structure[tf]` = (CLOSED candles, ATR series, zone swings, reference ATR, zone swing k) for each of CHANNEL_TFS.
    Returns (channels payload, shadow signals newest first)."""
    channels, signals = [], []
    pad = p.zone_touch_pad_atr * atr_m5
    start = window_start(now)
    for tf in CHANNEL_TFS:
        if tf not in structure:
            continue
        candles, atrs, pivots, atr, k = structure[tf]
        candles = _only_closed(candles, tf, now)
        ch = detect_channel(candles, tf, atrs[:len(candles)], pivots, atr, k, p, cp)
        if ch is None:
            continue
        resolve(ch, candles, p, cp)
        # Only a live BREAKOUT can still produce a LIVE entry (status -> PULLBACK_ENTRY). A channel that already closed back inside
        # (INVALIDATED) or ran out its 12-bar window (EXPIRED) must stay dead: running find_entry for it both
        # emits a signal for a dead setup and overwrites its status with PULLBACK_ENTRY, hiding the
        # invalidation/expiry from the panel. Live passes already capture a confirm while the channel is
        # still BREAKOUT (the 12th-bar confirm is caught while that channel bar is still forming), so
        # nothing valid is lost.
        if ch.superseded is not None and atr_m5 > 0:
            # the dead strict channel a live M5 fallback replaced is not shown, but its confirm-before-it-died row is still logged (decision #15)
            old = ch.superseded
            sig = _backfill_signal(old, candles, confirm_by_tf, pad, zones, atr_m5, now, p, patterns, cp)
            if sig is not None and sig["close_ts"] >= start:
                signals.append(sig)
        if ch.status == "BREAKOUT" and atr_m5 > 0:
            got = find_entry(ch, candles, confirm_by_tf, pad, now, p, cp)
            if got is not None:
                sig = build_channel_signal(ch, candles, got, confirm_by_tf, zones, atr_m5, p, patterns)
                if sig is not None:
                    ch.status = "PULLBACK_ENTRY"
                    ch.extra["signal_id"] = sig["id"]
                    if sig["close_ts"] >= start:
                        signals.append(sig)
        elif ch.status in ("INVALIDATED", "EXPIRED") and atr_m5 > 0:
            # v5.25.7 (A4-HIGH-2, approved): a confirm that fired INSIDE the window before the channel closed back inside (or ran out its
            # 12 bars) was a real shadow signal at the time. It is backfilled (like the level-signal stale -> shadow backfill) so the shadow
            # stats are not survivorship-biased. The channel keeps its INVALIDATED / EXPIRED status, the row is tagged, never COUNTS.
            sig = _backfill_signal(ch, candles, confirm_by_tf, pad, zones, atr_m5, now, p, patterns, cp)
            if sig is not None and sig["close_ts"] >= start:
                signals.append(sig)
        channels.append(channel_out(ch, candles, now, atr, cp))
    return channels, sorted(signals, key=lambda s: -s["close_ts"])
