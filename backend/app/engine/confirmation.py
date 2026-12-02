"""Candle confirmation at a 3-touch zone (rules E7, E2', E8; 20 Nov 2026 trigger rules).

BUY at support (SELL at resistance is the exact mirror). Only CLOSED candles are ever evaluated (C8).
A trigger candle must:
  1. be one of the TWO valid trigger shapes (`trigger_shape`):
       WICK_70_30 (legacy name, kept for stored rows): the canonical PIN (engine/pin.py, v5.25.7 F4): lower (buyer) wick >= 50% of the range,
                   >= 2x the upper wick, body <= 35%, green OR red body (it used to be a 70% wick);
       MOMENTUM  : full-bodied GREEN candle (body >= 70% of the range) that closes near its high
                   (upper wick <= momentum_max_far_wick_pct of the range).
     Engulfing is NOT a separate trigger: an engulfing candle counts only if it is itself one of the two shapes.
  2. close STRICTLY above the zone: close >= zone top + pip buffer, and most of its body above the top (clean close);
  3. be at the zone: it, or a candle up to `rejection_max_gap` bars before it, reached the zone (+pad) from above,
     and nothing closed through the zone in between.
The mode's entry additionally needs such a candle on BOTH 5m and 15m (strategy_engine._mtf_confirm).
E8 (lenient): the next-higher timeframe candle(s) that closed after the execution candle
must not close back inside the zone. Not-yet-closed = pending, which passes.
"""
from __future__ import annotations

from .candle_score import score
from .params import DEFAULT_PARAMS, EngineParams
from .entities import Candle, Side, TF, Trigger, Zone
from .pin import pin_wick_pct


def trigger_shape(c: Candle, side: Side, p: EngineParams = DEFAULT_PARAMS) -> tuple[str, float] | None:
    """('WICK_70_30' | 'MOMENTUM', defending-wick %) if `c` has one of the two valid trigger shapes, else None.
    Shape only: the close-beyond-the-zone / neckline test is separate."""
    rng = c.h - c.l
    if rng <= 0:
        return None
    if side is Side.BUY:
        wick, far, colour = (c.body_bottom - c.l) / rng * 100.0, (c.h - c.body_top) / rng * 100.0, c.is_green
    else:
        wick, far, colour = (c.h - c.body_top) / rng * 100.0, (c.body_bottom - c.l) / rng * 100.0, c.is_red
    pin = pin_wick_pct(c, side, p.rejection_min_wick_pct / 100.0)       # F4: the one canonical pin (50% wick, 2x, body <= 35%)
    if pin is not None:
        return "WICK_70_30", pin
    body = (c.body_top - c.body_bottom) / rng * 100.0
    if colour and body >= p.full_candle_body_pct and far <= p.momentum_max_far_wick_pct:
        return "MOMENTUM", round(wick, 1)
    return None


def clean_close(c: Candle, zone: Zone, side: Side, p: EngineParams = DEFAULT_PARAMS) -> bool:
    body = c.body_top - c.body_bottom
    if body <= 0:
        return False
    if side is Side.BUY:
        if c.c < zone.top + p.clean_close_buffer_usd:
            return False
        outside = c.body_top - max(c.body_bottom, zone.top)
    else:
        if c.c > zone.bottom - p.clean_close_buffer_usd:
            return False
        outside = min(c.body_top, zone.bottom) - c.body_bottom
    return outside / body >= p.clean_close_body_frac


def rejection_wick(c: Candle, zone: Zone, side: Side, pad: float,
                   p: EngineParams = DEFAULT_PARAMS) -> float | None:
    """Return the rejecting wick % if `c` is a canonical pin (50% wick, 2x, body <= 35%) at the zone (watch state), else None."""
    rng = c.h - c.l
    if rng <= 0:
        return None
    if side is Side.BUY:
        reached = c.l <= zone.top + pad
        held = c.c >= zone.bottom                     # did not close through the zone
        from_right_side = c.o >= zone.bottom          # tested the zone from ABOVE (it is support)
        wick = (c.body_bottom - c.l) / rng * 100.0
    else:
        reached = c.h >= zone.bottom - pad
        held = c.c <= zone.top
        from_right_side = c.o <= zone.top             # tested the zone from BELOW (it is resistance)
        wick = (c.h - c.body_top) / rng * 100.0
    if not (reached and held and from_right_side):
        return None
    return pin_wick_pct(c, side, p.rejection_min_wick_pct / 100.0)             # F4: the canonical pin, else None


def _reached(c: Candle, zone: Zone, side: Side, pad: float) -> bool:
    return c.l <= zone.top + pad if side is Side.BUY else c.h >= zone.bottom - pad


def _from_right_side(c: Candle, zone: Zone, side: Side) -> bool:
    return c.o >= zone.bottom if side is Side.BUY else c.o <= zone.top


def _closed_through(c: Candle, zone: Zone, side: Side) -> bool:
    return c.c < zone.bottom if side is Side.BUY else c.c > zone.top


def find_confirmations(candles: list[Candle], tf: TF, zone: Zone, side: Side, atr: float,
                       p: EngineParams = DEFAULT_PARAMS) -> list[Trigger]:
    """All valid trigger candles (shape + strict close beyond + at the zone) within the lookback, oldest first."""
    n = len(candles)
    if n < 3:
        return []
    pad = p.zone_touch_pad_atr * atr
    out: list[Trigger] = []
    for i in range(max(1, n - p.trigger_lookback_bars), n):
        c = candles[i]
        if not clean_close(c, zone, side, p):
            continue
        shape = trigger_shape(c, side, p)
        if shape is None:
            continue
        touch = None                                  # at the zone: this candle or one just before it tagged it
        for j in range(i, max(-1, i - 1 - p.rejection_max_gap), -1):
            r = candles[j]
            if j < i and _closed_through(r, zone, side):
                break
            if _reached(r, zone, side, pad) and _from_right_side(r, zone, side):
                touch = j
                break
        if touch is None:
            continue
        rd = score(c, p)
        own = rd.buy_pct if side is Side.BUY else rd.sell_pct
        conf_q = max(0.0, min(1.0, (own - 50.0) / 50.0))
        kind, w = shape
        if kind == "WICK_70_30":
            strong = w >= p.rejection_strong_wick_pct
            q = 0.55 + (0.15 if strong else 0.0) + 0.30 * conf_q
            out.append(Trigger("REJECTION_CLOSE", tf, side, c, i, rd, round(min(q, 1.0), 3),
                               rejection=candles[touch], rejection_idx=touch, wick_pct=w, strong_wick=strong))
        else:
            q = 0.60 + 0.30 * conf_q
            out.append(Trigger("FULL_CANDLE", tf, side, c, i, rd, round(min(q, 1.0), 3),
                               rejection=candles[touch], rejection_idx=touch, wick_pct=w, strong_wick=False))
    return out


def rejection_seen(candles: list[Candle], zone: Zone, side: Side, atr: float,
                   p: EngineParams = DEFAULT_PARAMS) -> tuple[Candle, float] | None:
    """E2': a rejection candle printed within the last `rejection_max_gap` bars and nothing
    has closed through the zone since. The setup waits for the clean close."""
    n = len(candles)
    pad = p.zone_touch_pad_atr * atr
    for j in range(n - 1, max(-1, n - 1 - p.rejection_max_gap), -1):
        r = candles[j]
        w = rejection_wick(r, zone, side, pad, p)
        if w is not None:
            if any(_closed_through(candles[k], zone, side) for k in range(j + 1, n)):
                return None
            return r, w
    return None


def cross_tf_check(cross: list[Candle], cross_tf: TF, zone: Zone, side: Side,
                   exec_close_ts: int) -> dict:
    """E8 lenient: higher-TF candles that closed after the execution candle closed must not
    close back inside the zone (or through it)."""
    # only CLOSED candles reach the engine; keep those that closed at/after the execution close
    closed_after = [c for c in cross if c.ts + cross_tf.seconds >= exec_close_ts]
    for c in closed_after:
        back_inside = c.c <= zone.top if side is Side.BUY else c.c >= zone.bottom
        if back_inside:
            return {"tf": cross_tf.value, "ok": False, "checked": True,
                    "note": f"{cross_tf.value} closed back inside the zone"}
    if not closed_after:
        return {"tf": cross_tf.value, "ok": True, "checked": False,
                "note": f"{cross_tf.value} candle still forming"}
    return {"tf": cross_tf.value, "ok": True, "checked": True,
            "note": f"{cross_tf.value} held beyond the zone"}


def closed_back_inside(c: Candle, zone: Zone, side: Side) -> bool:
    return c.c <= zone.top if side is Side.BUY else c.c >= zone.bottom
