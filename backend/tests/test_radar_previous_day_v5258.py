"""v5.25.8 audit M7: the radar's `last` signal reason for an earlier UTC day. Display wording only."""
import pytest

from app.engine.tf_radar import PREVIOUS_DAY_REASON, _last_signal

DAY = 86400
MIDNIGHT = 1_795_651_200                       # 00:00 UTC
NOW = MIDNIGHT + 3600
USED = "1 trade per UTC day already used"


def last(close_ts: int, **over) -> dict:
    sig = {"tf": "M5", "side": "SELL", "close_ts": close_ts, "counts": False, "tradeable": True, **over}
    return _last_signal([sig], "M5", NOW)


@pytest.mark.parametrize("close_ts", [MIDNIGHT - 1, MIDNIGHT - DAY, MIDNIGHT - 3 * DAY], ids=["1s-before-midnight", "yesterday", "older"])
def test_an_earlier_day_row_gets_the_neutral_reason(close_ts):
    assert PREVIOUS_DAY_REASON == "from a previous UTC day — not counted today"
    assert last(close_ts) == {"side": "SELL", "close_ts": close_ts, "status": "not counted", "reason": PREVIOUS_DAY_REASON}


def test_todays_rows_keep_the_cap_or_stale_reason():
    assert last(MIDNIGHT)["reason"] == last(NOW - 60)["reason"] == USED
    later = MIDNIGHT + 20 * 3600
    stale = _last_signal([{"tf": "M5", "side": "BUY", "close_ts": MIDNIGHT + 60, "counts": False, "tradeable": True}], "M5", later)
    assert stale["reason"].startswith("stale: ")


def test_an_earlier_day_keeps_its_more_specific_result():
    old = MIDNIGHT - DAY
    assert last(old, counts=True)["status"] == "counted"
    assert last(old, pattern_conflict="pattern conflict: x")["reason"] == "pattern conflict: x"
    assert last(old, extra=True, rr_warning="RR 1.2:1")["reason"] == "RR 1.2:1"
    assert last(old, tradeable=False, blocked="Stop too wide")["reason"] == "Stop too wide"
