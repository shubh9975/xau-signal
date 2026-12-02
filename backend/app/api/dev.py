"""Development-only tools. Mounted only when ENVIRONMENT=development AND DEV_TOOLS=true;
production refuses to start with DEV_TOOLS=true.

POST /api/v1/dev/test-signal?side=BUY&mode=intraday
    Sends a TEST alert (`"test": true`) through the real bus → WebSocket hub → every dashboard,
    exactly like a live signal. It is NOT stored in the alert history and touches no trading state.
"""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Query, Request

from app.models import schemas as S
from app.workers.engine_runner import CHANNEL, k_snap

router = APIRouter(prefix="/api/v1/dev", tags=["dev"])


@router.post("/test-signal", response_model=S.SignalAlert)
async def test_signal(request: Request, side: Literal["BUY", "SELL"] = Query("BUY"),
                      mode: S.ModeName = Query("intraday"),
                      event: Literal["NEW", "UPDATE"] = Query("NEW"),
                      status: Literal["ACTIVE", "TP1_HIT", "TP2_HIT", "STOPPED", "INVALIDATED"] = Query("ACTIVE")):
    store = request.app.state.store
    snap = await store.get_json(k_snap(mode)) or {}
    px = float((snap.get("price") or {}).get("mid") or 4000.0)
    sign = 1 if side == "BUY" else -1
    now = time.time()
    bar = int(now) // 900 * 900 - 900
    alert = S.SignalAlert(
        id=f"test:{mode}:{int(now)}", event=event, status=status, mode=mode, side=side, kind="REJECTION_CLOSE",
        tf="M15", entry=round(px, 2), sl=round(px - sign * 12.5, 2), tp1=round(px + sign * 30.0, 2),
        tp2=round(px + sign * 45.0, 2), rr_tp1=2.4, confidence=70, zone_tf="H4",
        zone_bottom=round(px - sign * 9.0 if side == "BUY" else px + 3.0, 2),
        zone_top=round(px - 3.0 if side == "BUY" else px + 9.0, 2), zone_touch_n=3, rejection_ts=bar - 900,
        rejection_wick_pct=72.0, confirm_ts=bar, why="TEST ALERT from /api/v1/dev/test-signal (not a real setup).",
        created_at=now, latency_ms=0.0, test=True,
    ).model_dump()
    await store.publish(CHANNEL, {"type": "signal", "seq": 0, "ts": now, "data": alert})
    return alert
