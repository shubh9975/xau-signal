"""Z18 supply/demand bases (dev notes + screenshots).

Rally-Base-Rally: big green leg-in, 1–3 small base candles, big green leg-out closing above the base
→ demand zone = the base candles' bodies (BUY on the retest).
Drop-Base-Drop: the mirror → supply zone (SELL on the retest).

Only a confluence boost: zones still come from the 3-touch structure (Z1), never from bases alone.
"""
from __future__ import annotations

from .entities import Candle, SDBase, Side, Zone
from .params import DEFAULT_PARAMS, EngineParams


def find_bases(candles: list[Candle], atr: float, side: Side, upto: int | None = None,
               p: EngineParams = DEFAULT_PARAMS) -> list[SDBase]:
    """Bases whose leg-out closed by index `upto` (no look-ahead), oldest first."""
    if atr <= 0:
        return []
    end = len(candles) - 1 if upto is None else min(upto, len(candles) - 1)
    big, small = p.sd_leg_atr * atr, p.sd_base_body_atr * atr
    up = side is Side.BUY
    out: list[SDBase] = []
    for i in range(end):
        leg_in = candles[i]
        if not ((leg_in.is_green if up else leg_in.is_red) and leg_in.body >= big):
            continue
        for k in range(1, p.sd_max_base + 1):
            j = i + k + 1
            if j > end:
                break
            base = candles[i + 1:j]
            if any(b.body > small for b in base):
                break
            top, bottom = max(b.body_top for b in base), min(b.body_bottom for b in base)
            leg_out = candles[j]
            if (leg_out.is_green if up else leg_out.is_red) and leg_out.body >= big and \
                    (leg_out.c > top if up else leg_out.c < bottom):
                out.append(SDBase("RBR" if up else "DBD", side, round(top, 2), round(bottom, 2),
                                  base[0].ts, leg_out.ts))
                break
    return out


def retested_base(candles: list[Candle], atr: float, zone: Zone, side: Side, at_ts: int,
                  p: EngineParams = DEFAULT_PARAMS) -> SDBase | None:
    """The newest base overlapping `zone` that is still intact (no close through its far edge after the
    leg-out) and is being retested at `at_ts`."""
    upto = max((i for i, c in enumerate(candles) if c.ts <= at_ts), default=-1)
    if upto < 0:
        return None
    pad = p.zone_touch_pad_atr * atr
    for b in reversed(find_bases(candles, atr, side, upto, p)):
        if b.leg_out_ts >= at_ts or b.bottom > zone.top + pad or b.top < zone.bottom - pad:
            continue
        after = [c for c in candles[:upto + 1] if b.leg_out_ts < c.ts]
        broken = any(c.c < b.bottom for c in after) if side is Side.BUY else any(c.c > b.top for c in after)
        if not broken:
            return b
    return None
