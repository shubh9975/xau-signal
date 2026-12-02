"""v5.25.4 M1 liquidity-sweep SIGNALS: SHADOW ONLY (paper-logged, never COUNTS, never the 1/day slot).

A confirmed M1 sweep that sits at a 1h 3-touch zone or a marked level (the swept level inside the band, the zone role agreeing
with the sweep: bearish -> resistance, bullish -> support) becomes ONE paper signal:

  entry = the CLOSE of the sweep's confirming M1 candle (closed candles only, never a forming bar)
  SL    = the ZONE's structural stop, NOT the sweep's extreme: `build_plan` takes its stop from the candle it is given, so it is
          handed the confirm candle with its far wick set to the zone's far edge (buy: zone bottom, sell: zone top); the
          locked $10-$17 band, the clamp and Option A (a clamped stop is shadow, never COUNTS) are `build_plan`'s own rules
  TP    = the next opposing zone (build_plan); structural RR >= 2 is required, a weaker setup is not built at all

`counts` is always False and `shadow_only` is True (`gate_for_ingest` then only adds the staleness / news-embargo reason). M5+ sweeps
never come through here: they stay context only. No pin / momentum signal is built on M1.
"""
from __future__ import annotations

import logging

from .entities import Candle, Side, TF, Trigger, Zone, ZoneRole, ZoneState
from .level_signals import _lvl_params, clamp_shadow_note, marked_zone, risk_meta
from .params import DEFAULT_PARAMS, EngineParams
from .risk import build_plan

log = logging.getLogger("sweep_signals")

ZONE_PAD_ATR = 0.15            # same pad as the sweep's own zone confluence (x ATR of M1)


def _levels(zones: list[Zone], marked: list[dict]) -> list[tuple[Zone, str]]:
    """1h 3-touch zones + marked levels: the only places an M1 sweep may become a signal."""
    out: list[tuple[Zone, str]] = [(z, "ZONE") for z in zones
                                   if z.tf is TF.H1 and z.state is not ZoneState.RETIRED and len(z.touches) >= 3]
    for m in marked:
        try:
            tf = TF(str(m.get("tf") or "H1"))
        except ValueError:
            log.warning("marked level %r has an unknown timeframe %r: treated as H1", m.get("price"), m.get("tf"))
            tf = TF.H1
        price = float(m.get("price", m.get("top", 0.0)) or 0.0)
        if price > 0:
            out.append((marked_zone(price, tf), "MARKED"))
    return out


def _zone_anchored(side: Side, c: Candle, zone: Zone) -> Candle | None:
    """The confirm candle seen through the zone: entry stays its close; the far wick is the zone's far edge. None when the close
    is not on the zone's inside of that edge (a stop that would sit on the wrong side of the entry)."""
    if side is Side.BUY:
        return Candle(c.ts, c.o, max(c.h, c.c), zone.bottom, c.c) if c.c > zone.bottom else None
    return Candle(c.ts, c.o, zone.top, min(c.l, c.c), c.c) if c.c < zone.top else None


def build_sweep_signals(sweeps: list[dict], candles_m1: list[Candle], zones: list[Zone], marked: list[dict], atr_m1: float,
                        now: int, p: EngineParams = DEFAULT_PARAMS, cache_age_s: float | None = None) -> list[dict]:
    if atr_m1 <= 0 or not candles_m1:
        return []
    by_ts = {c.ts: c for c in candles_m1}
    targets = [z for z in zones if z.state is not ZoneState.RETIRED]
    levels = _levels(zones, marked)
    pad, p_lvl = ZONE_PAD_ATR * atr_m1, _lvl_params(p)
    found: dict[tuple, dict] = {}
    for sw in sweeps:
        if sw.get("tf") != TF.M1.value or sw.get("status", "active") != "active":
            continue
        c = by_ts.get(sw["confirm_ts"])
        if c is None or c.ts + TF.M1.seconds > now:                 # closed candle only
            continue
        side = Side.SELL if sw["bias"] == "SELL" else Side.BUY
        want = ZoneRole.RESISTANCE if side is Side.SELL else ZoneRole.SUPPORT
        hit = next(((z, src) for z, src in levels
                    if (src == "MARKED" or z.role is want) and z.bottom - pad <= sw["level"] <= z.top + pad), None)
        if hit is None:
            continue
        zone, source = hit
        anchor = _zone_anchored(side, c, zone)
        if anchor is None:
            continue
        trig = Trigger(kind="SWEEP", tf=TF.M1, side=side, candle=anchor, idx=0, read=None, quality=1.0)   # type: ignore[arg-type]
        plan, why = build_plan(side, trig, zone, targets, atr_m1, p=p_lvl)
        if plan is None or plan.rr_warning:                           # structural RR >= 2 is REQUIRED: no weaker setup is built
            log.debug("m1 sweep %s not built: %s", sw["id"], why or (plan.rr_warning if plan else None))
            continue
        clamp_note = clamp_shadow_note(plan, p)                      # Option A, the same helper the scan + live ladder use
        sig = {
            "id": f"{side.value}-M1-{c.ts}", "side": side.value, "source": source, "zone_id": zone.id,
            "zone_top": round(zone.top, 3), "zone_bottom": round(zone.bottom, 3), "zone_tf": zone.tf.value, "tf": "M1",
            "ts": c.ts, "close_ts": c.ts + TF.M1.seconds, "o": c.o, "h": c.h, "l": c.l, "c": c.c, "kind": "SWEEP", "strength": 0,
            "entry": plan.entry, "sl": plan.sl, "tp1": plan.tp1, "tp2": plan.tp2, "rr1": plan.rr_tp1, "rr2": plan.rr_tp2,
            "note": f"zone-anchored stop; {plan.sl_note}", "counts": False, "tradeable": clamp_note is None,
            "blocked": clamp_note, "trigger_type": "sweep", "shadow_only": True, "daily_cap": p.max_trades_per_day,
            "sweep_context": {"id": sw["id"], "level": sw["level"], "type": sw["type"]},
            "m1_cache_age_s": None if cache_age_s is None else round(cache_age_s, 1),
            **risk_meta(plan, side.value),
        }
        if clamp_note:                                               # shadow with the badge saying why
            sig.update({"extra": True, "rr_warning": clamp_note, "class": "extra"})
        else:
            sig.update({"extra": False, "rr_warning": None, "class": "shadow"})   # tradeable=True, counts=False -> shadow book
        key = (zone.id if source == "ZONE" else round(zone.top, 3), side.value, sig["close_ts"] // 3600)
        if key not in found or sig["close_ts"] < found[key]["close_ts"]:   # one per level + side + UTC hour: the earliest close
            found[key] = sig
    return sorted(found.values(), key=lambda s: s["close_ts"])
