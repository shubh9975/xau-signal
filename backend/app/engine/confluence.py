"""Blueprint §3.4: deterministic confluence score + optional backtest calibration.

The raw score is a weighted rule-confluence number, NOT a probability. When a
calibration table produced by backtest/calibrate.py is loaded, the displayed
confidence is mapped to the hit rate actually observed; otherwise the snapshot
is flagged `calibrated=false` so the UI can say so.
"""
from __future__ import annotations

import math

import json
from bisect import bisect_left
from pathlib import Path

from .params import DEFAULT_PARAMS, EngineParams
from .entities import Pattern, Side, TradePlan, Trend, Trigger, Zone


def round_level(zone: Zone | None, p: EngineParams = DEFAULT_PARAMS) -> float | None:
    """Z17: the $50 round figure inside the zone (± pad), if any."""
    if zone is None or p.round_step_usd <= 0:
        return None
    lvl = math.ceil((zone.bottom - p.round_pad_usd) / p.round_step_usd) * p.round_step_usd
    return float(lvl) if lvl <= zone.top + p.round_pad_usd else None


def components(trend: Trend, side: Side, zone: Zone | None, trigger: Trigger | None,
               pattern: Pattern | None, plan: TradePlan | None,
               p: EngineParams = DEFAULT_PARAMS, sd_base: bool = False, htf_combo: bool = False,
               hack: bool = False, xset: bool = False, flip: bool = False,
               m5_hns: bool = False, htf_pin: bool = False, low_liq: bool = False) -> dict[str, float]:
    aligned = (trend is Trend.UP and side is Side.BUY) or (trend is Trend.DOWN and side is Side.SELL)
    if aligned:
        s = 1.0
    elif trend is Trend.RANGE:
        s = 0.55
    else:
        s = 0.15                                  # counter-trend: only reachable via a reversal pattern
    z = (zone.strength / 100.0) if zone else 0.0
    t = trigger.quality if trigger else 0.0
    if trigger is not None and trigger.kind == "ENGULFING":
        t *= p.engulf_trigger_weight
    if pattern and pattern.direction is side:
        base = 1.0 if pattern.status == "CONFIRMED" else 0.0   # forming/false = not a setup: no weight
        pt = base if pattern.at_zone else base * 0.6      # P5: pattern at a zone counts fully
    else:
        pt = 0.0
    rr = 0.0
    if plan:                                                 # moderate TP1 distance scores best (R6)
        span = max(1e-9, p.rr_zero_score_at - p.rr_full_score_until)
        rr = max(0.0, min(1.0, (p.rr_zero_score_at - plan.rr_tp1) / span))
    rn = 1.0 if round_level(zone, p) is not None else 0.0
    return {"structure": s, "zone": z, "trigger": t, "pattern": pt, "rr": rr, "round": rn,
            "sd_base": 1.0 if sd_base else 0.0, "htf_combo": 1.0 if htf_combo else 0.0,
            "hack": 1.0 if hack else 0.0, "xset": 1.0 if xset else 0.0,
            "flip": 1.0 if flip else 0.0, "m5_hns": 1.0 if m5_hns else 0.0,
            "htf_pin": 1.0 if htf_pin else 0.0, "low_liq": 1.0 if low_liq else 0.0}


def raw_score(c: dict[str, float], news_level: str | None, p: EngineParams = DEFAULT_PARAMS) -> float:
    total = (c["structure"] * p.w_structure + c["zone"] * p.w_zone + c["trigger"] * p.w_trigger
             + c["pattern"] * p.w_pattern + c["rr"] * p.w_rr + c.get("round", 0.0) * p.w_round
             + c.get("sd_base", 0.0) * p.w_sd_base + c.get("htf_combo", 0.0) * p.w_htf_combo
             + c.get("hack", 0.0) * p.w_hack + c.get("xset", 0.0) * p.w_x
             + c.get("flip", 0.0) * p.w_flip - c.get("m5_hns", 0.0) * p.w_m5_hns_penalty
             + c.get("htf_pin", 0.0) * p.w_htf_pin - c.get("low_liq", 0.0) * p.w_low_liq_penalty)
    if news_level == "HIGH":
        total -= p.news_penalty_high
    elif news_level == "MEDIUM":
        total -= p.news_penalty_medium
    return max(0.0, min(100.0, total))


def bias_score(c: dict[str, float], p: EngineParams = DEFAULT_PARAMS) -> float:
    """Confidence of the directional bias when no trigger has fired yet."""
    w = p.w_structure + p.w_zone + p.w_pattern
    return 100.0 * (c["structure"] * p.w_structure + c["zone"] * p.w_zone + c["pattern"] * p.w_pattern) / w


class Calibrator:
    """Piecewise-linear monotone map raw → observed hit-rate %, from backtest output."""

    def __init__(self, points: list[tuple[float, float]] | None = None):
        self.points = sorted(points) if points else []

    @property
    def active(self) -> bool:
        return len(self.points) >= 2

    BUNDLED = Path(__file__).resolve().parent.parent / "calibration" / "calibration.json"

    @classmethod
    def load(cls, path: str | Path | None) -> "Calibrator":
        """'' → the bundled app/calibration/calibration.json if `make calibrate` produced one; 'off' → disabled."""
        if path == "off":
            return cls()
        if not path:
            path = cls.BUNDLED
            if not path.exists():
                return cls()
        try:
            data = json.loads(Path(path).read_text())
            return cls([(float(a), float(b)) for a, b in data["points"]])
        except (OSError, ValueError, KeyError, TypeError):
            return cls()

    def __call__(self, raw: float) -> float:
        if not self.active:
            return raw
        xs = [x for x, _ in self.points]
        i = bisect_left(xs, raw)
        if i <= 0:
            return self.points[0][1]
        if i >= len(xs):
            return self.points[-1][1]
        (x0, y0), (x1, y1) = self.points[i - 1], self.points[i]
        return y0 + (y1 - y0) * (raw - x0) / max(x1 - x0, 1e-9)
