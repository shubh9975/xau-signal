#!/bin/bash
# Creates backend/.env for LIVE data on THIS Mac. Asks for your Twelve Data key with hidden typing;
# the key goes only into backend/.env (never printed, never logged, never in a zip).
set -e
umask 077                      # every file written here (including the temp copy) is private
cd "$(dirname "$0")"
ENV=backend/.env
if [ -f "$ENV" ] && grep -qE '^TWELVEDATA_API_KEY=[^[:space:]#]+' "$ENV"; then
  echo "backend/.env already has a key. Setting the live lines only."
else
  [ -f "$ENV" ] || cp backend/.env.example "$ENV"
  echo "Paste your Twelve Data API key (from twelvedata.com → API keys), then press Enter."
  echo "(Nothing will show while you paste: that is normal.)"
  read -rs KEY
  KEY="$(printf '%s' "$KEY" | tr -d '[:space:]')"
  if [ ${#KEY} -ne 32 ]; then
    echo "That key has ${#KEY} characters; Twelve Data keys have 32. Nothing saved. Run ./setup_env.sh again."
    exit 1
  fi
  if grep -q '^TWELVEDATA_API_KEY=' "$ENV"; then
    # the key goes to awk through its environment, never as an argument (arguments show up in `ps`)
    XAU_KEY="$KEY" awk '/^TWELVEDATA_API_KEY=/{print "TWELVEDATA_API_KEY=" ENVIRON["XAU_KEY"]; next} {print}' "$ENV" > "$ENV.tmp"
    mv "$ENV.tmp" "$ENV"
  else
    printf 'TWELVEDATA_API_KEY=%s\n' "$KEY" >> "$ENV"
  fi
  unset KEY
fi
set_line() { if grep -q "^$1=" "$ENV"; then sed -i '' "s|^$1=.*|$1=$2|" "$ENV" 2>/dev/null || sed -i "s|^$1=.*|$1=$2|" "$ENV"; else echo "$1=$2" >> "$ENV"; fi; }
set_line FEEDS '["twelvedata_bars"]'
set_line TWELVEDATA_PLAN basic
set_line ALLOW_MOCK_FALLBACK false
chmod 600 "$ENV"
echo "Saved backend/.env for LIVE data:"
grep -E '^(FEEDS|TWELVEDATA_PLAN|ALLOW_MOCK_FALLBACK)=' "$ENV" | sed 's/^/  /'
echo "  TWELVEDATA_API_KEY=(set, $(grep '^TWELVEDATA_API_KEY=' "$ENV" | cut -d= -f2 | tr -d '\n' | wc -c | tr -d ' ') characters)"
