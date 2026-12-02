"""Early radar pattern list, M5 .. W1 (v5.25.8, approved). DISPLAY ONLY: nothing here is read back by the engine; never a gate source,
a heads-up, a signal, a score or a COUNTS slot. W1 exists only here.

It calls the detector's own checks (`patterns.candidates` / `potential` / `detect`) and changes none of them. What differs from the other
pattern views is only HOW MANY qualifying results are listed:

* FORMING: every swing combination `candidates()` rates FORMING (`detect()` keeps one per kind and drops a double top / bottom whenever a
  live head & shoulders exists).
* POTENTIAL (last leg still in progress): `potential()` on all swings, plus `potential()` on the last two swings only, which is its own
  double top / bottom check that it otherwise skips when it returns a head & shoulders. A kind already forming on that timeframe is not hidden.
* TESTING (a scenario watch, not a detector result): live price within `TEST_BAND_ATR` x ATR of the nearest (in price) confirmed swing high
  with a swing low at least `pattern_neck_depth_atr` (1.0) x ATR below it in between, while the second high is not confirmed yet (the last
  confirmed swing is that low side). Mirrored for bottoms.
* CONFIRMED: W1 only (no other panel shows W1 chart patterns)."""
from __future__ import annotations

from .entities import Candle, Pattern, Pivot, Side, TF
from .level_signals import _PATTERN_NAME
from .params import DEFAULT_PARAMS, EngineParams
from .pattern_view import PATTERN_TFS, invalidation_level
from .patterns import MAX_AGE_BARS, _needs_close, candidates, detect, potential, trough_neck

RADAR_TFS: tuple[TF, ...] = (TF.W1, *PATTERN_TFS)
TEST_BAND_ATR = 0.5
_STAGE_ORDER = {"TESTING": 0, "FORMING": 1, "POTENTIAL": 2, "CONFIRMED": 3}


def _row(pt: Pattern, stage: str, atr: float) -> dict:
    inv = invalidation_level(pt)
    return {"tf": pt.tf.value, "type": pt.type, "name": _PATTERN_NAME[pt.type],
            "bias": "BEARISH" if pt.direction is Side.SELL else "BULLISH", "stage": stage, "neckline": round(pt.neckline, 2),
            "invalidation": None if inv is None else round(inv, 2), "atr": round(atr, 2),
            "extremes": {k: round(v, 2) for k, v in pt.key_prices.items()}, "swing_ts": list(pt.pivot_ts), "break_ts": pt.break_ts, "needs_close": pt.needs_close}


def testing_watch(candles: list[Candle], tf: TF, pivots: list[Pivot], atr: float, price: float, bearish: bool,
                  p: EngineParams = DEFAULT_PARAMS) -> Pattern | None:
    """Price is testing a prior confirmed swing high (`bearish`) / low as a possible second peak / bottom. At most one per direction."""
    if atr <= 0 or price <= 0 or len(pivots) < 2:
        return None
    kind, other = ("H", "L") if bearish else ("L", "H")
    sign = 1.0 if bearish else -1.0                                   # sign * value: larger = further beyond the tested level
    last = pivots[-1]
    after = candles[last.idx + 1:]
    if last.kind != other or not after:                               # the second extreme is already confirmed: not a "testing" case
        return None
    band, n = TEST_BAND_ATR * atr, len(candles)
    best: tuple | None = None
    for pv in pivots[:-1]:
        if pv.kind != kind or n - 1 - pv.idx > MAX_AGE_BARS or abs(price - pv.price) > band:
            continue
        between = range(pv.idx + 1, last.idx + 1)
        if not between:
            continue
        trough = min(between, key=lambda i: sign * (candles[i].l if bearish else candles[i].h))
        extreme = candles[trough].l if bearish else candles[trough].h
        if sign * (pv.price - extreme) < p.pattern_neck_depth_atr * atr:
            continue
        if any(sign * (c.c - pv.price) > band for c in candles[pv.idx + 1:]):
            continue                                                  # price already closed clean through that level: not a retest of it
        neck = trough_neck(candles, Pivot(trough, candles[trough].ts, other, extreme, extreme), bearish)
        if sign * (price - neck) <= 0:
            continue
        key = (abs(price - pv.price), -pv.idx)
        if best is None or key < best[0]:
            best = (key, pv, neck)
    if best is None:
        return None
    _, pv, neck = best
    # the live price counts too: the bar that is testing the level is usually still forming, so it is not among the closed bars
    second = max(price, *(c.h for c in after)) if bearish else min(price, *(c.l for c in after))
    keys = {"top1": pv.price, "top2": second} if bearish else {"bottom1": pv.price, "bottom2": second}
    pt = Pattern("DOUBLE_TOP" if bearish else "DOUBLE_BOTTOM", tf, Side.SELL if bearish else Side.BUY, "TESTING", keys,
                 [pv.ts, after[-1].ts], round(neck, 3))
    pt.needs_close = _needs_close(tf, neck, bearish, p.clean_close_buffer_usd)
    return pt


def timeframe_rows(candles: list[Candle], tf: TF, pivots: list[Pivot], atr: float, price: float,
                   p: EngineParams = DEFAULT_PARAMS) -> list[dict]:
    """Every radar row of one timeframe (see the module docstring), testing first."""
    found: dict[tuple, dict] = {}                                     # (type, swing times) -> row: the same swings are listed once

    def add(pt: Pattern, stage: str) -> None:
        if pt.type in _PATTERN_NAME:
            found.setdefault((pt.type, tuple(pt.pivot_ts)), _row(pt, stage, atr))

    for _, _, pt, _ in candidates(candles, tf, pivots, atr, p):
        if pt is not None and pt.status == "FORMING":
            add(pt, "FORMING")
    if tf is TF.W1:
        for pt in detect(candles, tf, pivots, atr, [], p):
            if pt.status == "CONFIRMED":
                add(pt, "CONFIRMED")
    for pv in (pivots, pivots[-2:]):
        for pt in potential(candles, tf, pv, atr, [], p):
            add(pt, "POTENTIAL")
    rows = list(found.values())
    for bearish in (True, False):
        pt = testing_watch(candles, tf, pivots, atr, price, bearish, p)
        if pt is None:
            continue
        peak1 = pt.pivot_ts[0]
        if any(r["type"] == pt.type and r["stage"] != "POTENTIAL" and peak1 in r["swing_ts"] for r in rows):
            continue                                                  # those swings already are a forming (or W1 broken) pattern
        rows = [r for r in rows if not (r["type"] == pt.type and r["stage"] == "POTENTIAL" and r["swing_ts"][0] == peak1)]
        row = _row(pt, "TESTING", atr)
        row["peak_zone"] = sorted(round(v, 2) for v in pt.key_prices.values())
        rows.append(row)
    rows.sort(key=lambda r: (_STAGE_ORDER[r["stage"]], abs(price - r["neckline"])))
    return rows


def build_radar_patterns(by_tf: dict[TF, tuple[list[Candle], list[Pivot], float]], price: float,
                         p: EngineParams = DEFAULT_PARAMS) -> dict[str, list[dict]]:
    """`by_tf`: timeframe -> (closed candles, structure swings, ATR). One list per radar timeframe, W1 .. M5."""
    return {tf.value: (timeframe_rows(*by_tf[tf][:1], tf, *by_tf[tf][1:], price, p) if tf in by_tf else []) for tf in RADAR_TFS}
