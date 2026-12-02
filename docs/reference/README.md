# Visual references

Screenshots used to check that the app reads the market the way the user does. They are **not** loaded at runtime and the Docker image
copies only `backend/app` and `backend/backtest`, so nothing here ships. Never put API keys, account numbers or broker data in this folder.

## liquidity_sweep_m5_xauusd_2026-11-24.jpeg

XAUUSD **M5**, 24 Nov 2026, taken from a phone chart (broker prices, so a few cents off the Twelve Data feed).
Circled: the sell-side liquidity grab at the right edge, around **3,619-3,624**.

What it shows, read off the price axis (about +/- $0.30):
- a swing low near **3,621.0** (the cluster of lows left of centre),
- a sharp rally to roughly **3,646-3,647** and a full retrace,
- a wick down to about **3,619.8** (below that swing low, a poke of about $1.2),
- the newest candle (still forming in the screenshot, header O 3,621.17 H 3,624.11 L 3,620.66 C 3,623.15) reclaiming the level.

How the engine should treat it (`backend/tests/test_sweeps_per_tf_v5257.py`, `m5_reference_candles`):
- a **bullish M5 sweep** of the 3,621 low, confirmed only when the reclaiming candle has CLOSED (the engine never acts on a forming bar),
- context only: it never creates a trade, an entry or a COUNTS slot.

The candles in that test are an approximate reconstruction from this picture, not provider data, and the test asserts only the shape
(side, timeframe, level within $1, closed-candle rule), never exact prices.
