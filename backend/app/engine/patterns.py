"""Rules P1–P5: Double Top / Double Bottom / Head & Shoulders / Inverse H&S (v5.13 strict rules).

A pattern is real only if ALL of these hold (mirror for Double Bottom / Inverse H&S):
  1. Two peaks at nearly the same level: |top1 − top2| <= min(pattern_equal_tol_atr × ATR, pattern_equal_tol_pct % of
     price). H&S: the two shoulders, same tolerance; the head clears both shoulders by head_min_atr × ATR.
  2. A clear swing low between the peaks, and that swing low IS the neckline (H&S: the line through the two troughs).
     It is the lowest low between the peaks and sits at least pattern_neck_depth_atr × ATR below the lower peak.
  3. A decisive CLOSE beyond the neckline (close < neckline − clean_close_buffer_usd). A wick through does not count.
  4. Only after that close is the pattern BROKEN (confirmed). Before it, it is FORMING: never a setup, never an alert.
  5. A broken pattern goes STALE pattern_stale_hours after the breakout candle closed: no longer a live setup, not
     shown. It also fails if price closes back through the neckline, or closes beyond the higher peak / head before
     the break.
Status is ONE of FORMING | CONFIRMED | FALSE (or POTENTIAL from `potential()`, display only, a forming
sub-state). CONFIRMED means a closed candle broke and closed beyond the neckline (the old BROKEN /
RETEST distinction is kept in `Pattern.at_neckline`: True when price is back at the neckline after
the break). FALSE means price broke the structure / invalidation level before confirming — the
pattern is shown as invalidated, never dropped silently and never treated as valid. There is no
separate "confirmed" status any more, so a pattern can never be "forming" and "confirmed" at once.
A FORMING pattern always carries `needs_close`: the exact closed-candle close still needed to
confirm it (e.g. "15m close below 3,679.50"). A wick through the neckline never confirms.
"""
from __future__ import annotations

from collections.abc import Callable

from .params import DEFAULT_PARAMS, EngineParams
from .entities import Candle, Pattern, Pivot, Side, TF, Zone

MAX_AGE_BARS = 80                     # a FORMING pattern whose last peak is older than this is dropped


def _zone_at(price: float, zones: list[Zone], pad: float) -> Zone | None:
    hits = [z for z in zones if z.contains(price, pad)]
    return max(hits, key=lambda z: z.strength) if hits else None


def peak_tol(atr: float, price: float, p: EngineParams = DEFAULT_PARAMS) -> float:
    """How far apart two peaks (or two shoulders) may be and still count as the same level."""
    return min(p.pattern_equal_tol_atr * atr, p.pattern_equal_tol_pct / 100.0 * price)


def _neck(l1: Pivot, l2: Pivot, at_idx: int) -> float:
    """Neckline through two pivots, evaluated at bar `at_idx`."""
    if l2.idx == l1.idx:
        return l2.price
    slope = (l2.price - l1.price) / (l2.idx - l1.idx)
    return l2.price + slope * (at_idx - l2.idx)


_TF_LABEL = {"M5": "5m", "M15": "15m", "M30": "30m", "H1": "1h", "H4": "4h", "D1": "D", "W1": "W"}


def _needs_close(tf: TF, neck: float, bearish: bool, buf: float) -> str:
    """The exact closed-candle close still needed to confirm, e.g. "15m close below 3,679.50"."""
    side = "below" if bearish else "above"
    level = neck - buf if bearish else neck + buf
    return f"{_TF_LABEL.get(tf.value, tf.value)} close {side} {level:,.2f}"


def _lifecycle(candles: list[Candle], tf: TF, after: int, neck_at: Callable[[int], float], bearish: bool,
               invalid_level: float, retest_tol: float, p: EngineParams
               ) -> tuple[str | None, int | None, str, bool, str]:
    """Walk the candles after the last peak. Returns (status, breakout idx, reason, at_neckline, needs_close).
    status None = stale (expired, dropped — never shown as a live setup). An invalidation is NOT dropped:
    it returns FALSE so the UI can mark it invalidated instead of leaving it FORMING forever."""
    buf = p.clean_close_buffer_usd
    side = "below" if bearish else "above"
    brk: int | None = None
    for j in range(after + 1, len(candles)):
        c, neck = candles[j], neck_at(j)
        if brk is None:
            if (bearish and c.c > invalid_level) or (not bearish and c.c < invalid_level):
                return ("FALSE", None,
                        (f"invalidated: closed {'above' if bearish else 'below'} {invalid_level:,.2f} "
                         "before the neckline broke"), False, "")
            if (bearish and c.c < neck - buf) or (not bearish and c.c > neck + buf):
                brk = j
        elif (bearish and c.c > neck + retest_tol) or (not bearish and c.c < neck - retest_tol):
            return ("FALSE", brk,
                    f"invalidated: closed back {'above' if bearish else 'below'} the neckline after the break",
                    False, "")
    if brk is None:
        needs = _needs_close(tf, neck_at(len(candles) - 1), bearish, buf)
        return ("FORMING", None,
                f"forming: no candle has closed {side} the neckline yet (a wick does not count) — needs {needs}",
                False, needs)
    broke_at = candles[brk].ts + tf.seconds
    now = candles[-1].ts + tf.seconds                    # close time of the latest closed candle
    hours = (now - broke_at) / 3600.0
    # the stale window is at least 12 bars of the pattern's own timeframe: a flat 24 h gives a D1 pattern
    # ~1 bar to pull back before it is dropped, while an M5 pattern gets ~288 bars.
    limit_h = max(p.pattern_stale_hours, 12.0 * tf.seconds / 3600.0)
    if hours > limit_h:
        return None, brk, (f"stale: neckline broke {hours:.0f} h ago (limit {limit_h:.0f} h) "
                           "with no pullback entry: not a live setup"), False, ""
    last, neck = candles[-1], neck_at(len(candles) - 1)
    near = (last.h >= neck - retest_tol) if bearish else (last.l <= neck + retest_tol)
    if brk < len(candles) - 1 and near:
        return "CONFIRMED", brk, "neckline broken, price back at the neckline", True, ""
    return "CONFIRMED", brk, f"neckline broken {hours:.1f} h ago: waiting for the pullback", False, ""


def trough_neck(candles: list[Candle], b: Pivot, bearish: bool) -> float:
    """v5.25.7 (REVIEW M1, approved): the double top / bottom neckline is the BODY edge of the trough pivot candle, the single candle
    that made the extreme between the two peaks: min(open, close) of the lowest-low candle for a double top, max(open, close) of the
    highest-high candle for a double bottom. Not the raw wick extreme (`b.price`) and not a multi-candle median. The swing itself
    (peak equality, depth, `_clear_low_between`) is still judged on wicks."""
    c = candles[b.idx]
    return min(c.o, c.c) if bearish else max(c.o, c.c)


def _clear_low_between(candles: list[Candle], a: Pivot, b: Pivot, c: Pivot, bearish: bool) -> bool:
    """b is the lowest low (highest high for a bottom) of every candle between the two peaks."""
    seg = candles[a.idx + 1:c.idx]
    if not seg or not (a.idx < b.idx < c.idx):
        return False
    return (min(x.l for x in seg) >= b.price - 1e-9) if bearish else (max(x.h for x in seg) <= b.price + 1e-9)


def double(candles: list[Candle], tf: TF, a: Pivot, b: Pivot, c: Pivot, atr: float,
           p: EngineParams = DEFAULT_PARAMS) -> tuple[Pattern | None, str]:
    """Double top (H-L-H) or double bottom (L-H-L) from three alternating swings. (pattern or None, reason)."""
    bearish = a.kind == "H"
    if not (a.kind == c.kind and b.kind != a.kind):
        return None, "not two peaks with a swing between"
    name = "DOUBLE_TOP" if bearish else "DOUBLE_BOTTOM"
    tol = peak_tol(atr, candles[-1].c, p)
    gap = abs(a.price - c.price)
    if gap > tol:
        return None, f"peaks {a.price:,.2f} / {c.price:,.2f} are ${gap:.2f} apart (limit ${tol:.2f}): not the same level"
    depth = (min(a.price, c.price) - b.price) if bearish else (b.price - max(a.price, c.price))
    if depth < p.pattern_neck_depth_atr * atr or not _clear_low_between(candles, a, b, c, bearish):
        return None, (f"no clear swing {'low' if bearish else 'high'} between the peaks "
                      f"(depth ${depth:.2f}, need ${p.pattern_neck_depth_atr * atr:.2f})")
    invalid = max(a.price, c.price) if bearish else min(a.price, c.price)
    neck = trough_neck(candles, b, bearish)                       # body edge of the trough pivot candle (M1), not the wick extreme
    st, brk, why, at_neck, needs = _lifecycle(candles, tf, c.idx, lambda j: neck, bearish, invalid,
                                              p.neckline_retest_atr * atr, p)
    if st is None:
        return None, why
    keys = {"top1": a.price, "top2": c.price} if bearish else {"bottom1": a.price, "bottom2": c.price}
    pt = Pattern(name, tf, Side.SELL if bearish else Side.BUY, st, keys, [a.ts, c.ts], round(neck, 3))
    pt.break_ts = candles[brk].ts if brk is not None else None
    pt.at_neckline = at_neck
    pt.needs_close = needs
    pt.note = why
    return pt, why


def head_shoulders(candles: list[Candle], tf: TF, a: Pivot, b: Pivot, c: Pivot, d: Pivot, e: Pivot, atr: float,
                   p: EngineParams = DEFAULT_PARAMS) -> tuple[Pattern | None, str]:
    """H&S (H-L-H-L-H) or inverse (L-H-L-H-L). (pattern or None, reason)."""
    bearish = a.kind == "H"
    if not (a.kind == c.kind == e.kind and b.kind == d.kind != a.kind):
        return None, "not shoulder-head-shoulder swings"
    name = "HEAD_SHOULDERS" if bearish else "INV_HEAD_SHOULDERS"
    tol = peak_tol(atr, candles[-1].c, p)
    gap = abs(a.price - e.price)
    if gap > tol:
        return None, f"shoulders {a.price:,.2f} / {e.price:,.2f} are ${gap:.2f} apart (limit ${tol:.2f})"
    head = (c.price - max(a.price, e.price)) if bearish else (min(a.price, e.price) - c.price)
    if head < p.head_min_atr * atr:
        return None, f"head clears the shoulders by only ${head:.2f} (need ${p.head_min_atr * atr:.2f})"
    depth = (min(a.price, e.price) - max(b.price, d.price)) if bearish else (min(b.price, d.price) - max(a.price, e.price))
    if depth < p.pattern_neck_depth_atr * atr or not (_clear_low_between(candles, a, b, c, bearish)
                                                     and _clear_low_between(candles, c, d, e, bearish)):
        return None, f"no clear neckline troughs (depth ${depth:.2f}, need ${p.pattern_neck_depth_atr * atr:.2f})"
    st, brk, why, at_neck, needs = _lifecycle(candles, tf, e.idx, lambda j: _neck(b, d, j), bearish, c.price,
                                              p.neckline_retest_atr * atr, p)
    if st is None:
        return None, why
    pt = Pattern(name, tf, Side.SELL if bearish else Side.BUY, st,
                 {"left_shoulder": a.price, "head": c.price, "right_shoulder": e.price}, [a.ts, c.ts, e.ts],
                 # the neckline slopes: store its value at the latest bar, not the frozen break-bar value
                 round(_neck(b, d, len(candles) - 1), 3))
    pt.break_ts = candles[brk].ts if brk is not None else None
    pt.at_neckline = at_neck
    pt.needs_close = needs
    pt.note = why
    return pt, why


def candidates(candles: list[Candle], tf: TF, pivots: list[Pivot], atr: float,
               p: EngineParams = DEFAULT_PARAMS) -> list[tuple[str, list[Pivot], Pattern | None, str]]:
    """Every recent swing combination the detector looks at, newest first, with its verdict (for audits)."""
    n, out = len(candles), []
    if atr <= 0 or len(pivots) < 3 or not candles:
        return out
    for j in range(len(pivots) - 5, max(-1, len(pivots) - 10), -1):
        if j < 0 or n - 1 - pivots[j + 4].idx > MAX_AGE_BARS:
            break
        pv = pivots[j:j + 5]
        if pv[0].kind == pv[2].kind == pv[4].kind:
            out.append(("HS" if pv[0].kind == "H" else "IHS", pv, *head_shoulders(candles, tf, *pv, atr, p)))
    for j in range(len(pivots) - 3, max(-1, len(pivots) - 8), -1):
        if j < 0 or n - 1 - pivots[j + 2].idx > MAX_AGE_BARS:
            break
        pv = pivots[j:j + 3]
        if pv[0].kind == pv[2].kind:
            out.append(("DT" if pv[0].kind == "H" else "DB", pv, *double(candles, tf, *pv, atr, p)))
    return out


def detect(candles: list[Candle], tf: TF, pivots: list[Pivot], atr: float,
           zones: list[Zone], p: EngineParams = DEFAULT_PARAMS) -> list[Pattern]:
    """The newest pattern of each kind, including FALSE (invalidated) ones so the UI can mark them
    instead of silently dropping them. H&S beats a double top on the same swings (more specific).
    A CONFIRMED pattern is never hidden behind a newer FORMING one of the same kind (the gate needs it):
    at most one FORMING/CONFIRMED and one FALSE per kind are returned. A FALSE pattern never suppresses
    a live pattern of another kind on the same swings."""
    pad = p.zone_touch_pad_atr * atr
    out: list[Pattern] = []
    seen: set[str] = set()              # kinds already emitted as FORMING / CONFIRMED
    seen_false: set[str] = set()        # kinds already emitted as FALSE
    confirmed_seen: set[str] = set()    # kinds already emitted as CONFIRMED
    live_seen: set[str] = set()         # kinds with a live (FORMING / CONFIRMED) pattern, for H&S-beats-DT
    for kind, pv, pt, _ in candidates(candles, tf, pivots, atr, p):
        if pt is None or (kind == "DT" and "HS" in live_seen) or (kind == "DB" and "IHS" in live_seen):
            continue
        if pt.status == "FALSE":
            if kind in seen_false:
                continue
        elif kind in seen and not (pt.status == "CONFIRMED" and kind not in confirmed_seen):
            continue
        z = None
        for price in [x.price for x in pv if x.kind == pv[0].kind] + [pt.neckline]:
            z = z or _zone_at(price, zones, pad)
        pt.at_zone = z.id if z else None
        out.append(pt)
        if pt.status == "FALSE":
            seen_false.add(kind)
        else:
            seen.add(kind)
            live_seen.add(kind)
            if pt.status == "CONFIRMED":
                confirmed_seen.add(kind)
    return out


def potential(candles: list[Candle], tf: TF, pivots: list[Pivot], atr: float, zones: list[Zone],
              p: EngineParams = DEFAULT_PARAMS) -> list[Pattern]:
    """Display only (never scored, never an alert): a pattern whose LAST leg is still in progress, e.g. price
    climbing back to the first top after the neckline low. Status = POTENTIAL ("forming"). Same peak tolerance."""
    if atr <= 0 or len(pivots) < 2 or not candles:
        return []
    tol = peak_tol(atr, candles[-1].c, p)
    pad = p.zone_touch_pad_atr * atr
    last = pivots[-1]
    after = candles[last.idx + 1:]
    if not after or len(candles) - 1 - last.idx > MAX_AGE_BARS:
        return []
    hi, lo, close = max(c.h for c in after), min(c.l for c in after), after[-1].c
    now_ts = after[-1].ts
    out: list[Pattern] = []
    if len(pivots) >= 4:
        a, b, c, d = pivots[-4:]
        if a.kind == "H" and c.kind == "H" and c.price - a.price >= p.head_min_atr * atr \
                and abs(hi - a.price) <= tol and hi < c.price - p.head_min_atr * atr and close > d.price:
            z = _zone_at(a.price, zones, pad) or _zone_at(c.price, zones, pad)
            out.append(Pattern("HEAD_SHOULDERS", tf, Side.SELL, "POTENTIAL",
                               {"left_shoulder": a.price, "head": c.price, "right_shoulder": hi},
                               [a.ts, c.ts, now_ts], round(_neck(b, d, len(candles) - 1), 3), z.id if z else None))
        if a.kind == "L" and c.kind == "L" and a.price - c.price >= p.head_min_atr * atr \
                and abs(lo - a.price) <= tol and lo > c.price + p.head_min_atr * atr and close < d.price:
            z = _zone_at(a.price, zones, pad) or _zone_at(c.price, zones, pad)
            out.append(Pattern("INV_HEAD_SHOULDERS", tf, Side.BUY, "POTENTIAL",
                               {"left_shoulder": a.price, "head": c.price, "right_shoulder": lo},
                               [a.ts, c.ts, now_ts], round(_neck(b, d, len(candles) - 1), 3), z.id if z else None))
    if not out:
        a, b = pivots[-2:]
        if a.kind == "H" and b.kind == "L" and abs(hi - a.price) <= tol and close > b.price:
            z = _zone_at(a.price, zones, pad)
            out.append(Pattern("DOUBLE_TOP", tf, Side.SELL, "POTENTIAL", {"top1": a.price, "top2": hi},
                               [a.ts, now_ts], round(b.price, 3), z.id if z else None))
        if a.kind == "L" and b.kind == "H" and abs(lo - a.price) <= tol and close < b.price:
            z = _zone_at(a.price, zones, pad)
            out.append(Pattern("DOUBLE_BOTTOM", tf, Side.BUY, "POTENTIAL", {"bottom1": a.price, "bottom2": lo},
                               [a.ts, now_ts], round(b.price, 3), z.id if z else None))
    for pt in out:                       # POTENTIAL is a forming sub-state: always say what close is still needed
        pt.needs_close = _needs_close(tf, pt.neckline, pt.direction is Side.SELL, p.clean_close_buffer_usd)
        pt.note = f"forming (last leg in progress) — needs {pt.needs_close}"
    return out
