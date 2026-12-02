"""One Twelve Data /price call (1 credit) to confirm the key works for XAU/USD on your plan.

    export TWELVEDATA_API_KEY=...   then   make check-feed
"""
import asyncio
import os
import sys

from app.data.adapters.base import AdapterError
from app.data.adapters.twelvedata import TwelveDataREST


async def main() -> int:
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        print("set TWELVEDATA_API_KEY in the environment first")
        return 2
    rest = TwelveDataREST(key, "https://api.twelvedata.com", "XAU/USD")
    try:
        print(f"OK  XAU/USD = {await rest.price():.2f}  (key accepted, symbol available on this plan)")
        return 0
    except AdapterError as e:
        print(f"FAILED: {e}  → check the key, or whether XAU/USD is included in your Twelve Data plan")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
