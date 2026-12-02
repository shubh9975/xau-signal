"""v5.25.7 REVIEW F7 (approved): a confirmed live signal whose SL or TP1 has since been touched stays on the card as a TERMINAL row
(state SL_HIT / TP1_HIT) for the rest of its 4 h window instead of vanishing. Display only: never counts, never takes the day's slot."""
from __future__ import annotations

from app.engine.entities import Candle, TF
from tests.test_live_ladder_v522 import SELL_CLOSE_5M, TOUCH, lead, run

BASE = lead(TF.M5, 40, TOUCH) + [SELL_CLOSE_5M]          # confirmed SELL at 3,672.568: entry 3669, SL 3679, TP1 3649
# the follow-up candles stay away from the level (high < level - pad / low > level + pad), so the ladder keeps reading the SELL confirmation
SL_BAR = Candle(TOUCH + 300, 3677.0, 3680.5, 3676.0, 3680.0)       # high 3680.5 >= SL 3679
TP1_BAR = Candle(TOUCH + 300, 3668.0, 3669.0, 3640.0, 3645.0)      # low 3640 <= TP1 3649
QUIET = Candle(TOUCH + 300, 3668.0, 3669.5, 3664.0, 3665.0)        # touches neither


def _one(extra, price):
    out = run({TF.M5: BASE + extra}, TOUCH + 620, price=price)
    assert len(out) == 1
    return out[0]


def test_a_live_confirmed_signal_is_unchanged_while_neither_level_is_touched():
    s = _one([QUIET], 3665.0)
    assert s["state"] == "CONFIRMED" and s["side"] == "SELL" and not s.get("terminal") and (s["sl"], s["tp1"]) == (3679.0, 3649.0)


def test_sl_touch_leaves_a_terminal_sl_hit_row_instead_of_vanishing():
    s = _one([SL_BAR], 3680.0)
    assert s["state"] == "SL_HIT" and s["terminal"] is True and s["hit"] == "SL" and s["side"] == "SELL"
    assert s["hit_ts"] == SL_BAR.ts and s["hit_price"] == 3679.0 and s["sl"] == 3679.0 and s["entry"] == 3669.0   # its own levels stay readable


def test_tp1_touch_leaves_a_terminal_tp1_hit_row():
    s = _one([TP1_BAR], 3645.0)
    assert s["state"] == "TP1_HIT" and s["terminal"] is True and s["hit"] == "TP1" and s["hit_ts"] == TP1_BAR.ts and s["hit_price"] == 3649.0


def test_a_terminal_row_never_counts_and_takes_no_slot():
    for bar, px in ((SL_BAR, 3680.0), (TP1_BAR, 3645.0)):
        s = _one([bar], px)
        assert s["counts"] is False and s.get("class") == "no_trade" and not s.get("extra") and s["live"] is True
        assert str(s["id"]).startswith("live-")                      # live- ids are never ingested into the ledger


def test_terminal_row_still_ends_with_the_four_hour_window():
    out = run({TF.M5: BASE + [SL_BAR]}, TOUCH + 300 + 4 * 3600 + 600, price=3680.0)
    assert out == [] or out[0]["state"] not in ("SL_HIT", "TP1_HIT")      # aged out like any confirmation (see History)


def test_an_active_confirmation_outranks_a_terminal_row_which_outranks_waiting():
    from app.engine.level_signals import live_signals  # noqa: F401  (ordering is a sort key: pinned through the rank expression)
    import inspect, app.engine.level_signals as ls
    src = inspect.getsource(ls.live_signals)
    assert '2 if s["state"] == "WAITING" else 1 if s.get("terminal") else 0' in src
