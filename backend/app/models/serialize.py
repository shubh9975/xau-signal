"""Engine dataclasses → validated API models."""
from __future__ import annotations

from app.engine.entities import ModeResult, Zone, ZoneState
from app.engine.params import MODES

from . import schemas as S


def zone_out(z: Zone) -> S.ZoneOut:
    return S.ZoneOut(
        id=z.id, tf=z.tf.value, role=z.role.value, state=z.state.value, top=z.top, bottom=z.bottom,
        mid=round(z.mid, 3), touches=len(z.touches), touch_ts=[t.ts for t in z.touches],
        touch_list=[S.TouchOut(n=i + 1, ts=t.ts, price=t.price, from_side=t.from_side, poke=t.poke)
                    for i, t in enumerate(z.touches)],
        live_touch=(S.TouchOut(n=len(z.touches) + 1, ts=z.live_touch.ts, price=z.live_touch.price,
                               from_side=z.live_touch.from_side, poke=z.live_touch.poke)
                    if z.live_touch is not None else None),
        pokes=z.pokes,
        breaks=z.breaks, flipped=z.flipped, nest_depth=z.nest_depth, parent_id=z.parent_id,
        born="SUPPORT" if (z.touches[0].from_side if z.touches else "above") == "above" else "RESISTANCE",
        strength=round(z.strength, 1), first_touch_ts=z.first_touch_ts,
        style="dashed" if z.state is ZoneState.FORMING else "solid",
    )


def snapshot(r: ModeResult, *, seq: int, price: S.Price, status: str, is_mock: bool,
             calibrated: bool, context: S.Context) -> S.SignalSnapshot:
    cfg = MODES[r.mode]
    plan, trig = r.plan, r.trigger
    setup = S.Setup(
        state=r.state.value,
        side=(plan.side.value if plan else (trig.side.value if trig else None)),
        entry=S.Entry(type="TRIGGER_CLOSE", price=plan.entry, limit_alt=plan.limit_alt) if plan else None,
        sl=plan.sl if plan else None, tp1=plan.tp1 if plan else None, tp2=plan.tp2 if plan else None,
        rr_tp1=plan.rr_tp1 if plan else None, rr_tp2=plan.rr_tp2 if plan else None,
        tp_projected=plan.tp_projected if plan else False, sl_note=plan.sl_note if plan else None,
        size_oz=plan.size_oz if plan else None,
        trigger_tf=cfg.trigger_tf.value,
        trigger_kind=trig.kind if trig and trig.kind in ("REJECTION_CLOSE", "ENGULFING", "NECKLINE_RETEST", "FULL_CANDLE") else None,
        trigger_ts=trig.candle.ts if trig else None,
        confirmation=S.Confirmation(
            kind=trig.kind, rejection_ts=trig.rejection.ts if trig.rejection else None,
            rejection_wick_pct=trig.wick_pct, strong_wick=trig.strong_wick, confirm_ts=trig.candle.ts,
            confirm_close=trig.candle.c, confirm_tf=trig.tf.value,
            cross_tf=[S.CrossTFCheck(**c) for c in trig.cross_tf], engulf_top=trig.engulf_top,
            engulf_bottom=trig.engulf_bottom, engulf_mid=trig.engulf_mid) if trig else None,
        zone_id=r.refined_zone.id if r.refined_zone else None,
        rules_fired=r.rules_fired, why=r.why, reject_reason=r.reject_reason,
    )
    cr = None
    if r.candle_read is not None:
        x = r.candle_read
        cr = S.CandleRead(tf=cfg.trigger_tf.value, ts=r.generated_at, buy_pct=x.buy_pct,
                          sell_pct=x.sell_pct, upper_pct=x.upper_pct, body_pct=x.body_pct,
                          lower_pct=x.lower_pct, control=x.control.value)
    return S.SignalSnapshot(
        seq=seq, mode=r.mode, generated_at=float(r.generated_at), price=price, data_status=status,
        is_mock=is_mock,
        bias=S.Bias(direction=r.bias_direction, confidence=max(0, min(100, r.bias_confidence)),
                    calibrated=calibrated, structure=r.structure.trend.value,
                    structure_tf=cfg.structure_tf.value),
        setup=setup,
        zones=[zone_out(z) for z in r.zones],
        refined_zone_id=r.refined_zone.id if r.refined_zone else None,
        patterns=[S.PatternOut(type=p.type, tf=p.tf.value, direction=p.direction.value, status=p.status,
                               neckline=p.neckline, key_prices={k: round(v, 3) for k, v in p.key_prices.items()},
                               pivot_ts=p.pivot_ts, at_zone=p.at_zone, entry_state=p.entry_state,
                               m5_ok=p.m5_ok, m15_ok=p.m15_ok, note=p.note, break_ts=p.break_ts,
                               needs_close=p.needs_close) for p in r.patterns],
        candle_read=cr, context=context, engine_ms=r.timings_ms,
    )
