"""Deterministic bars at the SERVER's history depth (the live "history ready" counts) for the engine speed tests. A seeded, mean-reverting
random walk with each timeframe's rough XAU bar size: not market data, but it has the many old swings and equal highs / lows that make
history-scaling costs visible. Self-contained, so it runs on a fresh clone."""
import random

from app.engine.entities import Candle, TF

DEPTH = {TF.M5: 500, TF.M15: 500, TF.M30: 500, TF.H1: 4999, TF.H4: 3000, TF.D1: 1500, TF.W1: 600}
SIZE = {TF.M1: 1.2, TF.M5: 2.5, TF.M15: 5.0, TF.M30: 8.0, TF.H1: 11.0, TF.H4: 20.0, TF.D1: 55.0, TF.W1: 110.0}
END = 1_795_000_000 // 604800 * 604800
MID = 3600.0


def walk(tf: TF, n: int, seed: int = 1) -> list[Candle]:
    rng, size, out, px = random.Random(f"{seed}:{tf.value}"), SIZE[tf], [], MID
    for i in range(n):
        o = px
        c = o + rng.gauss(0, size * 0.6) - (o - MID) * 0.02
        h = max(o, c) + abs(rng.gauss(0, size * 0.35))
        lo = min(o, c) - abs(rng.gauss(0, size * 0.35))
        out.append(Candle(END - (n - i) * tf.seconds, round(o, 2), round(h, 2), round(lo, 2), round(c, 2)))
        px = c
    return out


def server_depth(seed: int = 1) -> dict[TF, list[Candle]]:
    return {tf: walk(tf, n, seed) for tf, n in DEPTH.items()}
