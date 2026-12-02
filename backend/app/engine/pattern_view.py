"""v5.25.6 `patterns_by_tf`: every detected FORMING / CONFIRMED chart pattern on M5..D1, ready for the UI (display only).

Nothing here creates, changes or filters a signal. `gating_active` is true only for a CONFIRMED pattern that is RIGHT NOW the reason an
opposing setup was demoted to shadow: a live-ladder read carrying its `pattern_ref`, or a scan signal carrying it that closed within the
confirmed-hold window (4 h). The neckline definition is the detector's own (the lowest low / highest high between the peaks)."""
from __future__ import annotations

from .entities import Pattern, TF, Zone, ZoneState
from .level_signals import CONFIRMED_HOLD_S, PATTERN_NECK_BAND_USD, _PATTERN_NAME

# The timeframes the engine runs pattern detection on (strategy_engine._tf_patterns reads this, lowest first); no W1 detection exists.
PATTERN_TFS: tuple[TF, ...] = (TF.D1, TF.H4, TF.H1, TF.M30, TF.M15, TF.M5)


def pattern_key(type_: str, tf: str, neckline: float) -> tuple[str, str, float]:
    return (type_, tf, round(float(neckline), 2))


def _near_zone(neck: float, zones: list[Zone]) -> dict | None:
    """The nearest live 3-touch zone whose band is within the gate's $30 of the neckline (None when there is none)."""
    best: tuple[float, Zone] | None = None
    for z in zones:
        if z.state is ZoneState.RETIRED or len(z.touches) < 3:
            continue
        gap = 0.0 if z.bottom <= neck <= z.top else min(abs(neck - z.top), abs(neck - z.bottom))
        if gap <= PATTERN_NECK_BAND_USD and (best is None or gap < best[0]):
            best = (gap, z)
    if best is None:
        return None
    gap, z = best
    return {"id": z.id, "tf": z.tf.value, "role": z.role.value, "bottom": round(z.bottom, 3), "top": round(z.top, 3),
            "distance": round(gap, 2)}


def invalidation_level(pt: Pattern) -> float | None:
    """The detector's own invalidation level (patterns.double / head_shoulders): a CLOSE beyond it before the neckline breaks makes the
    pattern FALSE. Double top / bottom = the outer peak; head & shoulders = the head. Display only."""
    if "head" in pt.key_prices:
        return pt.key_prices["head"]
    vals = list(pt.key_prices.values())
    return None if not vals else max(vals) if pt.direction.value == "SELL" else min(vals)


def build_potential_rows(patterns: list[Pattern], atr_by_tf: dict[str, float] | None = None) -> dict[str, list[dict]]:
    """Early radar rows for the detector's POTENTIAL stage (`patterns.potential`: last leg still in progress), M5..D1. DISPLAY ONLY:
    kept apart from `patterns_by_tf`, never a gate source, a heads-up or a signal. The neckline is the potential stage's own value."""
    out: dict[str, list[dict]] = {tf.value: [] for tf in PATTERN_TFS}
    for pt in patterns:
        if pt.status != "POTENTIAL" or pt.type not in _PATTERN_NAME or pt.tf.value not in out:
            continue
        inv = invalidation_level(pt)
        out[pt.tf.value].append({
            "tf": pt.tf.value, "type": pt.type, "name": _PATTERN_NAME[pt.type],
            "bias": "BEARISH" if pt.direction.value == "SELL" else "BULLISH", "status": "POTENTIAL",
            "neckline": round(pt.neckline, 2), "invalidation": None if inv is None else round(inv, 2),
            "atr": round((atr_by_tf or {}).get(pt.tf.value, 0.0), 2), "extremes": {k: round(v, 2) for k, v in pt.key_prices.items()},
            "needs_close": pt.needs_close, "swing_ts": list(pt.pivot_ts), "break_ts": pt.break_ts,   # bar times for the UI (v5.25.9)
        })
    return out


def build_patterns_by_tf(patterns: list[Pattern], price: float, zones: list[Zone], level_signals: list[dict],
                         live: list[dict], now: float,
                         atr_by_tf: dict[str, float] | None = None) -> dict[str, list[dict]]:
    gating: dict[tuple, int] = {}
    for s in live or ():
        ref = s.get("pattern_ref")
        if ref:
            k = pattern_key(ref["type"], ref["tf"], ref["neckline"])
            gating[k] = gating.get(k, 0) + 1
    for s in level_signals or ():
        ref = s.get("pattern_ref")
        if ref and now - s.get("close_ts", 0) <= CONFIRMED_HOLD_S:
            k = pattern_key(ref["type"], ref["tf"], ref["neckline"])
            gating[k] = gating.get(k, 0) + 1
    out: dict[str, list[dict]] = {tf.value: [] for tf in PATTERN_TFS}
    for pt in patterns:
        if pt.status not in ("FORMING", "CONFIRMED") or pt.type not in _PATTERN_NAME or pt.tf.value not in out:
            continue
        n = gating.get(pattern_key(pt.type, pt.tf.value, pt.neckline), 0) if pt.status == "CONFIRMED" else 0
        out[pt.tf.value].append({
            "tf": pt.tf.value, "type": pt.type, "name": _PATTERN_NAME[pt.type],
            "bias": "BEARISH" if pt.direction.value == "SELL" else "BULLISH", "status": pt.status,
            "neckline": round(pt.neckline, 2), "atr": round((atr_by_tf or {}).get(pt.tf.value, 0.0), 2),
            "invalidation": None if invalidation_level(pt) is None else round(invalidation_level(pt), 2), "extremes": {k: round(v, 2) for k, v in pt.key_prices.items()},
            "distance_to_neckline": round(price - pt.neckline, 2),          # signed: > 0 = price above the neckline
            "near_zone": _near_zone(pt.neckline, zones), "gating_active": n > 0, "gating_signals": n,
            "needs_close": pt.needs_close, "at_neckline": pt.at_neckline, "break_ts": pt.break_ts, "note": pt.note,
            "swing_ts": list(pt.pivot_ts),                                  # bar times of the swings (v5.25.9, display only)
        })
    for rows in out.values():                                               # CONFIRMED first, then nearest to price
        rows.sort(key=lambda r: (r["status"] != "CONFIRMED", abs(r["distance_to_neckline"])))
    return out
