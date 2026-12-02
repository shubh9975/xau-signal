"""Rows that MATCH your marked zones on real Twelve Data bars must stay matched.

Fixture: the 4,999 real XAU/USD 1h bars `make zone-truth` downloaded on 2026-11-19 (prices only, no key).
"""
from dataclasses import replace
from pathlib import Path

from app.engine.entities import Candle, TF
from app.engine.params import DEFAULT_PARAMS as P
from scripts.zone_truth import evaluate

H1_CSV = Path(__file__).parent / "data" / "h1_xauusd_2026-11-19.csv"


def _h1() -> list[Candle]:
    rows = H1_CSV.read_text().splitlines()[1:]
    return [Candle(int(r[0]), *map(float, r[1:5])) for r in (x.split(",") for x in rows)]


def test_1h_support_matches_your_3841_3853_band():
    h1 = _h1()
    v, z, _, _ = evaluate(TF.H1, h1, h1, "support", 3841.00, 3853.00, P)
    assert v == "MATCH", (v, z and (z.bottom, z.top))
    assert abs(z.bottom - 3841.13) < 0.01 and abs(z.top - 3853.62) < 0.01


def test_v57_merge_is_off_because_it_broke_that_row():
    assert P.cluster_merge is False
    h1 = _h1()
    v, z, _, _ = evaluate(TF.H1, h1, h1, "support", 3841.00, 3853.00, replace(P, cluster_merge=True))
    assert v == "MISMATCH" and round(z.bottom, 2) == 3834.80      # the 3,834.80 wick outside your band


# ---- v5.14: ONE zone per price area (no stacked bands), on the real bars of 2026-11-19 -------------------------
from itertools import combinations                                        # noqa: E402

from app.engine.mtf import nest                                           # noqa: E402
from app.engine.strategy_engine import StrategyEngine                     # noqa: E402
from app.engine.zones import ZONE_TFS                                     # noqa: E402

DATA = Path(__file__).parent / "data"


def _bars(tf: str) -> list[Candle]:
    rows = (DATA / f"{tf}_xauusd_2026-11-19.csv").read_text().splitlines()[1:]
    return [Candle(int(r[0]), *map(float, r[1:5])) for r in (x.split(",") for x in rows)]


def _overlapping(zs):
    return [(a.tf.value, a.bottom, a.top, b.tf.value, b.bottom, b.top)
            for a, b in combinations(zs, 2) if min(a.top, b.top) > max(a.bottom, b.bottom)]


def _real_zones():
    h1 = _h1()
    eng = StrategyEngine()
    an = {tf: eng.analyze_tf(tf, bars, h1) for tf, bars in
          ((TF.H1, h1), (TF.H4, _bars("h4")), (TF.D1, _bars("d1")), (TF.W1, _bars("w1")))}
    zbt = {tf: a.zones for tf, a in an.items()}
    nest(zbt, eng.p)
    return eng, an, zbt, h1[-1].c


def test_no_overlapping_zones_on_one_timeframe_and_1h_support_still_matches():
    _, _, zbt, _ = _real_zones()
    for tf, zs in zbt.items():
        assert _overlapping(zs) == [], tf
    one = [z for z in zbt[TF.H1] if z.top > 3833 and z.bottom < 3860]
    assert [(z.bottom, z.top) for z in one] == [(3841.131, 3853.62)]     # was two stacked 1h bands (3,834.80–3,846.91)


def test_chart_shows_no_stacked_zones_in_the_3833_3880_area():
    # v5.23.2: the 1h chart in this area now shows TWO non-overlapping zones, not one. The second
    # (3,868.622-3,877.859) is a genuine triple-touch support the old detector missed: swing lows
    # 3,870.44 / 3,868.62 / 3,870.42 at idx 4850/4853/4858, each bouncing $20-35, later broken and
    # retested as resistance. The old gap=3 + noise pivots masked it; gap=1 + the $5 floor unmasked it.
    # The v5.14 rule still holds: no stacked/overlapping bands on one timeframe.
    eng, an, zbt, price = _real_zones()
    # Expectation is per display mode: in H1 mode the 3,868 zone is $188 above price, outside the
    # 8xH1-ATR display range, so only the nearest zone above (3,841) is shown; in H4/D1 modes
    # (wider ATR range) both appear. Either way: no stacked/overlapping bands.
    expected = {TF.H1: [(TF.H1, 3841.131, 3853.62)],
                TF.H4: [(TF.H1, 3841.131, 3853.62), (TF.H1, 3868.622, 3877.859)],
                TF.D1: [(TF.H1, 3841.131, 3853.62), (TF.H1, 3868.622, 3877.859)]}
    for atr_tf in (TF.H1, TF.H4, TF.D1):                                 # display range of every mode
        shown = eng._display_zones(None, zbt, price, an[atr_tf].atr)
        assert _overlapping(shown) == [], atr_tf
        area = [(z.tf, z.bottom, z.top) for z in shown if z.top > 3833 and z.bottom < 3876]
        assert area == expected[atr_tf], (atr_tf, area)
