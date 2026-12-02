"""Headless worker for split deployments (ROLE=worker): feed → candles → engine → Redis.

    python -m app.worker_main
Run exactly ONE worker. API instances (ROLE=api) read snapshots/alerts from the same REDIS_URL.
"""
from __future__ import annotations

import asyncio
import logging
import signal

from app.config import get_settings
from app.core.cache import Store
from app.core.observability import setup_logging
from app.workers.engine_runner import EngineRunner


async def main() -> None:
    s = get_settings()
    setup_logging(s.log_level)
    from app.main import _check_production
    _check_production(s)                    # same safety checks as the API (no mock data in prod, keys set)
    if not s.redis_url:
        raise SystemExit("REDIS_URL is required for a standalone worker")
    store = Store(s.redis_url)
    runner = EngineRunner(s, store)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await runner.start()
    logging.getLogger("worker").info("worker running; feeds=%s", s.feeds)
    await stop.wait()
    await runner.stop()


if __name__ == "__main__":
    asyncio.run(main())
