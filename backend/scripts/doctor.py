"""Why is the app on demo data / an old build?   →   make doctor

Prints (never the key itself): this folder's version, what backend/.env sets, and what the server
running on localhost:8000 reports. 0 API credits.
"""
import json
import sys
import urllib.request
from pathlib import Path

from app.config import Settings, live_config_error
from app.models.schemas import APP_VERSION


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    env = Path(__file__).resolve().parents[1] / ".env"
    print(f"folder        : {root}")
    print(f"code version  : v{APP_VERSION}")
    print(f"backend/.env  : {'found' if env.exists() else 'MISSING (copy backend/.env.example)'}")
    s = Settings()
    key = s.twelvedata_api_key
    print(f"FEEDS         : {s.feeds}")
    print(f"API key       : {'set, ' + str(len(key)) + ' characters' if key else 'MISSING'}")
    print(f"plan          : {s.twelvedata_plan}")
    news_key = {"fmp": s.fmp_api_key, "tradingeconomics": s.tradingeconomics_api_key}.get(s.news_provider, "")
    print(f"news embargo  : {'ON (' + s.news_provider + ', ±' + str(s.news_block_window_min) + ' min)' if news_key else 'OFF (no NEWS_PROVIDER key)'}")
    dist = root / "frontend" / "dist" / "index.html"
    print(f"dashboard     : {'built' if dist.exists() else 'NOT built (./start.sh builds it)'}")
    problems = []
    cfg_err = live_config_error(s)
    if cfg_err:
        problems.append(cfg_err)
    if s.allow_mock_fallback:
        problems.append("ALLOW_MOCK_FALLBACK=true lets the app show DEMO DATA: set ALLOW_MOCK_FALLBACK=false")
    if s.feeds == ["mock"]:
        problems.append('FEEDS is ["mock"] → the app will not start (demo data only with make demo). Set FEEDS=["twelvedata_bars"].')
    if any(f.startswith("twelvedata") for f in s.feeds) and not key:
        problems.append("TWELVEDATA_API_KEY is empty → the app will not start. Put your own key in backend/.env.")
    if key and len(key) != 32:
        problems.append(f"the key has {len(key)} characters; Twelve Data keys have 32 (typo or a space?)")
    try:
        with urllib.request.urlopen("http://localhost:8000/api/v1/status", timeout=3) as r:
            st = json.load(r)
        v = st.get("app_version", "unknown (older than v5.5)")
        print(f"running server: v{v}  status {st.get('status')}  source {st.get('source')}  demo {st.get('is_mock')}")
        cr = st.get("credits")
        if cr:
            print(f"  credits     : {cr['used']}/{cr['budget'] or '∞'} Twelve Data calls today (resets 05:30 IST)")
        if st.get("status") == "NOT_CONFIGURED":
            problems.append("the running server refused to start the feed (see FIX above), then restart ./start.sh")
        elif st.get("status") == "LIVE" and not st.get("is_mock") and not st.get("demo_reason"):
            print(f"  LIVE        : real XAU/USD from {st.get('source')} (no NOT LIVE badge)")
        elif st.get("status") == "MARKET_CLOSED" and not st.get("is_mock"):
            print("  LIVE feed   : configured; gold market is closed right now")
        if st.get("demo_reason"):
            print(f"  NOT LIVE    : {st['demo_reason']}")
        if v != APP_VERSION:
            problems.append(f"the server on :8000 is v{v}, this folder is v{APP_VERSION}: stop it (Ctrl-C) and run "
                            f"./start.sh from {root}")
    except OSError:
        print("running server: none on localhost:8000")
    print()
    if problems:
        print("FIX:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("OK: config looks right.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
