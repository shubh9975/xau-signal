"""High-impact USD news calendar (FMP primary, Trading Economics alternative).

FMP:  GET https://financialmodelingprep.com/stable/economic-calendar?from=YYYY-MM-DD&to=YYYY-MM-DD&apikey=KEY
      rows: {date:"2026-11-20 13:30:00", country:"US", event, currency:"USD",
             previous, estimate, actual, impact:"High"|"Medium"|"Low", ...}
TE:   GET https://api.tradingeconomics.com/calendar/country/united states/{d1}/{d2}?c=KEY
      rows: {Date:"2026-11-20T13:30:00", Event, Category, Importance:1|2|3, Forecast, Previous, Actual}
Times are treated as UTC. Not part of the PDF method: a risk/context layer.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

log = logging.getLogger("news")

# Safety net when a provider under-rates an event that moves gold hard
_HIGH_KEYWORDS = re.compile(
    r"\b(CPI|Consumer Price|Non[- ]?Farm|NFP|FOMC|Fed(eral)? (Funds|Interest Rate)|Interest Rate Decision|"
    r"PCE|GDP|Retail Sales|Powell|Unemployment Rate|ISM|PPI|JOLTS)\b", re.I)


@dataclass(slots=True)
class Event:
    ts: int
    title: str
    impact: str          # HIGH | MEDIUM | LOW
    currency: str
    estimate: str | None = None
    previous: str | None = None
    actual: str | None = None


def _s(v) -> str | None:
    return None if v is None or v == "" else str(v)


def _parse_ts(s: str) -> int | None:
    s = s.replace("T", " ").replace("Z", "").split(".")[0]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


def _impact(raw: str, title: str) -> str:
    level = {"high": "HIGH", "3": "HIGH", "medium": "MEDIUM", "2": "MEDIUM"}.get(str(raw).lower(), "LOW")
    if level != "HIGH" and _HIGH_KEYWORDS.search(title):
        level = "HIGH"
    return level


class NewsService:
    def __init__(self, provider: str, fmp_key: str = "", te_key: str = "",
                 warn_before_min: int = 60, block_window_min: int = 30,
                 client: httpx.AsyncClient | None = None):
        self.provider = provider
        self.fmp_key, self.te_key = fmp_key, te_key
        self.warn = warn_before_min * 60
        self.block = block_window_min * 60
        self.client = client or httpx.AsyncClient(timeout=10.0)
        self.events: list[Event] = []
        self.last_ok: float | None = None
        self.error: str | None = None

    @property
    def enabled(self) -> bool:
        return (self.provider == "fmp" and bool(self.fmp_key)) or \
               (self.provider == "tradingeconomics" and bool(self.te_key))

    async def refresh(self) -> None:
        if not self.enabled:
            return
        d1 = datetime.now(timezone.utc).date() - timedelta(days=1)
        d2 = d1 + timedelta(days=8)
        try:
            rows = await (self._fmp(d1, d2) if self.provider == "fmp" else self._te(d1, d2))
        except (httpx.HTTPError, ValueError) as e:
            self.error = f"{self.provider}: {e!r}"
            log.warning("news refresh failed (keeping last good calendar): %s", self.error)
            return
        self.events = sorted(rows, key=lambda e: e.ts)
        self.last_ok, self.error = time.time(), None

    async def _fmp(self, d1, d2) -> list[Event]:
        r = await self.client.get("https://financialmodelingprep.com/stable/economic-calendar",
                                  params={"from": d1.isoformat(), "to": d2.isoformat(), "apikey": self.fmp_key})
        r.raise_for_status()
        out = []
        for row in r.json() or []:
            if (row.get("currency") or "").upper() != "USD" and (row.get("country") or "").upper() != "US":
                continue
            ts = _parse_ts(str(row.get("date") or ""))
            if ts is None:
                continue
            title = str(row.get("event") or "")
            out.append(Event(ts, title, _impact(row.get("impact") or "", title), "USD",
                             _s(row.get("estimate")), _s(row.get("previous")), _s(row.get("actual"))))
        return out

    async def _te(self, d1, d2) -> list[Event]:
        r = await self.client.get(
            f"https://api.tradingeconomics.com/calendar/country/united%20states/{d1.isoformat()}/{d2.isoformat()}",
            params={"c": self.te_key, "f": "json"})
        r.raise_for_status()
        out = []
        for row in r.json() or []:
            ts = _parse_ts(str(row.get("Date") or ""))
            if ts is None:
                continue
            title = str(row.get("Event") or row.get("Category") or "")
            out.append(Event(ts, title, _impact(row.get("Importance") or "", title), "USD",
                             _s(row.get("Forecast")), _s(row.get("Previous")), _s(row.get("Actual"))))
        return out

    async def run(self, every_s: float) -> None:
        while True:
            await self.refresh()
            await asyncio.sleep(every_s)

    # ------------------------------------------------------------------
    def risk(self, now: float | None = None) -> dict:
        """Current news risk. HIGH = high-impact event within warn window (or just released)."""
        now = now or time.time()
        level, ev, blocked, block_from = "NONE", None, False, None
        for e in self.events:
            dt = e.ts - now
            if e.impact == "HIGH" and -self.block <= dt <= self.warn:
                level, ev = "HIGH", e
                if abs(dt) <= self.block:
                    blocked, block_from = True, e.ts - self.block
                break
            if e.impact == "MEDIUM" and 0 <= dt <= 30 * 60 and level == "NONE":
                level, ev = "MEDIUM", e
        return {
            "level": level, "event": ev.title if ev else None, "event_ts": ev.ts if ev else None,
            "in_minutes": int((ev.ts - now) // 60) if ev else None, "entries_blocked": blocked,
            "block_from": block_from,
        }

    def upcoming(self, now: float | None = None, limit: int = 8) -> list[Event]:
        now = now or time.time()
        return [e for e in self.events if e.ts >= now - self.block and e.impact in ("HIGH", "MEDIUM")][:limit]
