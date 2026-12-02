"""Watch the live stream from a terminal (no browser needed).

    python -m scripts.ws_watch                     # ws://localhost:8000, intraday
    python -m scripts.ws_watch --mode scalp --seconds 60
    python -m scripts.ws_watch --url wss://api.yourdomain.com --token "$JWT"
Prints one line per tick (throttled to 1/s), snapshot, feed status change and alert.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time

import websockets


async def main(url: str, mode: str, seconds: float, token: str | None) -> None:
    async with websockets.connect(f"{url.rstrip('/')}/ws/v1/stream?mode={mode}", open_timeout=10) as ws:
        if token:
            await ws.send(json.dumps({"action": "auth", "token": token}))
        end, last_tick, counts = time.time() + seconds, 0.0, {}
        print(f"connected to {url} (mode={mode}); watching {seconds:.0f}s …")
        while time.time() < end:
            try:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.time())))
            except asyncio.TimeoutError:
                break
            t, d = m["type"], m["data"]
            counts[t] = counts.get(t, 0) + 1
            stamp = time.strftime("%H:%M:%S")
            if t == "tick" and time.time() - last_tick >= 1:
                last_tick = time.time()
                print(f"{stamp} tick      {d['mid']:.2f}  src={d['source']}")
            elif t == "snapshot":
                s = d["setup"]
                print(f"{stamp} snapshot  {d['mode']:<8} {d['bias']['direction']:<8} {d['bias']['confidence']:>3}%  "
                      f"{s['state']:<30} zones={len(d['zones'])} status={d['data_status']} mock={d['is_mock']}")
            elif t == "feed_status":
                print(f"{stamp} feed      {d['status']} via {d['source']} {d['message']}")
            elif t == "signal":
                tag = " [TEST]" if d.get("test") else ""
                print(f"{stamp} SIGNAL{tag}  {d['event']} {d['status']} {d['side']} {d['mode']} entry={d['entry']} "
                      f"sl={d['sl']} tp1={d['tp1']} touch#{d['zone_touch_n']} latency={d['latency_ms']}ms")
            elif t == "auth_ok":
                print(f"{stamp} auth ok   sub={d['sub']} plan={d['plan']}")
        print("message counts:", counts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://localhost:8000")
    ap.add_argument("--mode", default="intraday", choices=["scalp", "intraday", "swing"])
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--token")
    a = ap.parse_args()
    asyncio.run(main(a.url, a.mode, a.seconds, a.token))
