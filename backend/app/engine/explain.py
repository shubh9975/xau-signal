"""Deterministic "Why This Setup" text built from the rules that fired. No LLM."""
from __future__ import annotations

from .confluence import round_level

from .entities import SDBase, Pattern, SetupState, Side, StructureRead, TF, TradePlan, Trend, Trigger, Zone

_TREND = {
    Trend.UP: "uptrend (higher highs + higher lows intact)",
    Trend.DOWN: "downtrend (lower highs + lower lows intact)",
    Trend.RANGE: "range (no clean HH/HL or LH/LL sequence)",
}
_PATTERN = {
    "DOUBLE_TOP": "Double top", "DOUBLE_BOTTOM": "Double bottom",
    "HEAD_SHOULDERS": "Head & shoulders", "INV_HEAD_SHOULDERS": "Inverse head & shoulders",
}
_STATUS = {
    "FORMING": "forming (no close beyond the neckline yet)", "POTENTIAL": "forming (last leg in progress)",
    "CONFIRMED": "neckline broken (wait for the pullback)",
    "FALSE": "invalidated: price broke the structure before confirming",
}


def _zone_txt(z: Zone) -> str:
    kind = "support" if z.role.value == "SUPPORT" else "resistance" if z.role.value == "RESISTANCE" else "zone"
    extra = []
    if z.state.value == "RETESTED":
        extra.append("broken earlier and now retested from the other side")
    elif z.state.value == "BROKEN":
        was = "resistance" if z.role.value == "SUPPORT" else "support"
        extra.append(f"former {was}, just broken; wait for the retest, never chase the breakout")
    elif z.state.value == "FORMING":
        extra.append("only 2 touches so far, so it is still forming")
    if z.nest_depth > 1:
        extra.append(f"nested {z.nest_depth} shells deep")
    tail = f" ({'; '.join(extra)})" if extra else ""
    return f"{len(z.touches)}-touch {z.tf.value} {kind} {z.bottom:,.2f}–{z.top:,.2f}{tail}"


def build(structure_tf: TF, st: StructureRead, side: Side | None, zone: Zone | None,
          refined: Zone | None, trigger: Trigger | None, pattern: Pattern | None,
          plan: TradePlan | None, state: SetupState, reject: str | None,
          sd_base: SDBase | None = None, htf_combo: bool = False, hack=None,
          xset=None, m5_hns: bool = False) -> str:
    parts = [f"{structure_tf.value} is in an {_TREND[st.trend]}." if st.trend is Trend.UP
             else f"{structure_tf.value} is in a {_TREND[st.trend]}."]
    if zone is None:
        if st.trend is Trend.UP:
            parts.append("No support zone below price yet. In an uptrend the rule is to buy only at "
                         "support (E4), so wait for one to form.")
        elif st.trend is Trend.DOWN:
            parts.append("No resistance zone above price yet. In a downtrend the rule is to sell only at "
                         "resistance (E4), so wait for one to form.")
        else:
            parts.append("No valid zone near price yet, so the rules say wait.")
        return " ".join(parts)
    if zone.id.startswith("neck-") and pattern is not None:          # E13 neckline pullback entry
        d = "bearish" if pattern.direction is Side.SELL else "bullish"
        parts.append(f"{_PATTERN[pattern.type]} on {pattern.tf.value} ({d}), neckline {pattern.neckline:,.2f}.")
        if trigger is not None:
            edge = "below" if trigger.side is Side.SELL else "above"
            parts.append(f"Price broke the neckline, pulled back to it, and closed 5m and 15m candles {edge} it "
                         f"({trigger.wick_pct:.0f}% wick on 15m): neckline pullback entry (E13).")
        if plan is not None:
            tgt = "projected" if plan.tp_projected else "next opposing zone"
            parts.append(f"SL {plan.sl:,.2f} ({plan.sl_note}). TP1 {plan.tp1:,.2f} ({tgt}), R:R {plan.rr_tp1:.1f}.")
        if reject:
            parts.append(reject)
        return " ".join(parts)
    if state is SetupState.NO_SETUP:
        parts.append(f"Nearest tradable area: {_zone_txt(zone)}. Nothing to do until price reaches it.")
    else:
        where = "approaching" if state is SetupState.APPROACHING_ZONE else "at"
        parts.append(f"Price is {where} a {_zone_txt(zone)}.")
    if refined is not None and refined.id != zone.id:
        parts.append(f"Refined on {refined.tf.value} to {refined.bottom:,.2f}–{refined.top:,.2f}.")
    rl = round_level(zone)
    if rl is not None:
        parts.append(f"The zone holds the ${rl:,.0f} round figure, which adds weight as support/resistance (Z17).")
    if pattern is not None:
        parts.append(f"{_PATTERN[pattern.type]} on {pattern.tf.value}: {_STATUS[pattern.status]}"
                     + (" at the zone." if pattern.at_zone else "."))
    if trigger is not None:
        buy = trigger.side is Side.BUY
        who = "buyer" if buy else "seller"
        pct = trigger.read.buy_pct if buy else trigger.read.sell_pct
        edge = "above" if buy else "below"
        if trigger.kind == "REJECTION_CLOSE":
            wick = "lower" if buy else "upper"
            strength = "strong " if trigger.strong_wick else ""
            parts.append(f"{trigger.tf.value} {strength}rejection: {trigger.wick_pct:.0f}% {wick} wick (body colour "
                         f"does not matter), then the next candle closed cleanly {edge} the zone "
                         f"({pct:.0f}% {who} control).")
        elif trigger.kind == "FULL_CANDLE":
            parts.append(f"{trigger.tf.value} full-bodied {'green' if buy else 'red'} candle tagged the zone and "
                         f"closed cleanly {edge} it ({pct:.0f}% {who} control).")
        else:
            parts.append(f"{trigger.tf.value} {'bullish' if buy else 'bearish'} engulfing candle closed cleanly "
                         f"{edge} the zone ({pct:.0f}% {who} control).")
            if trigger.engulf_mid is not None:
                parts.append(f"Engulfing body {trigger.engulf_bottom:,.2f}–{trigger.engulf_top:,.2f}; its 50% level "
                             f"{trigger.engulf_mid:,.2f} is the pullback (limit) entry.")
        for chk in trigger.cross_tf:
            parts.append(chk["note"].capitalize() + ".")
    elif state is SetupState.AT_ZONE_AWAITING_CONFIRMATION:
        parts.append("Waiting for a rejection candle and a clean close beyond the zone. "
                     "Never act on an unfinished candle.")
    if sd_base is not None:
        what = "Rally-Base-Rally demand" if sd_base.kind == "RBR" else "Drop-Base-Drop supply"
        parts.append(f"Price is retesting an intact {what} base {sd_base.bottom:,.2f}–{sd_base.top:,.2f} "
                     f"inside this zone (Z18).")
    if hack is not None:
        d = "bullish" if hack.side is Side.BUY else "bearish"
        parts.append(f"{hack.tf.value} {d} hack: impulse candle (body {hack.impulse_bottom:,.2f}–"
                     f"{hack.impulse_top:,.2f}) followed by a small follow-through candle, momentum intact (E10).")
    if xset is not None:
        d = "above resistance" if xset.side is Side.BUY else "below support"
        parts.append(f"{xset.tf.value} X-setup: converging trendlines (R {xset.r1.price:,.2f}→{xset.r2.price:,.2f}, "
                     f"S {xset.s1.price:,.2f}→{xset.s2.price:,.2f}) broke out {d} and pulled back to the "
                     f"X level {xset.eq:,.2f} (E11).")
    if m5_hns:
        parts.append("Caution: a head & shoulders formed on M5 against this buy; confidence reduced (P6).")
    if htf_combo:
        parts.append(f"{zone.tf.value} combo: 3-touch zone + engulfing + base retest (Z19).")
    if plan is not None:
        tgt = "projected" if plan.tp_projected else "next opposing zone"
        parts.append(f"SL {plan.sl:,.2f} ({plan.sl_note}). TP1 {plan.tp1:,.2f} ({tgt}), "
                     f"R:R {plan.rr_tp1:.1f}.")
    if reject:
        parts.append(reject)
    return " ".join(parts)
