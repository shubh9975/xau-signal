"""OANDA history downloader (paging, resume, retries) and the CSV → backtest path. No network, no keys."""
import asyncio
import csv

import httpx
import pytest

from app.data.adapters.mock import MockHistory, MockMarket
from app.engine.entities import TF
from backtest.download_oanda import download
from backtest.runner import MOCK_END_TS, load_csv, run

START = 1_790_000_100 // 300 * 300


def fake_oanda(total_bars: int, page: int = 4000, fail_first: bool = False):
    calls = {"n": 0, "params": []}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        calls["params"].append(dict(req.url.params))
        assert req.headers["authorization"] == "Bearer tok"
        assert req.url.params["alignmentTimezone"] == "UTC" and req.url.params["price"] == "M"
        if fail_first and calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        frm = int(req.url.params["from"])
        rows = []
        for i in range(page):
            t = frm + i * 300
            if t >= START + total_bars * 300:
                break
            rows.append({"time": f"{t}.000000000", "complete": True,
                         "mid": {"o": "4000", "h": "4001", "l": "3999", "c": "4000.5"}})
        if rows and rows[-1]["time"].startswith(str(START + (total_bars - 1) * 300)):
            rows[-1]["complete"] = False                       # forming bar must be skipped
        return httpx.Response(200, json={"candles": rows})
    return calls, httpx.Client(transport=httpx.MockTransport(handler))


def test_downloader_pages_skips_forming_bar_and_resumes(tmp_path):
    out = tmp_path / "xau.csv"
    now = START + 10_000 * 300
    calls, client = fake_oanda(10_000, fail_first=True)
    n = download(out, months=1, token="tok", client=client, now=now, pause_s=0)
    window_start = int(now - 30.44 * 86400) // 300 * 300            # --months 1 = the last 30.44 days only
    assert n == (START + 10_000 * 300 - window_start) // 300 - 1   # every bar in the window, minus the forming one
    assert calls["n"] >= 4                                         # 1 retried 429 + ≥3 pages
    rows = list(csv.reader(out.open()))
    assert rows[0] == ["t", "o", "h", "l", "c"]
    ts = [int(r[0]) for r in rows[1:]]
    assert ts == sorted(set(ts)) and all(b - a == 300 for a, b in zip(ts, ts[1:]))
    # nothing new yet → no request at all
    calls_idle, client_idle = fake_oanda(10_000)
    assert download(out, months=1, token="tok", client=client_idle, now=now, pause_s=0) == 0
    assert calls_idle["n"] == 0
    # 50 bars later: resume asks only for bars after the last one saved, and fills them without gaps
    calls2, client2 = fake_oanda(10_050)
    assert download(out, months=1, token="tok", client=client2, now=START + 10_050 * 300, pause_s=0) == 50
    assert int(calls2["params"][0]["from"]) == ts[-1] + 300
    ts2 = [int(r[0]) for r in list(csv.reader(out.open()))[1:]]
    assert all(b - a == 300 for a, b in zip(ts2, ts2[1:]))


def test_downloader_stops_on_bad_token(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})))
    with pytest.raises(SystemExit, match="OANDA_API_TOKEN"):
        download(tmp_path / "x.csv", months=1, token="tok", client=client, now=START + 10_000, pause_s=0)


def test_csv_feeds_the_backtest(tmp_path):
    m5 = asyncio.run(MockHistory(MockMarket(seed=3), days=40, end_ts=MOCK_END_TS).fetch(TF.M5, 10**7))
    p = tmp_path / "m5.csv"
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "o", "h", "l", "c"])
        w.writerows([[c.ts, c.o, c.h, c.l, c.c] for c in m5])
    loaded = load_csv(str(p))
    assert len(loaded) == len(m5) and loaded[0].ts == m5[0].ts
    rep = run(loaded, warmup_days=35)
    assert rep["steps"] > 0 and "summary" in rep


def test_calibration_guards_and_bundled_default(tmp_path, monkeypatch):
    import json, sys
    import pytest
    from backtest import calibrate
    from app.engine.confluence import Calibrator
    trades = [{"outcome": "TP1", "raw_score": 40 + i % 50, "r_multiple": 1 if i % 3 else -1} for i in range(60)]
    rep = tmp_path / "r.json"
    rep.write_text(json.dumps({"trades": trades, "config": {"data": "MOCK random-walk", "invalidate_on_close_inside": False}}))
    out = tmp_path / "cal.json"
    monkeypatch.setattr(sys, "argv", ["calibrate", str(rep), "--out", str(out)])
    with pytest.raises(SystemExit, match="MOCK"):
        calibrate.main()                                              # mock data never becomes a shipped calibration
    monkeypatch.setattr(sys, "argv", ["calibrate", str(rep), "--out", str(out), "--allow-mock"])
    with pytest.raises(SystemExit, match=">= 150"):
        calibrate.main()                                              # too few trades
    monkeypatch.setattr(sys, "argv", ["calibrate", str(rep), "--out", str(out), "--allow-mock", "--min-samples", "30"])
    calibrate.main()
    cal = json.loads(out.read_text())
    assert cal["samples"] == 60 and cal["source"].startswith("MOCK") and cal["early_exit"] is False
    assert Calibrator.load(str(out)).active and not Calibrator.load("off").active
    monkeypatch.setattr(Calibrator, "BUNDLED", out)
    assert Calibrator.load("").active                                 # empty setting → bundled file
    monkeypatch.setattr(Calibrator, "BUNDLED", tmp_path / "missing.json")
    assert not Calibrator.load("").active


def test_twelvedata_downloader_pages_back_resumes_and_skips_forming_bar(tmp_path):
    import httpx
    from datetime import datetime, timezone
    from backtest.download_twelvedata import download
    now = 1_790_000_000 - 1_790_000_000 % 300 + 100       # 100 s into a forming bar
    first = now - 100 - 300 * 12000                        # provider has 12000 bars

    calls = []

    def handler(req):
        p = dict(req.url.params)
        assert p["apikey"] == "k" and p["interval"] == "5min" and p["timezone"] == "UTC"
        end = int(datetime.strptime(p["end_date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
        calls.append(end)
        ts = [t for t in range(first, end + 1, 300)][-int(p["outputsize"]):]
        if not ts:
            return httpx.Response(400, json={"status": "error", "code": 400, "message": "No data is available"})
        vals = [{"datetime": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                 "open": "1", "high": "2", "low": "0.5", "close": "1.5"} for t in ts]
        return httpx.Response(200, json={"values": vals, "status": "ok"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = tmp_path / "x.csv"
    assert download(out, 24, "k", client=client, now=now, pace=False) == 12000
    rows = out.read_text().splitlines()
    assert rows[0] == "t,o,h,l,c" and len(rows) == 12001
    assert int(rows[-1].split(",")[0]) == now - 100 - 300    # forming bar excluded
    calls.clear()
    assert download(out, 24, "k", client=client, now=now, pace=False) == 0
    assert len(calls) <= 3                                   # resume: nothing re-downloaded


def test_twelvedata_downloader_bad_key(tmp_path):
    import httpx
    import pytest
    from backtest.download_twelvedata import download
    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"status": "error", "code": 401, "message": "invalid api key"})))
    with pytest.raises(SystemExit, match="refused the key"):
        download(tmp_path / "x.csv", 1, "bad", client=client, pace=False)
