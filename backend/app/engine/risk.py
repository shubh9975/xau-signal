"""Rules R1–R6: stop-loss, targets, risk:reward.

R1': stop goes JUST BEYOND THE REJECTION CANDLE'S WICK (+ spread + 5-pip buffer),
    not beyond the whole higher-TF zone, so wide zones (e.g. a $20 1H zone) stay tradable.
    * closer than $10 → widened to $10 (R5 floor: the p.31 lesson, stops inside the noise get wicked)
    * $15–$17 → allowed, flagged as a wide stop
    * more than $17 → the trade is SKIPPED, never squeezed (hard cap)
"""
from __future__ import annotations

from .params import DEFAULT_PARAMS, EngineParams
from .entities import Side, TradePlan, Trigger, Zone


def build_plan(side: Side, trigger: Trigger, zone: Zone, target_zones: list[Zone],
               atr_trigger: float, spread: float | None = None,
               p: EngineParams = DEFAULT_PARAMS) -> tuple[TradePlan | None, str | None]:
    spread = p.spread_usd if spread is None else spread
    entry = trigger.candle.c
    buf = spread + p.sl_buffer_usd
    anchor = trigger.rejection or trigger.candle
    if side is Side.BUY:
        wick = min(anchor.l, trigger.candle.l)
        structural = wick - buf
        dist = entry - structural
    else:
        wick = max(anchor.h, trigger.candle.h)
        structural = wick + buf
        dist = structural - entry

    note = "just beyond the rejection wick"
    structural_usd, clamped = round(dist, 2), False
    if dist > p.sl_max_usd:
        if p.sl_over_cap != "clamp":
            return None, (f"Stop beyond the rejection wick needs ${dist:.2f}, above the "
                          f"${p.sl_max_usd:.0f} maximum. Trade skipped.")
        dist, clamped = p.sl_max_usd, True
        note = f"clamped to the ${p.sl_max_usd:.0f} maximum stop (wick needs ${structural_usd:.2f})"
    elif dist < p.sl_min_usd:
        dist, clamped = p.sl_min_usd, True
        note = f"widened to the ${p.sl_min_usd:.0f} minimum stop"
    elif dist > p.sl_warn_usd:
        note = f"wide stop: ${dist:.2f} (above ${p.sl_warn_usd:.0f}, within the ${p.sl_max_usd:.0f} limit)"
    sl = entry - dist if side is Side.BUY else entry + dist
    risk = dist

    # R3: TP1 = near edge of the NEXT opposing zone in price order, TP2 = the one after it. No zone is ever
    # skipped (if the next zone is too close for R:R 2, the trade is skipped, not the zone). The same level
    # marked on two timeframes (edges within $1) counts once.
    if side is Side.BUY:
        cands = sorted((z for z in target_zones if z.bottom > entry and z is not zone), key=lambda z: z.bottom)
        levels = []
        for z in cands:
            lvl = z.bottom - spread
            if not levels or lvl - levels[-1] > 1.0:
                levels.append(lvl)
    else:
        cands = sorted((z for z in target_zones if z.top < entry and z is not zone), key=lambda z: -z.top)
        levels = []
        for z in cands:
            lvl = z.top + spread
            if not levels or levels[-1] - lvl > 1.0:
                levels.append(lvl)

    sign = 1 if side is Side.BUY else -1
    projected = False
    if levels:
        tp1 = levels[0]
        tp2 = levels[1] if len(levels) > 1 else None
    else:
        tp1, tp2, projected = entry + sign * p.projected_tp1_r * risk, None, True
    if tp2 is None:
        tp2 = entry + sign * max(p.projected_tp2_r * risk, abs(tp1 - entry) + risk)
        projected = True
    # R6 (12-month XAUUSD backtest): TP1 beyond ~4R was rarely reached (R:R > 6: 6% wins). Cap TP1 and keep
    # the far zone as TP2. Stops are untouched.
    if p.tp1_max_rr and abs(tp1 - entry) / risk > p.tp1_max_rr:
        far = tp1
        tp1 = entry + sign * p.tp1_max_rr * risk
        tp2 = far                                            # the real S/R target becomes TP2
        note = f"{note}; TP1 capped at {p.tp1_max_rr:g}R" if note else f"TP1 capped at {p.tp1_max_rr:g}R"

    rr1 = abs(tp1 - entry) / risk
    rr2 = abs(tp2 - entry) / risk
    # v5.24.1 (H2): a stop clamped DOWN to the cap must not inflate RR. Eligibility (COUNTS / tradeable) is judged on
    # the STRUCTURAL stop the wick really needed; the executed RR (on the clamped stop) is still reported as rr_tp1.
    over_cap_clamp = clamped and structural_usd > p.sl_max_usd
    rr_structural = abs(tp1 - entry) / structural_usd if over_cap_clamp else rr1
    rr_warning = None
    if rr_structural < p.min_rr_tp1:
        if p.rr_gate != "warn":
            return None, (f"Next opposing zone gives only {rr_structural:.1f}:1 (minimum {p.min_rr_tp1:.0f}:1, R4). "
                          "No trade.")
        if over_cap_clamp:
            rr_warning = (f"Structural RR {rr_structural:.1f}:1 (<{p.min_rr_tp1:g}:1): ${p.sl_max_usd:.0f} clamp vs "
                          f"${structural_usd:.2f} wick stop (executed RR {rr1:.1f}:1)")
        else:
            rr_warning = f"RR {rr1:.1f}:1 (<{p.min_rr_tp1:g}:1 target)"
    limit = trigger.engulf_mid if trigger.engulf_mid is not None else zone.mid   # E1: engulfing 50%
    # re-validate the limit (pullback) entry against the same rules: between entry and stop, stop distance
    # inside $10–$17 measured FROM THE LIMIT, and R:R to TP1 still >= the minimum. Otherwise enter at the close.
    l_risk = abs(limit - sl)
    l_ok = ((sl < limit < entry) if side is Side.BUY else (entry < limit < sl)) and \
        p.sl_min_usd <= l_risk <= p.sl_max_usd and abs(tp1 - limit) / l_risk >= p.min_rr_tp1
    if not l_ok:
        limit = entry
    plan = TradePlan(side, round(entry, 2), round(limit, 2), round(sl, 2), round(tp1, 2),
                     round(tp2, 2), round(rr1, 2), round(rr2, 2), projected, note,
                     position_size_oz(p.account_equity_usd, p.risk_pct, risk), rr_warning, structural_usd, clamped,
                     round(rr_structural, 2))
    return plan, None


def position_size_oz(equity: float, risk_pct: float, sl_distance: float) -> float | None:
    """Troy ounces so a full stop = risk_pct % of equity ($10k, 1 %, $12 stop → 8.33 oz). None when off."""
    if equity <= 0 or risk_pct <= 0 or sl_distance <= 0:
        return None
    return round(equity * risk_pct / 100.0 / sl_distance, 2)
