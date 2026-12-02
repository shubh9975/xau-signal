"""Ticks → candles for every timeframe, plus resampling and provider reconciliation.

One server-side candle store is the single source of truth for every user.
Closed candles feed the engine (rule C8); the forming candle feeds the chart only.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable

from app.engine.entities import Candle, TF

from .ticks import Tick

BUILD_TFS: tuple[TF, ...] = (TF.M1, TF.M5, TF.M15, TF.M30, TF.H1, TF.H4, TF.D1, TF.W1)
_MONDAY = 4 * 86400            # 1970-01-05 was a Monday: weekly bars open Monday 00:00 UTC


def bar_open(ts: float, tf: TF) -> int:
    s = tf.seconds
    if tf is TF.W1:
        return int((ts - _MONDAY) // s) * s + _MONDAY
    return int(ts // s) * s


def resample(candles: list[Candle], to_tf: TF) -> list[Candle]:
    """Aggregate lower-TF candles (ascending) into `to_tf` bars aligned to UTC."""
    out: list[Candle] = []
    cur: Candle | None = None
    for c in candles:
        b = bar_open(c.ts, to_tf)
        if cur is None or cur.ts != b:
            if cur is not None:
                out.append(cur)
            cur = Candle(b, c.o, c.h, c.l, c.c)
        else:
            cur.h = max(cur.h, c.h)
            cur.l = min(cur.l, c.l)
            cur.c = c.c
    if cur is not None:
        out.append(cur)
    return out


class CandleStore:
    def __init__(self, max_bars: int = 500, tfs: tuple[TF, ...] = BUILD_TFS, deep: dict[TF, int] | None = None,
                 drop: Callable[[int, int], bool] | None = None):
        self.tfs = tfs
        self.drop = drop                       # (bar open, seconds) -> True = never stored (closed-market bars); None = keep all
        deep = deep or {}
        self.closed: dict[TF, deque[Candle]] = {tf: deque(maxlen=max(max_bars, deep.get(tf, 0))) for tf in tfs}
        self.forming: dict[TF, Candle | None] = {tf: None for tf in tfs}
        self.version = 0

    def _dropped(self, ts: int, tf: TF) -> bool:
        return self.drop is not None and self.drop(ts, tf.seconds)

    # ---- bootstrap / reconcile ---------------------------------------
    def seed(self, tf: TF, candles: list[Candle]) -> None:
        dq = self.closed[tf]
        dq.clear()
        for c in sorted(candles, key=lambda x: x.ts):
            if not self._dropped(c.ts, tf):
                dq.append(Candle(c.ts, c.o, c.h, c.l, c.c))
        self.version += 1

    def seed_forming(self, tf: TF, c: Candle | None) -> None:
        """Start the forming bar from the provider's OHLC-so-far (same credit as the history call), so a
        forming H1/H4/D/W bar keeps its true open/high/low instead of restarting at the first tick after launch."""
        if c is None or self.forming[tf] is not None or self._dropped(c.ts, tf):
            return
        if self.closed[tf] and self.closed[tf][-1].ts >= c.ts:
            return
        self.forming[tf] = Candle(c.ts, c.o, c.h, c.l, c.c)
        self.version += 1

    def reconcile(self, tf: TF, truth: list[Candle]) -> int:
        """Overwrite our closed bars with the provider's for matching timestamps."""
        dq = self.closed[tf]
        index = {c.ts: i for i, c in enumerate(dq)}
        fixed = 0
        for t in truth:
            i = index.get(t.ts)
            if i is not None:
                c = dq[i]
                if (c.o, c.h, c.l, c.c) != (t.o, t.h, t.l, t.c):
                    dq[i] = Candle(t.ts, t.o, t.h, t.l, t.c)
                    fixed += 1
        if fixed:
            self.version += 1
        return fixed

    # ---- live --------------------------------------------------------
    def on_tick(self, t: Tick) -> list[TF]:
        closed: list[TF] = []
        for tf in self.tfs:
            b = bar_open(t.ts, tf)
            f = self.forming[tf]
            if f is not None and b < f.ts:
                continue                                    # late tick for an old bar: ignore
            if self._dropped(b, tf):                        # no bar for it; an earlier forming bar is finished
                if f is not None and b > f.ts:
                    self._close(tf, f)
                    self.forming[tf] = None
                    closed.append(tf)
                continue
            if f is None or b != f.ts:
                if f is not None:
                    self._close(tf, f)
                    closed.append(tf)
                last = self.closed[tf][-1] if self.closed[tf] else None
                if last is not None and last.ts == b:       # bar already closed (seeded): extend it
                    self.closed[tf].pop()
                    f = Candle(b, last.o, max(last.h, t.mid), min(last.l, t.mid), t.mid)
                else:
                    f = Candle(b, t.mid, t.mid, t.mid, t.mid)
                self.forming[tf] = f
            else:
                if t.mid > f.h:
                    f.h = t.mid
                if t.mid < f.l:
                    f.l = t.mid
                f.c = t.mid
        return closed

    def close_due(self, now: float) -> list[TF]:
        """Close forming bars whose period has ended even if no tick arrived since."""
        closed: list[TF] = []
        for tf in self.tfs:
            f = self.forming[tf]
            if f is not None and now >= f.ts + tf.seconds:
                self._close(tf, f)
                self.forming[tf] = None
                closed.append(tf)
        return closed

    def _close(self, tf: TF, c: Candle) -> None:
        dq = self.closed[tf]
        if dq and dq[-1].ts >= c.ts:
            if dq[-1].ts == c.ts:
                dq[-1] = c
            return
        dq.append(c)
        self.version += 1

    # ---- read --------------------------------------------------------
    def closed_list(self, tf: TF) -> list[Candle]:
        return list(self.closed[tf])

    def with_forming(self, tf: TF, limit: int) -> list[Candle]:
        out = list(self.closed[tf])[-limit:]
        f = self.forming[tf]
        if f is not None:
            out.append(f)
        return out[-limit:]
