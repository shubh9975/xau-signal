# XAUUSD Signal Terminal: local workflow. Run `make help`.
# macOS / Linux. On Windows use the commands in docs/LOCAL_TESTING.md directly (or WSL).

PY      := backend/.venv/bin/python
API     ?= http://localhost:8000
MODE    ?= intraday
SIDE    ?= BUY
MONTHS ?= 24
CSV     ?= data/xau_m5.csv

.PHONY: start help setup test dev dev-backend dev-frontend watch test-signal doctor demo zone-truth zone-truth-offline check-ws drill-disconnect \
        backtest-mock download download-oanda check-feed hack-stats pattern-stats backtest calibrate fixture clean

start:           ## ONE command: install if needed, build dashboard, run on http://localhost:8000
	./start.sh

help:            ## list commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-17s %s\n", $$1, $$2}'

setup:           ## create backend venv + install deps, install frontend deps, copy .env files
	cd backend && python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements-dev.txt
	cd backend && [ -f .env ] || cp .env.example .env
	cd frontend && npm ci --no-audit --no-fund && ([ -f .env ] || cp .env.example .env)
	@echo "setup done → make test, then make dev"

test:            ## all backend + frontend tests, typecheck and build
	cd backend && .venv/bin/python -m pytest -q
	cd frontend && npm test && npm run build

dev-backend:     ## API + worker on the mock feed, dev tools on (http://localhost:8000/docs)
	cd backend && DEV_TOOLS=true FEEDS='["mock"]' .venv/bin/uvicorn app.main:app --reload --port 8000

dev-frontend:    ## dashboard (http://localhost:3000)
	cd frontend && npm run dev

dev:             ## backend + frontend together (Ctrl-C stops both)
	$(MAKE) -j2 dev-backend dev-frontend

watch:           ## print the live WebSocket stream in this terminal (MODE=scalp|intraday|swing)
	cd backend && .venv/bin/python -m scripts.ws_watch --url $(subst http,ws,$(API)) --mode $(MODE) --seconds 60

test-signal:     ## send a TEST alert through the real broadcaster (SIDE=BUY|SELL, MODE=…)
	curl -s -X POST "$(API)/api/v1/dev/test-signal?side=$(SIDE)&mode=$(MODE)" | python3 -m json.tool

drill-disconnect: ## backend whose mock feed drops every 20 s (watch RECONNECTING / recovery)
	cd backend && DEV_TOOLS=true FEEDS='["mock"]' MOCK_FAIL_EVERY_S=20 .venv/bin/uvicorn app.main:app --port 8000

backtest-mock:   ## 90-day mock backtest, early exit OFF vs ON (pipeline check only, not edge)
	cd backend && .venv/bin/python -m backtest.runner --mock-days 90 --compare

download:        ## download Twelve Data M5 history (TWELVEDATA_API_KEY in env; MONTHS=24)
	cd backend && .venv/bin/python -m backtest.download_twelvedata --months $(MONTHS) --out ../$(CSV)

download-oanda:  ## optional: OANDA M5 history (OANDA_API_TOKEN in env)
	cd backend && .venv/bin/python -m backtest.download_oanda --months $(MONTHS) --out ../$(CSV)

hack-stats:      ## E10 hack-candle hit rate on H1/H4/D1/W1 vs base rate (CSV=…)
	cd backend && .venv/bin/python -m backtest.hack_stats $(if $(wildcard $(CSV)),--csv ../$(CSV),)

pattern-stats:   ## Hack + X-setup stats per TF (M5…D1), last 6/12 months, with --sweep (CSV=…)
	cd backend && .venv/bin/python -m backtest.pattern_stats --csv ../$(CSV) --sweep

doctor:          ## why demo data / old build? prints config + the running server's version (0 credits)
	@test -x backend/.venv/bin/python || { echo "Not installed in this folder yet: run ./start.sh here first (it installs the app)."; exit 1; }
	cd backend && .venv/bin/python -m scripts.doctor

zone-truth:      ## compare engine zones with YOUR marked zones on real Twelve Data bars (4 credits)
	cd backend && TWELVEDATA_API_KEY=$$(grep ^TWELVEDATA_API_KEY .env | cut -d= -f2) .venv/bin/python -m scripts.zone_truth

demo:            ## EXPLICIT demo run on fake data (never live): mock feed, NOT LIVE badge on screen
	cd backend && FEEDS='["mock"]' ALLOW_MOCK_FALLBACK=true .venv/bin/uvicorn app.main:app --port 8000

zone-truth-offline: ## same report on the bars the last zone-truth run saved (0 credits)
	cd backend && .venv/bin/python -m scripts.zone_truth --offline

check-ws:        ## can your Twelve Data key STREAM XAU/USD over WebSocket? (reads backend/.env)
	cd backend && TWELVEDATA_API_KEY=$$(grep ^TWELVEDATA_API_KEY .env | cut -d= -f2) .venv/bin/python -m scripts.check_ws

check-feed:      ## one live Twelve Data price call with your key (1 credit)
	cd backend && .venv/bin/python -m scripts.check_feed

backtest:        ## real-data backtest on $(CSV), early exit OFF vs ON
	cd backend && .venv/bin/python -m backtest.runner --csv ../$(CSV) --compare --out backtest/report.json

calibrate:       ## fit confidence calibration (OFF report) → backend/app/calibration/calibration.json (ships in the Docker image)
	cd backend && .venv/bin/python -m backtest.calibrate backtest/report.invalidate_off.json --out app/calibration/calibration.json

fixture:         ## rebuild the ?replay=reference dashboard fixture from the engine
	cd backend && .venv/bin/python -m scripts.make_reference_fixture ../frontend/public/fixtures/reference.json

clean:           ## remove build/test artefacts (keeps data/ and .env files)
	rm -rf frontend/dist backend/.pytest_cache && find backend -name __pycache__ -type d -prune -exec rm -rf {} +
