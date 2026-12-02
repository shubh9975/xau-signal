"""REST endpoints. Every read is a cache lookup: no computation on the request path."""
from __future__ import annotations

import json
import logging
import math
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.core.auth import require_user
from app.models import schemas as S
from app.workers.engine_runner import K_CONTEXT, K_FEED, K_SIGNALS, k_candles, k_snap

log = logging.getLogger("api")
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])  # no-op when AUTH_MODE=none
MODES = ("scalp", "intraday", "swing")


async def _feed(request: Request) -> dict:
    return await request.app.state.store.get_json(K_FEED) or {
        "status": "STARTING", "source": None, "last_tick_ts": None, "age_s": None, "is_mock": False,
        "reconnects": 0, "rejected_ticks": 0, "message": "Starting up"}


def _configured(request: Request) -> None:
    """No live feed configured (live-only mode): serve NO candles, zones or signals, only the reason."""
    err = getattr(request.app.state, "config_error", None)
    if err:
        raise HTTPException(503, err)


def _overlay(snap: dict, feed: dict) -> dict:
    """Never present stale data as live: the snapshot always carries the CURRENT feed status."""
    snap["data_status"] = feed["status"]
    snap["is_mock"] = bool(feed.get("is_mock")) or snap.get("is_mock", False)
    return snap


@router.get("/snapshot", response_model=S.SignalSnapshot)
async def get_snapshot(request: Request, mode: S.ModeName = Query("intraday")):
    _configured(request)
    snap = await request.app.state.store.get_json(k_snap(mode))
    if snap is None:
        raise HTTPException(503, "Signals are warming up, retry in a few seconds")
    # the CURRENT feed status is set on the parsed top-level fields (same overlay as /snapshots), never by editing the JSON text
    return JSONResponse(_overlay(snap, await _feed(request)), headers={"Cache-Control": "no-store"})


@router.get("/snapshots", response_model=S.Snapshots)
async def get_snapshots(request: Request):
    """All three modes at once, so the timeframe toggle switches instantly client-side."""
    _configured(request)
    feed = await _feed(request)
    out = {}
    for m in MODES:
        s = await request.app.state.store.get_json(k_snap(m))
        if s is not None:
            out[m] = _overlay(s, feed)
    if not out:
        raise HTTPException(503, "Signals are warming up, retry in a few seconds")
    return JSONResponse({"snapshots": out, "feed": feed}, headers={"Cache-Control": "no-store"})


@router.get("/candles", response_model=S.CandlesResponse)
async def get_candles(request: Request, tf: S.TFName = Query("M15"),
                      limit: int = Query(300, ge=10, le=1000)):
    _configured(request)
    if tf == "M1":
        raise HTTPException(422, "M1 candles are not served; use M5 or higher")
    bars = await request.app.state.store.get_json(k_candles(tf))
    if bars is None:
        raise HTTPException(503, "Candles are warming up")
    return JSONResponse({"tf": tf, "candles": bars[-limit:]}, headers={"Cache-Control": "no-store"})


@router.get("/zones", response_model=list[S.ZoneOut])
async def get_zones(request: Request, mode: S.ModeName = Query("intraday")):
    _configured(request)
    snap = await request.app.state.store.get_json(k_snap(mode))
    if snap is None:
        raise HTTPException(503, "Zones are warming up")
    return snap["zones"]


@router.get("/context", response_model=S.Context)
async def get_context(request: Request):
    _configured(request)
    ctx = await request.app.state.store.get_json(K_CONTEXT)
    if ctx is None:
        raise HTTPException(503, "Context is warming up")
    return ctx


@router.get("/signals", response_model=list[S.SignalAlert])
async def get_signals(request: Request, limit: int = Query(20, ge=1, le=50)):
    """Recent alerts (newest first) so a reconnecting client never misses one."""
    return (await request.app.state.store.get_json(K_SIGNALS) or [])[:limit]


@router.get("/status", response_model=S.FeedStatusOut)
async def get_status(request: Request):
    return await _feed(request)


@router.get("/levels")
async def get_levels(request: Request):
    """The user's hand-marked levels (backend/marked_levels.json): drawn as marked levels, never auto zones. A missing or malformed
    file, or dropped rows, are reported in `error` (and logged), so "no levels" is never mistaken for "the file is fine"."""
    path = Path(request.app.state.settings.marked_levels_path)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[2] / path
    rows, error = [], None                      # `error` names the file only, never its full path
    try:
        rows = json.loads(path.read_text())
    except FileNotFoundError:
        error = f"{path.name} not found"
    except OSError:
        error = f"{path.name} unreadable"
    except ValueError:
        error = f"{path.name} is not valid JSON"
    if not isinstance(rows, list):
        rows, error = [], f"{path.name} is not a list"
    out = []
    for r in rows:
        try:
            price = float(r["price"]) if "price" in r else None
            top = float(r.get("top", price))
            bottom = float(r.get("bottom", price))
            if not (math.isfinite(top) and math.isfinite(bottom)):
                continue
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        out.append({"tf": str(r.get("tf", "")), "top": top, "bottom": bottom, "label": str(r.get("label", ""))})
    if len(out) != len(rows):
        error = f"{path.name}: {len(rows) - len(out)} of {len(rows)} rows skipped (bad or missing price)"
    if error:
        log.warning("GET /levels: %s", error)
    return {"levels": out, "error": error}


health = APIRouter()


@health.get("/healthz")
async def healthz():
    return {"ok": True, "ts": time.time()}


@health.get("/readyz")
async def readyz(request: Request):
    app = request.app
    store_ok = await app.state.store.ping()
    have_snap = await app.state.store.get_json(k_snap("intraday")) is not None
    feed = await _feed(request)
    runner = getattr(app.state, "runner", None)
    body = {"ready": store_ok and have_snap, "store": app.state.store.backend, "store_ok": store_ok,
            "snapshots": have_snap, "feed": feed["status"], "config_error": getattr(app.state, "config_error", None),
            "engine_runs": runner.engine_runs if runner else None,
            "last_engine_ms": round(runner.last_engine_ms, 2) if runner else None,
            "ws_clients": app.state.hub.count}
    return JSONResponse(body, status_code=200 if body["ready"] else 503)
