"""v5.7 small fixes: swing confirmation window 45 min, neckline alert label, traceback redaction."""
import logging
import sys

from app.core.observability import JsonFormatter
from app.engine.entities import Candle, Side, TF, Trigger
from app.engine.params import MODES
from app.engine.strategy_engine import StrategyEngine
from app.workers.engine_runner import _ordinal
from tests.test_p1_gates import ZONE, _A, _buy_confirmation

H1_OPEN = 1_795_082_400                     # an hour boundary


def _swing(m15_close_before_h1_close_min):
    eng = StrategyEngine()
    h1 = Candle(H1_OPEN, 4006.5, 4010, 4001, 4009)
    trig = Trigger("REJECTION_CLOSE", TF.H1, Side.BUY, h1, 5, None, 0.9, rejection=h1, rejection_idx=5)
    h1_close = H1_OPEN + 3600
    conf_close = h1_close - m15_close_before_h1_close_min * 60
    m15 = _buy_confirmation(conf_close - 2 * 900, 900)       # its confirming candle closes at conf_close
    m5 = _buy_confirmation(conf_close - 2 * 300, 300)
    return eng._mtf_confirm(MODES["swing"], {TF.M5: _A(m5), TF.M15: _A(m15)}, ZONE, Side.BUY, trig, _A([h1]))


def test_swing_window_is_45_minutes_like_every_mode():
    ok, _, missing = _swing(40)
    assert ok and missing == []
    ok, _, missing = _swing(50)                               # was accepted with the old 60-min swing window
    assert not ok and set(missing) == {"M5", "M15"}


def test_ordinal_label():
    assert [_ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22)] == \
        ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd"]


def test_traceback_is_redacted():
    fake = "-".join(["not", "a", "real", "value"])
    try:
        raise RuntimeError(f"GET https://api.twelvedata.com/price?symbol=XAU/USD&apikey={fake} failed")
    except RuntimeError:
        rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    out = JsonFormatter().format(rec)
    assert fake not in out and "apikey=***" in out
