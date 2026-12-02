"""XAUUSD trading hours and sessions (DST-aware via zoneinfo).

Spot gold trades Sunday 18:00 → Friday 17:00 New York time, with a daily
maintenance break 17:00–18:00 New York time.
Sessions (shown to users in their own timezone by the frontend):
    Asian    00:00–09:00 UTC (Tokyo; no DST)
    London   08:00–17:00 Europe/London
    New York 08:00–17:00 America/New_York
"""
from __future__ import annotations

from datetime import datetime, time, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
LDN = ZoneInfo("Europe/London")


def is_market_open(ts: float) -> bool:
    ny = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(NY)
    wd, t = ny.weekday(), ny.time()            # Mon=0 … Sun=6
    if wd == 5:                                  # Saturday
        return False
    if wd == 4 and t >= time(17, 0):             # Friday after close
        return False
    if wd == 6 and t < time(18, 0):              # Sunday before open
        return False
    if time(17, 0) <= t < time(18, 0):           # daily break
        return False
    return True


@lru_cache(maxsize=65536)
def bar_in_closed_market(ts: int, seconds: int) -> bool:
    """True when the WHOLE bar [ts, ts + seconds) lies outside trading hours (weekend or daily break): the provider still sends
    flat bars then, and they are not market data. A bar that is open for any part of its span is kept. Every open / close falls on a
    full hour, so hourly steps are enough."""
    return not any(is_market_open(t) for t in range(ts, ts + seconds, min(3600, seconds)))


def active_sessions(ts: float) -> list[str]:
    utc = datetime.fromtimestamp(ts, tz=timezone.utc)
    out: list[str] = []
    if not is_market_open(ts):
        return out
    if 0 <= utc.hour < 9:
        out.append("ASIAN")
    if time(8, 0) <= utc.astimezone(LDN).time() < time(17, 0) and utc.astimezone(LDN).weekday() < 5:
        out.append("LONDON")
    if time(8, 0) <= utc.astimezone(NY).time() < time(17, 0) and utc.astimezone(NY).weekday() < 5:
        out.append("NEW_YORK")
    return out


