"""Build the dashboard's "reference replay" from the user's 1H OANDA chart.

Uses the real engine (zone marking, E7 confirmation, risk plan, outcome) on the reconstructed
reference candles. At the 6th resistance touch the reconstruction is given the reaction the
user described: a red rejection candle with a long upper wick into the zone, then a candle
closing cleanly below it. Output is validated against the API schema.

    cd backend && python -m scripts.make_reference_fixture ../frontend/public/fixtures/reference.json
"""
from __future__ import annotations

import json
import sys

from app.engine.candle_score import score
from app.engine.confirmation import find_confirmations
from app.engine.entities import Candle, Side, TF, ZoneRole
from app.engine.risk import build_plan
from app.engine.strategy_engine import _outcome
from app.engine.structure import atr_series, read_structure, reference_atr
from app.engine.zones import mark_zones
from app.models import schemas as S
from app.models.serialize import zone_out
from tests.fixtures import reference_chart_candles


def main(out: str) -> None:
    cs = reference_chart_candles(seed=1)
    atrs = atr_series(cs)
    st = read_structure(cs)
    zones = mark_zones(cs, TF.H1, atrs, st.pivots)
    sup, res = sorted(zones, key=lambda z: z.mid)

    # the 6th resistance touch → inject the described reaction right after it
    t6 = res.touches[5].idx
    rej = Candle(cs[t6 + 1].ts, 4128.2, 4134.0, 4124.6, 4125.1)    # red, ~62% upper wick into the zone
    conf = Candle(cs[t6 + 2].ts, 4125.1, 4125.6, 4120.2, 4121.0)   # closes cleanly below the zone
    cs[t6 + 1], cs[t6 + 2] = rej, conf
    for k in range(t6 + 3, min(t6 + 6, len(cs))):                  # keep the next bars continuous
        c = cs[k]
        o = cs[k - 1].c
        cs[k] = Candle(c.ts, o, max(o, c.h, c.c), min(o, c.l, c.c), c.c)

    atrs = atr_series(cs)
    st = read_structure(cs)
    zones = mark_zones(cs, TF.H1, atrs, st.pivots)
    sup, res = sorted(zones, key=lambda z: z.mid)
    atr = reference_atr(atrs)
    upto = t6 + 3
    trig = find_confirmations(cs[:upto], TF.H1, res, Side.SELL, atr)[-1]
    plan, why = build_plan(Side.SELL, trig, res, [sup], atr, 0.3)
    assert plan is not None, why
    state = _outcome(plan, cs, trig.idx, res)
    price = cs[-1].c
    for z in zones:
        z.role = ZoneRole.SUPPORT if price > z.top else ZoneRole.RESISTANCE if price < z.bottom else ZoneRole.IN_ZONE
    rd = score(cs[-1])

    text = (f"H1 range between a 6-touch resistance {res.bottom:,.2f}–{res.top:,.2f} (top = 1st-touch wick, "
            f"bottom = later bodies; the 5th touch poked above) and a 3-touch support {sup.bottom:,.2f}–{sup.top:,.2f}. "
            f"At the 6th touch a red rejection candle printed a {trig.wick_pct:.0f}% upper wick, then the next candle "
            f"closed cleanly below the zone at {trig.candle.c:,.2f}. SL {plan.sl:,.2f} ({plan.sl_note}); TP1 {plan.tp1:,.2f} at the support zone, R:R {plan.rr_tp1:.1f}. "
            "Price then broke the support and is retesting it from below.")
    snap = S.SignalSnapshot(
        seq=1, mode="intraday", generated_at=float(cs[-1].ts + 3600),
        price=S.Price(mid=price, bid=price - 0.15, ask=price + 0.15, ts=float(cs[-1].ts + 3600), source="replay"),
        data_status="LIVE", is_mock=True,
        bias=S.Bias(direction="BEARISH", confidence=74, calibrated=False, structure=st.trend.value, structure_tf="H1"),
        setup=S.Setup(
            state=state.value, side="SELL",
            entry=S.Entry(type="TRIGGER_CLOSE", price=plan.entry, limit_alt=plan.limit_alt),
            sl=plan.sl, tp1=plan.tp1, tp2=plan.tp2, rr_tp1=plan.rr_tp1, rr_tp2=plan.rr_tp2,
            tp_projected=plan.tp_projected, sl_note=plan.sl_note, trigger_tf="H1", trigger_kind=trig.kind,
            trigger_ts=trig.candle.ts,
            confirmation=S.Confirmation(kind=trig.kind, rejection_ts=trig.rejection.ts, rejection_wick_pct=trig.wick_pct,
                                        strong_wick=trig.strong_wick, confirm_ts=trig.candle.ts,
                                        confirm_close=trig.candle.c, confirm_tf="H1",
                                        cross_tf=[S.CrossTFCheck(tf="H4", ok=True, checked=True,
                                                                 note="H4 held beyond the zone")]),
            zone_id=res.id, rules_fired=["S5", "Z1", "Z2", "Z7", "Z8", "E7", "E8", "C8", "R1", "R3", "R4", "R5"],
            why=text, reject_reason=None),
        zones=[zone_out(z) for z in zones], refined_zone_id=res.id, patterns=[],
        candle_read=S.CandleRead(tf="H1", ts=cs[-1].ts, buy_pct=rd.buy_pct, sell_pct=rd.sell_pct,
                                 upper_pct=rd.upper_pct, body_pct=rd.body_pct, lower_pct=rd.lower_pct,
                                 control=rd.control.value),
        context=S.Context(sessions=["LONDON", "NEW_YORK"], market_open=True,
                          news_risk=S.NewsRisk(level="NONE"), upcoming=[], news_source=None),
        engine_ms={"timeframes": 0.0, "mode": 0.0},
    )
    body = {"note": "Reference replay reconstructed from the user's 1H OANDA chart (not live data).",
            "tf": "H1", "snapshot": snap.model_dump(),
            "candles": [{"t": c.ts, "o": c.o, "h": c.h, "l": c.l, "c": c.c, "closed": True} for c in cs]}
    with open(out, "w") as f:
        json.dump(body, f, separators=(",", ":"))
    print(f"wrote {out}: state={state.value} entry={plan.entry} sl={plan.sl} tp1={plan.tp1} rr={plan.rr_tp1} "
          f"res={res.bottom}-{res.top} ({len(res.touches)}T) sup={sup.bottom}-{sup.top} ({len(sup.touches)}T)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "reference.json")
