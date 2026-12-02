# Start here: XAU/USD Signal Terminal (PAPER only)

This zip never contains `backend/.env`: that file holds your Twelve Data API key and stays on your Mac only.

## First time on this Mac (or a new version)

1. Unzip it in the same place as before, over your current folder (your backend/.env is kept: the zip
   has none, so nothing overwrites it). Example for your Mac:
   ```
   cd ~/Downloads/GD/shubh && unzip -o xau-signal-v5.12.zip && cd xau-signal
   grep APP_VERSION backend/app/models/schemas.py
   ```
2. Unzipped somewhere new instead? Copy your key file from the old folder:
   ```
   cp <old folder>/xau-signal/backend/.env backend/.env
   ```
3. Start:
   ```
   ./start.sh
   ```
   If there is no key yet, it asks: paste your Twelve Data key (twelvedata.com → API keys) and press Enter.
   Nothing shows while you paste. It then prints:
   ```
   FEEDS=["twelvedata_bars"]
   TWELVEDATA_PLAN=basic
   ALLOW_MOCK_FALLBACK=false
   TWELVEDATA_API_KEY=(set, 32 characters)
   ```
4. Check it is live (new Terminal tab, Cmd-T):
   ```
   cd ~/Downloads/GD/shubh/xau-signal && make doctor
   ```
   It must say `LIVE: real XAU/USD from twelvedata_bars`. The header in the browser shows the version and
   `CLOSED 5m BARS`, with no `DEMO DATA · NOT LIVE` badge.

## What backend/.env must contain (setup_env.sh writes it for you)

```
FEEDS=["twelvedata_bars"]
TWELVEDATA_API_KEY=<your key, 32 characters>
TWELVEDATA_PLAN=basic
ALLOW_MOCK_FALLBACK=false
```
Exact name `.env` (nothing after it), inside the `backend` folder.

## Change the key

```
rm backend/.env && ./start.sh
```

## Never

- Paste the key in a chat, an email or a screenshot.
- Share `backend/.env` or put it in a zip.

## Useful commands

| Command | What it does |
|---|---|
| `./start.sh` | install (first time), build, run on http://localhost:8000 |
| `make doctor` | is it live? which version is running? what to fix |
| `make zone-truth` | engine zones vs your marked zones on real bars (4 credits) |
| `make zone-truth-offline` | same on the bars the last run saved (0 credits) |
| `make demo` | fake data on purpose (never live) |
