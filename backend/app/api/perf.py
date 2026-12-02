"""Performance: win rate / expectancy from the paper-trade journal (forward test) or the last backtest report.

GET  /api/v1/performance?source=journal|backtest&days=0|1|7|30
POST /api/v1/performance/backtest?months=3   (development only) download Twelve Data M5 + replay
GET  /api/v1/performance/backtest/status
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
import time
from calendar import timegm
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.context.market_hours import bar_in_closed_market
from app.core.auth import require_user
from app.engine.channels import CHANNEL_TFS
from app.engine.entities import TF

BACKEND = Path(__file__).resolve().parent.parent.parent
REPORT = BACKEND / "backtest" / "report.json"
DATA_CSV = BACKEND.parent / "data" / "xau_m5.csv"
_BASE = {"structure", "zone", "trigger", "rr", "pattern"}
TAGS = {"round": "Round $100 (Z17)", "sd_base": "RBR/DBD base (Z18)", "htf_combo": "H1/H4 combo (Z19)",
        "hack": "Hack (E10)", "xset": "X-setup (E11)", "flip": "Flip retest (Z7)", "m5_hns": "M5 H&S (P6)",
        "htf_pin": "HTF agrees (E12)", "low_liq": "Low liquidity (G1)"}

SHADOW_LIST_MAX = 50                                          # recent shadow trades returned for the audit view

router = APIRouter(prefix="/api/v1/performance", dependencies=[Depends(require_user)])
dev_router = APIRouter(prefix="/api/v1/performance", dependencies=[Depends(require_user)])
_job: dict = {"state": "idle", "message": "", "started": None, "finished": None}


def _f(x, d=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def journal_rows(path: str) -> list[dict]:
    if not path or not os.path.exists(path):
        return []
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            try:
                ts = timegm(time.strptime(r["opened_utc"], "%Y-%m-%d %H:%M"))
            except (KeyError, ValueError):
                continue
            out.append({"ts": ts, "mode": r.get("mode", ""), "side": r.get("side", ""), "entry": _f(r.get("entry")),
                        "sl": _f(r.get("sl")), "tp1": _f(r.get("tp1")), "outcome": r.get("outcome", ""),
                        "r": _f(r.get("r")), "kind": r.get("trigger_kind", ""), "zone_tf": r.get("zone_tf", ""),
                        "tags": [t for t in (r.get("rules") or "").split() if t in TAGS]})
    return out


def backtest_rows(path: Path | None = None) -> tuple[list[dict], dict]:
    path = REPORT if path is None else path          # resolved at CALL time so tests can monkeypatch REPORT
    if not path.exists():
        return [], {}
    rep = json.loads(path.read_text())
    rows = [{"ts": t["trigger_ts"], "mode": t["mode"], "side": t["side"], "entry": t["entry"], "sl": t["sl"],
             "tp1": t["tp1"], "outcome": t["outcome"], "r": t["r_multiple"], "kind": t.get("trigger_kind", ""),
             "zone_tf": t.get("zone_tf", ""),
             "tags": [k for k, v in (t.get("comps") or {}).items() if v and k not in _BASE and k in TAGS]}
            for t in rep.get("trades", [])]
    return rows, {"data": (rep.get("config") or {}).get("data", ""), "generated": path.stat().st_mtime}


def level_rows(views: list[dict]) -> list[dict]:
    """Level / pin-candle paper trades (paper_tracker views) in the same row shape as journal rows."""
    return [{"ts": v["opened_ts"], "mode": "level", "side": v["side"], "entry": v["entry"], "sl": v["sl"], "tp1": v["tp1"],
             "tp2": v["tp2"], "outcome": "OPEN" if v["open"] else v["status"], "r": v["r"], "kind": v["kind"],
             "zone_tf": v["tf"], "tags": [], "trigger_type": v["trigger_type"], "rr1": v["rr1"], "rr2": v["rr2"],
             "rr_warning": v["rr_warning"], "risk_usd": v["risk_usd"], "pnl_usd": v["pnl_usd"],
             "pnl_pips": v["pnl_pips"], "mfe_usd": v["mfe_usd"], "mfe_pips": v["mfe_pips"], "mae_usd": v["mae_usd"],
             "mae_points": v.get("mae_points", v["mae_usd"]), "sl_structural_usd": v.get("sl_structural_usd"),
             "id": v["id"], "closed_ts": v["closed_ts"]} for v in views]


def _bucket(rows: list[dict]) -> dict:
    closed = [r for r in rows if r["outcome"] != "OPEN"]
    wins = sum(1 for r in closed if r["r"] > 0)
    tot = sum(r["r"] for r in closed)
    eq, peak, dd = 0.0, 0.0, 0.0
    for r in sorted(closed, key=lambda x: x["ts"]):
        eq += r["r"]
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    usd = [r["pnl_usd"] if "pnl_usd" in r else r["r"] * (abs(r["entry"] - r["sl"]) or 0.0) for r in closed]
    eq_u, peak_u, dd_u = 0.0, 0.0, 0.0
    for r, u in sorted(zip(closed, usd), key=lambda x: x[0]["ts"]):
        eq_u += u
        peak_u = max(peak_u, eq_u)
        dd_u = min(dd_u, eq_u - peak_u)
    mfe = [r["mfe_usd"] for r in closed if "mfe_usd" in r]       # closed trades only: open ones are still moving
    return {"signals": len(rows), "closed": len(closed), "open": len(rows) - len(closed), "wins": wins,
            "total_usd": round(sum(usd), 2), "total_pips": round(sum(usd) / 0.10, 1),
            "avg_usd": round(sum(usd) / len(closed), 2) if closed else None, "max_dd_usd": round(dd_u, 2),
            "avg_mfe_usd": round(sum(mfe) / len(mfe), 2) if mfe else None,
            "max_mfe_usd": round(max(mfe), 2) if mfe else None,
            "win_rate": round(100 * wins / len(closed), 1) if closed else None,
            "avg_r": round(tot / len(closed), 3) if closed else None, "total_r": round(tot, 2),
            "max_dd_r": round(dd, 2),
            "outcomes": {k: sum(1 for r in closed if r["outcome"] == k) for k in ("TP1", "TP2", "SL", "INVALID", "EXP")}}


def summarize(rows: list[dict], days: int = 0, now: float | None = None) -> dict:
    now = now or time.time()
    if days > 0:
        rows = [r for r in rows if r["ts"] >= now - days * 86400]
    rows = sorted(rows, key=lambda r: r["ts"], reverse=True)
    return {"overall": _bucket(rows),
            "by_mode": {m: _bucket([r for r in rows if r["mode"] == m]) for m in ("scalp", "intraday", "swing", "level")},
            "by_trigger": {k: _bucket([r for r in rows if r["kind"] == k]) for k in sorted({r["kind"] for r in rows if r["kind"]})},
            "by_tag": {TAGS[t]: {"with": _bucket([r for r in rows if t in r["tags"]]),
                                 "without": _bucket([r for r in rows if t not in r["tags"]])}
                       for t in TAGS if any(t in r["tags"] for r in rows)},
            "recent": rows[:30]}


def build_summary(views: list[dict], days: int = 0, now: float | None = None) -> dict:
    """Signal & performance summary (v5.25.7), three books that are NEVER mixed:
      live            = the COUNTS book (counted signals, the 1/day slot)
      shadow_channel  = SHADOW book rows with trigger_type "channel_breakout" (counts=False)
      shadow_other    = every other SHADOW row (extra / sub-2:1 / over-cap / M1 sweep)
      shadow_channel_by_tf = v5.25.8: the shadow_channel rows split by CHANNEL timeframe (the ledger's `zone_tf`, not the M5 / M15 confirm `tf`),
                        every CHANNEL_TFS key present; a row with any other / blank value goes under "other", so the parts add up to the total
    Same bucket shape as the rest of /performance (signals, closed, open, wins, win_rate, avg_r, total_r ...)."""
    now = now or time.time()
    if days > 0:
        views = [v for v in views if v["opened_ts"] >= now - days * 86400]
    live = level_rows([v for v in views if v["book"] == "counts"])
    shadow = [v for v in views if v["book"] == "shadow"]
    channel = [v for v in shadow if v.get("trigger_type") == "channel_breakout"]
    by_tf: dict[str, list[dict]] = {tf.value: [] for tf in CHANNEL_TFS}
    for v in channel:
        key = v.get("zone_tf")
        by_tf.setdefault(key if key in by_tf else "other", []).append(v)
    return {"days": days,
            "live": _bucket(live),
            "shadow_channel": _bucket(level_rows(channel)),
            "shadow_channel_by_tf": {k: _bucket(level_rows(vs)) for k, vs in by_tf.items()},
            "shadow_other": _bucket(level_rows([v for v in shadow if v.get("trigger_type") != "channel_breakout"]))}


def level_views(s) -> list[dict]:
    """Closed (CSV) + active (state file) level/pin paper trades, both books."""
    from app.engine.paper_tracker import active_rows, closed_rows
    log = s.paper_level_log_path if s else os.environ.get("PAPER_LEVEL_LOG_PATH", "data/paper_level_trades.csv")
    st = s.paper_level_state_path if s else os.environ.get("PAPER_LEVEL_STATE_PATH", "data/paper_level_active.json")
    closed = closed_rows(log)
    done = {v["id"] for v in closed}
    return closed + [v for v in active_rows(st) if v["id"] not in done]


def from_closed_market(view: dict) -> bool:
    """The row's signal candle (the `tf` bar that closed at `opened_ts`) lay entirely outside trading hours: it came from the provider's
    flat weekend / break bars, not from the market. An unknown timeframe is never excluded."""
    try:
        seconds = TF(view.get("tf")).seconds
    except ValueError:
        return False
    return bar_in_closed_market(view["opened_ts"] - seconds, seconds)


def split_closed_market(views: list[dict]) -> tuple[list[dict], list[dict]]:
    """(rows that count in stats, rows from closed-market candles). Reporting only: the ledger is never edited."""
    shut = [v for v in views if from_closed_market(v)]
    ids = {v["id"] for v in shut}
    return [v for v in views if v["id"] not in ids], shut


def closed_market_report(views: list[dict]) -> dict:
    """The excluded rows on their own, ALL TIME (a period filter must not hide them), each book separate, newest first."""
    return {"total": len(views),
            "counts": _bucket(level_rows([v for v in views if v["book"] == "counts"])),
            "shadow": _bucket(level_rows([v for v in views if v["book"] == "shadow"])),
            "trades": sorted(views, key=lambda v: v["opened_ts"], reverse=True)}


@router.get("")
async def performance(request: Request, source: str = Query("journal", pattern="^(journal|backtest)$"),
                      days: int = Query(0, ge=0, le=3650), book: str = Query("counts", pattern="^(counts|shadow)$")):
    extra: dict = {}
    if source == "journal":
        s = request.app.state.settings if hasattr(request.app.state, "settings") else None
        path = s.paper_log_path if s else os.environ.get("PAPER_LOG_PATH", "data/paper_trades.csv")
        views, shut = split_closed_market(level_views(s))                    # closed-market rows: reported apart, never in stats
        counts = level_rows([v for v in views if v["book"] == "counts"])      # every COUNTS signal, active at once
        shadow = level_rows([v for v in views if v["book"] == "shadow"])      # extra / sub-2:1 / over-cap: audit only
        if book == "shadow":
            rows, meta = shadow, {"data": "shadow paper book (extra / sub-2:1 signals, never in COUNTS stats)"}
        else:
            # v5.25.4: COUNTS stats come ONLY from the level ledger. The old paper journal (paper_trades.csv) never mixes in:
            # it is reported next to them in its own `journal` bucket (same bucket shape), so nothing is hidden or deleted.
            rows, meta = counts, {"data": "level/pin COUNTS ledger (paper_level_trades.csv); journal rows are in `journal`"}
        cap = (s.max_trades_per_day if s and s.daily_cap_mode == "override" else 1)
        # audit list: the SHADOW book newest first, straight from the existing ledger (never merged into COUNTS stats)
        shadow_views = sorted(((v for v in views if v["book"] == "shadow")), key=lambda v: v["opened_ts"], reverse=True)
        extra = {"shadow_trades": shadow_views[:SHADOW_LIST_MAX], "shadow_total": len(shadow_views),
                 "book": book, "daily_cap": cap, "active": [v for v in views if v["open"] and v["book"] == book],
                 "shadow": _bucket(shadow),
                 "summary": build_summary(views, days),
                 "closed_market": closed_market_report(shut),
                 "journal": {"path": path, "source": "paper_trades.csv (old journal: NOT part of COUNTS stats)",
                             **summarize(journal_rows(path), days)["overall"]}}
    else:
        rows, meta = backtest_rows()
    return {"source": source, "days": days, "meta": meta, **summarize(rows, days), **extra, "job": _job}


@router.get("/backtest/status")
async def backtest_status():
    return _job


async def _run(cmd: list[str], env: dict) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(*cmd, cwd=str(BACKEND), env=env,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await p.communicate()
    return p.returncode or 0, out.decode(errors="replace")[-600:]


async def _backtest_job(months: float, key: str, plan: str) -> None:
    env = {**os.environ, "TWELVEDATA_API_KEY": key, "TWELVEDATA_PLAN": plan}
    try:
        _job.update(state="running", message=f"Downloading {months:g} months of XAU/USD M5 from Twelve Data…")
        DATA_CSV.parent.mkdir(parents=True, exist_ok=True)
        rc, out = await _run([sys.executable, "-m", "backtest.download_twelvedata", "--months", str(months),
                              "--plan", plan, "--out", str(DATA_CSV)], env)
        if rc != 0:
            raise RuntimeError(f"download failed: {out.strip().splitlines()[-1] if out.strip() else rc}")
        _job.update(message="Replaying history through the engine (a few minutes)…")
        rc, out = await _run([sys.executable, "-m", "backtest.runner", "--csv", str(DATA_CSV),
                              "--out", str(REPORT)], env)
        if rc != 0:
            raise RuntimeError(f"backtest failed: {out.strip().splitlines()[-1] if out.strip() else rc}")
        _job.update(state="done", message="Backtest finished.")
    except Exception as e:                                   # surfaced to the UI, never swallowed
        _job.update(state="error", message=str(e)[:300])
    finally:
        _job["finished"] = time.time()


@dev_router.post("/backtest")
async def start_backtest(request: Request, months: float = Query(3, ge=2, le=24)):
    s = request.app.state.settings
    host = request.client.host if request.client else ""
    if s.environment != "development" or host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Backtests can only be started from this computer in development mode")
    if _job["state"] == "running":
        raise HTTPException(409, "A backtest is already running")
    if not s.twelvedata_api_key:
        raise HTTPException(400, "TWELVEDATA_API_KEY is not set in backend/.env")
    _job.update(state="running", message="Starting…", started=time.time(), finished=None)
    request.app.state.perf_task = asyncio.create_task(_backtest_job(months, s.twelvedata_api_key, s.twelvedata_plan))
    return _job
