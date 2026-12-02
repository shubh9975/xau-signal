"""Tick model and validation (blueprint §4.4: bad ticks never reach candles)."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(slots=True)
class Tick:
    ts: float                 # unix seconds UTC
    mid: float
    bid: float | None = None
    ask: float | None = None
    source: str = ""
    final: bool = False       # closed-bar mode: last tick of a provider bar → close the bar now
    rx: float | None = None   # wall-clock time a polled tick was RECEIVED (its ts sits inside the bar): drives tick age
    poll_end: bool = False    # last tick of one REST poll: the worker publishes the forming candles now

    @property
    def spread(self) -> float | None:
        if self.bid is not None and self.ask is not None:
            return self.ask - self.bid
        return None


class TickValidator:
    """Rejects NaN, non-positive, crossed quotes, out-of-order/future timestamps and spikes.

    A spike is a jump larger than `spike_pct` of price from the last accepted tick.
    If `confirm_n` consecutive ticks agree on the new level (within `agree_pct`),
    the move is real (news, weekend gap) and is accepted.
    """

    def __init__(self, spike_pct: float = 0.012, confirm_n: int = 3, agree_pct: float = 0.002,
                 max_future_s: float = 5.0):
        self.spike_pct = spike_pct
        self.confirm_n = confirm_n
        self.agree_pct = agree_pct
        self.max_future_s = max_future_s
        self.last: Tick | None = None
        self._pending: list[Tick] = []
        self.rejected = 0

    def reset(self) -> None:
        self.last = None
        self._pending.clear()

    def accept(self, t: Tick, now: float) -> bool:
        if not (math.isfinite(t.mid) and t.mid > 0 and math.isfinite(t.ts)):
            return self._reject()
        if t.bid is not None and t.ask is not None and t.ask < t.bid:
            return self._reject()
        if t.ts > now + self.max_future_s:
            return self._reject()
        if self.last is not None and t.ts < self.last.ts - 1.0:
            return self._reject()
        if self.last is not None and abs(t.mid - self.last.mid) / self.last.mid > self.spike_pct:
            if self._pending and abs(t.mid - self._pending[-1].mid) / t.mid > self.agree_pct:
                self._pending.clear()
            self._pending.append(t)
            if len(self._pending) < self.confirm_n:
                return self._reject()
            self._pending.clear()                 # confirmed gap
        else:
            self._pending.clear()
        self.last = t
        return True

    def _reject(self) -> bool:
        self.rejected += 1
        return False
