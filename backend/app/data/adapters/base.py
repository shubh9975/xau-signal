"""Swappable market-data adapter interfaces."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from app.engine.entities import Candle, TF

from ..ticks import Tick


class AdapterError(Exception):
    """Recoverable feed failure: the feed manager backs off and/or fails over."""


class FatalAdapterError(AdapterError):
    """Configuration problem (bad API key, plan lacks access). Circuit stays open longer."""


class RateLimited(AdapterError):
    def __init__(self, msg: str, retry_after: float = 60.0):
        super().__init__(msg)
        self.retry_after = retry_after


class TickSource(ABC):
    name: str = "base"
    is_mock: bool = False

    @abstractmethod
    def stream(self) -> AsyncIterator[Tick]:
        """Yield ticks forever. Raise AdapterError on failure; the caller reconnects."""

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


class HistorySource(ABC):
    name: str = "base"

    @abstractmethod
    async def fetch(self, tf: TF, bars: int) -> list[Candle]:
        """Closed candles only (the still-forming bar must be dropped), ascending."""
