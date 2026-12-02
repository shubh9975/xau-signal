"""Synthetic candle series that reproduce the instructor's chart drawings.

`path_candles` turns a zigzag polyline (like the hand-drawn charts on PDF pp.15–25)
into realistic OHLC candles: each leg is split into bars with small bodies and wicks.
"""
from __future__ import annotations

import random

from app.engine.entities import Candle, TF


def path_candles(points: list[float], bars_per_leg: int = 8, start_ts: int = 1_760_000_000,
                 tf: TF = TF.H4, wick: float = 0.6, seed: int = 7) -> list[Candle]:
    rng = random.Random(seed)
    out: list[Candle] = []
    ts = start_ts
    price = points[0]
    for a, b in zip(points, points[1:]):
        step = (b - a) / bars_per_leg
        for k in range(bars_per_leg):
            o = price
            c = a + step * (k + 1) + rng.uniform(-0.15, 0.15) * abs(step)
            if k == bars_per_leg - 1:
                c = b
            hi = max(o, c) + abs(rng.gauss(0, wick))
            lo = min(o, c) - abs(rng.gauss(0, wick))
            # the turning bar carries the wick exactly to the drawn extreme
            if k == bars_per_leg - 1:
                if b > a:
                    hi = max(hi, b + wick)
                else:
                    lo = min(lo, b - wick)
            out.append(Candle(ts, round(o, 2), round(hi, 2), round(lo, 2), round(c, 2)))
            price = c
            ts += tf.seconds
    return out


def candle_from_pct(lower: float, body: float, upper: float, green: bool, base: float = 100.0) -> Candle:
    """Build a candle from the PDF's wick/body percentages (range = 100 price units)."""
    lo = base
    b0 = lo + lower
    b1 = b0 + body
    hi = b1 + upper
    o, c = (b0, b1) if green else (b1, b0)
    return Candle(0, o, hi, lo, c)


# Reference chart supplied by the user (1H OANDA XAUUSD, numbered touches).
# Each swing = (body level at the turn, wick extreme at the turn), read off the screenshot.
REFERENCE_SWINGS = [
    (4068, 4072),                 # lead-in: price arrives from above (history before the screenshot)
    (4044, 4031),                 # support 1st
    (4066, 4072), (4060, 4055),
    (4140, 4148),                 # resistance 1st: wick = top line 4,147.28
    (4110, 4108),
    (4127, 4137),                 # resistance 2nd: body top = lower line 4,127.24
    (4040, 4033),                 # support 2nd
    (4076, 4082),
    (4038, 4030),                 # support 3rd: long lower wick to ~4,030
    (4079, 4084), (4058, 4054),
    (4125, 4134),                 # resistance 3rd
    (4087, 4084),
    (4127, 4135),                 # resistance 4th
    (4101, 4099),
    (4139, 4150),                 # resistance 5th: wick pokes above the top line
    (4110, 4107),
    (4126, 4130),                 # resistance 6th
    (4022, 4018),                 # support broken with large red closes
    (4031, 4033),                 # retest of broken support from below
]


def reference_chart_candles(bars_per_swing: int = 6, seed: int = 1) -> list[Candle]:
    rng = random.Random(seed)
    out: list[Candle] = []
    ts, price = 1_790_000_000, 4040.0
    for body, wick in REFERENCE_SWINGS:
        for k in range(bars_per_swing):
            o = price
            c = price + (body - price) / (bars_per_swing - k) + rng.uniform(-1.5, 1.5)
            if k == bars_per_swing - 1:
                c = body
            h = max(o, c) + abs(rng.gauss(0, 1.2))
            lo = min(o, c) - abs(rng.gauss(0, 1.2))
            if k == bars_per_swing - 1:
                if wick > body:
                    h = max(h, wick)
                else:
                    lo = min(lo, wick)
            out.append(Candle(ts, round(o, 2), round(h, 2), round(lo, 2), round(c, 2)))
            ts += 3600
            price = c
    return out
