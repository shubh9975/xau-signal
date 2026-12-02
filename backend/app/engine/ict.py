"""ICT context: Fair Value Gaps and Breaks of Structure on every timeframe M5 .. W1 (never M1). CONTEXT / DISPLAY ONLY.

Nothing here creates, changes, scores, filters or counts a signal (live, level, channel, sweep or shadow), and nothing reads it back into
the signal engine. Each timeframe uses only its own CLOSED candles and its own ATR.

  FVG  = 3 candles c1 c2 c3: bullish when c1.high < c3.low (the gap c1.high .. c3.low), bearish when c1.low > c3.high (c3.high .. c1.low).
         The gap must be at least max($0.50, 0.1 x ATR) wide (the sweep detector's noise floor). It is known when c3 closes.
         FILLED once a later closed candle trades through the whole gap; until then OPEN, with the deepest fill so far.
  BOS  = a CLOSED candle closes beyond the most recent confirmed swing high (bullish) / swing low (bearish) by at least the $0.50
         clean-close buffer (a wick is not a break). Swing = the sweep detector's 3-bar fractal with swing height >= 0.5 x ATR.
         Each swing can be broken once.
         Label: the break sequence defines the direction. A break in the SAME direction as the previous one (or the first one) = BOS
         (continuation, kind "bos"); a break AGAINST it = CHoCH (change of character, kind "choch"), after which that direction is current.
"""
from __future__ import annotations

from .entities import Candle, TF
from .params import DEFAULT_PARAMS as P
from .sweeps import DEFAULT_SWEEP, SweepParams, _closed, _pivots

ICT_TFS: tuple[TF, ...] = (TF.W1, TF.D1, TF.H4, TF.H1, TF.M30, TF.M15, TF.M5)
LOOKBACK_BARS = 200             # same "recent range" as the resting pools
FVG_OPEN_PER_SIDE = 3           # per timeframe and direction: the nearest open gaps ...
FVG_FILLED_PER_SIDE = 2         # ... and the most recently filled ones (panel only)
BOS_PER_TF = 3                  # per timeframe: the latest structure breaks (BOS and CHoCH together)
CONTEXT = {"role": "context", "counts": False, "creates_trade": False}


def detect_fvgs(candles: list[Candle], tf: TF, atr: float, now: int, p: SweepParams = DEFAULT_SWEEP) -> list[dict]:
    cs = _closed(candles, tf, now)
    if len(cs) < 3 or atr <= 0:
        return []
    floor, last = p.floor(atr, tf), cs[-1].c
    found: list[dict] = []
    for i in range(max(2, len(cs) - LOOKBACK_BARS), len(cs)):
        a, mid, c = cs[i - 2], cs[i - 1], cs[i]
        if c.l - a.h >= floor:
            bull, bottom, top = True, a.h, c.l
        elif a.l - c.h >= floor:
            bull, bottom, top = False, c.h, a.l
        else:
            continue
        deepest, filled_ts = 0.0, None
        for b in cs[i + 1:]:
            deepest = max(deepest, (top - b.l) if bull else (b.h - bottom))
            if deepest >= top - bottom:
                filled_ts = b.ts
                break
        found.append({
            "id": f"fvg-{'bull' if bull else 'bear'}-{tf.value}-{mid.ts}", "kind": "fvg", "tf": tf.value,
            "direction": "bullish" if bull else "bearish", "top": round(top, 3), "bottom": round(bottom, 3),
            "start_ts": a.ts, "mid_ts": mid.ts, "confirm_ts": c.ts, "status": "open" if filled_ts is None else "filled",
            "filled_ts": filled_ts, "filled_pct": round(100 * min(1.0, max(0.0, deepest) / (top - bottom))),
            "distance": round(0.0 if bottom <= last <= top else (bottom - last if last < bottom else top - last), 2), **CONTEXT,
        })
    out: list[dict] = []
    for direction in ("bullish", "bearish"):
        mine = [g for g in found if g["direction"] == direction]
        out += sorted((g for g in mine if g["status"] == "open"), key=lambda g: abs(g["distance"]))[:FVG_OPEN_PER_SIDE]
        out += sorted((g for g in mine if g["status"] == "filled"), key=lambda g: -g["filled_ts"])[:FVG_FILLED_PER_SIDE]
    return out


def detect_bos(candles: list[Candle], tf: TF, atr: float, now: int, p: SweepParams = DEFAULT_SWEEP,
               buffer_usd: float = P.clean_close_buffer_usd) -> list[dict]:
    cs = _closed(candles, tf, now)
    k = p.pivot_k
    if len(cs) < 2 * k + 3 or atr <= 0:
        return []

    def clear(i: int, high: bool) -> bool:
        win = cs[max(0, i - k):i + k + 1]
        swing = (cs[i].h - min(c.l for c in win)) if high else (max(c.h for c in win) - cs[i].l)
        return swing >= p.min_swing_atr * atr

    found: list[dict] = []
    for high in (True, False):
        swings = [i for i in _pivots(cs, k, high) if clear(i, high)]
        nxt, current = 0, None
        for j, c in enumerate(cs):
            while nxt < len(swings) and swings[nxt] + k < j:          # confirmed (k later bars closed) before this candle: no look-ahead
                current, nxt = swings[nxt], nxt + 1
            if current is None:
                continue
            level = cs[current].h if high else cs[current].l
            if (c.c - level >= buffer_usd) if high else (level - c.c >= buffer_usd):
                found.append({
                    "id": f"bos-{'bull' if high else 'bear'}-{tf.value}-{c.ts}", "kind": "bos", "tf": tf.value,
                    "direction": "bullish" if high else "bearish", "level": round(level, 3), "swing_ts": cs[current].ts,
                    "break_ts": c.ts, "break_close_ts": c.ts + tf.seconds, "close": round(c.c, 3),
                    "age_bars": len(cs) - 1 - j, **CONTEXT,
                })
                current = None                                        # broken once
    found.sort(key=lambda r: r["break_ts"])
    trend = None                                                      # from the whole cached history, not only the listed window
    for r in found:
        if trend is not None and r["direction"] != trend:
            r["kind"] = "choch"
        trend = r["direction"]
    found = [r for r in found if r["age_bars"] < LOOKBACK_BARS]
    return sorted(found, key=lambda r: -r["break_ts"])[:BOS_PER_TF]


def scan_ict(candles_by_tf: dict[TF, list[Candle]], atr_by_tf: dict[TF, float], now: int,
             p: SweepParams = DEFAULT_SWEEP) -> tuple[list[dict], list[dict]]:
    """(FVGs, breaks of structure) on every timeframe, highest first."""
    fvgs: list[dict] = []
    bos: list[dict] = []
    for tf in ICT_TFS:
        cs, atr = candles_by_tf.get(tf) or [], atr_by_tf.get(tf, 0.0)
        fvgs += detect_fvgs(cs, tf, atr, now, p)
        bos += detect_bos(cs, tf, atr, now, p)
    return fvgs, bos
