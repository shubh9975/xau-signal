#!/bin/bash
# One command: install (first time), build the dashboard, start the app on http://localhost:8000
set -e
cd "$(dirname "$0")"
if [ ! -f backend/.env ] || ! grep -qE '^TWELVEDATA_API_KEY=[^[:space:]#]+' backend/.env; then
  echo "No Twelve Data key in backend/.env yet: setting it up now (one time)."
  ./setup_env.sh || exit 1
fi
if [ ! -x backend/.venv/bin/uvicorn ]; then
  echo "First run: installing (2-3 min)…"
  (cd backend && python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements-dev.txt)
fi
if [ ! -d frontend/node_modules ]; then (cd frontend && npm ci --no-audit --no-fund); fi
[ -f frontend/.env ] || cp frontend/.env.example frontend/.env
echo "Building the dashboard…"
(cd frontend && npm run build >/dev/null)
lsof -ti:8000 | xargs kill 2>/dev/null || true
(sleep 5; open http://localhost:8000 2>/dev/null || true) &
echo "Starting v$(grep -o 'APP_VERSION = "[0-9.]*"' backend/app/models/schemas.py | cut -d\" -f2) from $(pwd) on http://localhost:8000  (Ctrl-C to stop)"
# LIVE ONLY: ./start.sh never shows demo data, whatever backend/.env says (demo = `make demo`, nothing else).
# If FEEDS / the key are not set for live data, the app stops with the exact lines to fix on screen.
export ALLOW_MOCK_FALLBACK=false
if grep -qE '^FEEDS=.*mock' backend/.env || ! grep -qE '^TWELVEDATA_API_KEY=[^[:space:]#]+' backend/.env; then
  echo ""
  echo "!! backend/.env is not set for LIVE data. It must contain these lines (your own key on the 2nd):"
  echo '     FEEDS=["twelvedata_bars"]'
  echo '     TWELVEDATA_API_KEY=<your key>'
  echo '     TWELVEDATA_PLAN=basic'
  echo '     ALLOW_MOCK_FALLBACK=false'
  echo "   The app will start and show this on screen instead of a chart."
  echo ""
fi
cd backend && exec .venv/bin/uvicorn app.main:app --port 8000
