"""X-setup / Equilibrium (dev notes + 19 Nov screenshots).

Geometry:
- Resistance trendline through two falling swing highs R1 → R2 (R2 < R1).
- Support trendline through two rising swing lows S1 → S2 (S2 > S1). The two lines converge.
- The lines cross at the apex. The horizontal through the apex is the **equilibrium (X) level**.

Rules:
1. Requires 2 supports and 2 resistances on the trendlines.
2. A breakout either way (close beyond a line ± buffer) sets the side: BUY above resistance, SELL below support.
3. Enter only on the pullback to the X level. No pullback before the target → MISSED (skip the trade).
4. SL just beyond the marked swing wick: BUY below S2, SELL above R2 ("recent" anchor); "extreme" uses S1/R1.
   The stop guardrails apply on top: $10 floor, wide-stop note above $15, skip above $17.
5. TP1 = minimum R:R (2R). TP2 = the measured move (triangle height from the X level), at least TP1 + 1R.

Live engine: confluence boost / annotation only (E7 confirmation stays the entry rule).
Backtest: `backtest/pattern_stats.py` simulates the X trades themselves.
No look-ahead: a pivot only counts from the bar where the zigzag could have confirmed it.
"""
from __future__ import annotations

from dataclasses import dataclass

from .entities import Candle, Pivot, Side, TF
from .params import DEFAULT_PARAMS, EngineParams


@dataclass(slots=True)
class XSetup:
    side: Side
    tf: TF
    r1: Pivot
    r2: Pivot
    s1: Pivot
    s2: Pivot
    apex_x: float            # bar index (fractional) where the lines cross
    eq: float                # equilibrium / X level
    height: float            # R1 − S1
    breakout_idx: int
    state: str               # BREAKOUT | RETEST | MISSED | FAILED | SKIPPED
    retest_idx: int = -1
    entry: float = 0.0
    sl: float = 0.0
    tp1: float = 0.0
    tp2: float = 0.0
    note: str = ""

    def ts(self, candles: list[Candle], i: int) -> int:
        return candles[i].ts


def _line(a: Pivot, b: Pivot):
    m = (b.price - a.price) / (b.idx - a.idx)
    return m, (lambda x: a.price + m * (x - a.idx))


def confirm_index(candles: list[Candle], atrs: list[float], pv: Pivot, k: float) -> int:
    """First bar at which the zigzag could know this pivot (price reversed ≥ k×ATR from it)."""
    for j in range(pv.idx + 1, len(candles)):
        d = k * atrs[j]
        if (pv.kind == "H" and candles[j].l <= pv.price - d) or (pv.kind == "L" and candles[j].h >= pv.price + d):
            return j
    return len(candles)


def _stops(side: Side, entry: float, s1: Pivot, s2: Pivot, r1: Pivot, r2: Pivot,
           p: EngineParams) -> tuple[float | None, str]:
    if side is Side.BUY:
        anchor = s2.price if p.x_sl_anchor == "recent" else min(s1.price, s2.price)
        sl = anchor - p.sl_buffer_usd
        risk = entry - sl
    else:
        anchor = r2.price if p.x_sl_anchor == "recent" else max(r1.price, r2.price)
        sl = anchor + p.sl_buffer_usd
        risk = sl - entry
    note = "just beyond the marked swing wick"
    if risk <= 0:
        return None, "stop anchor is on the wrong side of the entry"
    if risk > p.sl_max_usd:
        return None, f"risk ${risk:.2f} exceeds the ${p.sl_max_usd:.0f} cap (R5')"
    if risk < p.sl_min_usd:
        risk, note = p.sl_min_usd, f"widened to the ${p.sl_min_usd:.0f} minimum"
    elif risk > p.sl_warn_usd:
        note = f"wide stop (${risk:.2f})"
    return (entry - risk if side is Side.BUY else entry + risk), note


def detect_x(candles: list[Candle], tf: TF, pivots: list[Pivot], atrs: list[float],
             p: EngineParams = DEFAULT_PARAMS, upto: int | None = None, max_pivots: int = 14) -> list[XSetup]:
    """X setups whose breakout happened by bar `upto` (default: last bar), with retest state resolved
    only from bars ≤ `upto`."""
    n = len(candles)
    end = n - 1 if upto is None else min(upto, n - 1)
    if end < 10 or not pivots:
        return []
    k = p.swing_k_atr
    pv = [x for x in pivots if x.idx <= end][-max_pivots:]
    conf = {id(x): confirm_index(candles, atrs, x, k) for x in pv}
    highs = [x for x in pv if x.kind == "H"]
    lows = [x for x in pv if x.kind == "L"]
    out: list[XSetup] = []
    seen: set[tuple] = set()
    for h1, h2 in zip(highs, highs[1:]):
        if not h2.price < h1.price:
            continue
        for l1, l2 in zip(lows, lows[1:]):
            if not l2.price > l1.price:
                continue
            first, last = min(h1.idx, l1.idx), max(h2.idx, l2.idx)
            if not (l1.idx < h2.idx and h1.idx < l2.idx) or last - first > p.x_max_span_bars:
                continue
            atr = atrs[last]
            mr, res = _line(h1, h2)
            ms, sup = _line(l1, l2)
            if not mr < ms or res(last) - sup(last) <= 0:
                continue
            height = h1.price - l1.price
            if height < p.x_min_height_atr * atr:
                continue
            apex = (sup(0) - res(0)) / (mr - ms)          # res(x) = sup(x)
            if apex <= last or apex - last > p.x_apex_ratio * (last - first):
                continue
            eq = res(apex)
            known = max(conf[id(h1)], conf[id(h2)], conf[id(l1)], conf[id(l2)])
            buf = p.x_break_atr * atr
            b, side = -1, None
            for j in range(max(last + 1, known), min(int(apex) + p.x_post_apex_bars, end) + 1):
                c = candles[j]
                if c.c > max(res(j), eq) + buf:
                    b, side = j, Side.BUY
                    break
                if c.c < min(sup(j), eq) - buf:
                    b, side = j, Side.SELL
                    break
            if side is None:
                continue
            key = (h1.idx, h2.idx, l1.idx, l2.idx)
            if key in seen:
                continue
            seen.add(key)
            x = XSetup(side, tf, h1, h2, l1, l2, apex, round(eq, 2), round(height, 2), b, "BREAKOUT")
            _resolve(x, candles, atrs, p, end)
            out.append(x)
    return out


def _resolve(x: XSetup, candles: list[Candle], atrs: list[float], p: EngineParams, end: int) -> None:
    """Rule 3: wait for the pullback to the X level; skip if price runs to TP1 without one."""
    tol = p.x_retest_tol_atr * atrs[x.breakout_idx]
    buy = x.side is Side.BUY
    limit = x.eq + tol if buy else x.eq - tol
    sl, note = _stops(x.side, limit, x.s1, x.s2, x.r1, x.r2, p)
    if sl is None:
        x.state, x.note = "SKIPPED", note
        return
    risk = abs(limit - sl)
    tp1 = limit + p.min_rr_tp1 * risk if buy else limit - p.min_rr_tp1 * risk
    for j in range(x.breakout_idx + 1, min(x.breakout_idx + p.x_retest_bars, end) + 1):
        c = candles[j]
        if (buy and c.h >= tp1) or (not buy and c.l <= tp1):
            x.state, x.note = "MISSED", "no pullback to the X level before TP1 (rule 3: skip)"
            return
        if (buy and c.l <= limit) or (not buy and c.h >= limit):
            entry = min(c.o, limit) if buy else max(c.o, limit)
            sl, note = _stops(x.side, entry, x.s1, x.s2, x.r1, x.r2, p)
            if sl is None:
                x.state, x.note = "SKIPPED", note
                return
            r = abs(entry - sl)
            x.state, x.retest_idx, x.entry, x.sl = "RETEST", j, round(entry, 2), round(sl, 2)
            x.tp1 = round(entry + p.min_rr_tp1 * r if buy else entry - p.min_rr_tp1 * r, 2)
            mm = x.eq + x.height if buy else x.eq - x.height
            x.tp2 = round(max(mm, x.tp1 + r) if buy else min(mm, x.tp1 - r), 2)
            x.note = note
            return
    if x.breakout_idx + p.x_retest_bars <= end:
        x.state, x.note = "FAILED", "no pullback within the retest window"


def simulate(x: XSetup, candles: list[Candle], max_hold: int) -> tuple[str, float]:
    """Backtest outcome from the retest bar: TP1 first (+min R:R) or SL first (−1R); same-bar = SL
    (conservative). Expiry closes at market."""
    if x.state != "RETEST":
        return x.state, 0.0
    buy = x.side is Side.BUY
    r = abs(x.entry - x.sl)
    for j in range(x.retest_idx, min(x.retest_idx + max_hold, len(candles) - 1) + 1):
        c = candles[j]
        hit_sl = c.l <= x.sl if buy else c.h >= x.sl
        hit_tp = c.h >= x.tp1 if buy else c.l <= x.tp1
        if j == x.retest_idx:
            hit_tp = hit_tp and (c.c >= x.tp1 if buy else c.c <= x.tp1)   # entry bar: only a close counts
        if hit_sl:
            return "SL", -1.0
        if hit_tp:
            return "TP1", abs(x.tp1 - x.entry) / r
    last = candles[min(x.retest_idx + max_hold, len(candles) - 1)].c
    return "EXP", ((last - x.entry) if buy else (x.entry - last)) / r
