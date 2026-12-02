"""Can YOUR Twelve Data key stream XAU/USD over WebSocket? (free/Grow plans: trial symbols only)

    make check-ws        → prints the first live ticks, or the exact refusal from Twelve Data
"""
import asyncio
import os
import sys
import time

from app.data.adapters.base import AdapterError
from app.data.adapters.twelvedata import TwelveDataWS


async def main() -> int:
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        print("set TWELVEDATA_API_KEY in the environment first")
        return 2
    ws = TwelveDataWS(key, "wss://ws.twelvedata.com/v1/quotes/price", "XAU/USD")
    n, t0 = 0, time.time()
    try:
        async with asyncio.timeout(25):
            async for t in ws.stream():
                n += 1
                print(f"tick {n}: {t.mid:.2f}  ({time.strftime('%H:%M:%S', time.localtime(t.ts))})")
                if n >= 3:
                    break
    except TimeoutError:
        pass
    except AdapterError as e:
        print(f"NO: Twelve Data refused XAU/USD streaming for this key: {e}")
        print("→ keep FEEDS=[\"twelvedata_poll\"] (3-min updates) or upgrade to Pro for WebSocket.")
        return 1
    if n:
        print(f"YES: {n} live ticks in {time.time() - t0:.0f}s. Set FEEDS=[\"twelvedata_ws\",\"twelvedata_poll\"] in backend/.env")
        return 0
    print("Connected but no ticks within 25 s (market closed or symbol not streamed on this plan).")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
