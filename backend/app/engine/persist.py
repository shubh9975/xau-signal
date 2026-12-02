"""JSON (de)serialisation of the open-trade book so open trades survive worker restarts.

Plain JSON on purpose (never pickle): a compromised Redis must not be able to inject code.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from .entities import (Candle, CandleRead, Control, SetupState, Side, TF, Touch, TradePlan, Trigger, Zone,
                       ZoneRole, ZoneState)


log = logging.getLogger("persist")
KEEP_CLOSED = 50          # newest resolved trades kept: far more than one UTC day can hold


def _c(c: Candle | None) -> list | None:
    return None if c is None else [c.ts, c.o, c.h, c.l, c.c]


def _C(v: list | None) -> Candle | None:
    return None if v is None else Candle(int(v[0]), float(v[1]), float(v[2]), float(v[3]), float(v[4]))


def _zone(z: Zone | None) -> dict | None:
    if z is None:
        return None
    return {"id": z.id, "tf": z.tf.value, "top": z.top, "bottom": z.bottom, "state": z.state.value,
            "touches": [[t.idx, t.ts, t.from_side, t.price, t.poke] for t in z.touches], "pokes": z.pokes,
            "breaks": z.breaks, "first_touch_ts": z.first_touch_ts, "last_touch_idx": z.last_touch_idx,
            "flipped": z.flipped, "strength": z.strength, "base_strength": z.base_strength,
            "nest_depth": z.nest_depth, "parent_id": z.parent_id, "role": z.role.value}


def _ZONE(d: dict | None) -> Zone | None:
    if d is None:
        return None
    z = Zone(d["id"], TF(d["tf"]), float(d["top"]), float(d["bottom"]), ZoneState(d["state"]),
             [Touch(int(a), int(b), str(c), float(e), bool(f)) for a, b, c, e, f in d["touches"]],
             int(d["pokes"]), int(d["breaks"]), int(d["first_touch_ts"]), int(d["last_touch_idx"]),
             flipped=bool(d["flipped"]), role=ZoneRole(d["role"]))
    z.strength, z.base_strength = float(d["strength"]), float(d["base_strength"])
    z.nest_depth, z.parent_id = int(d["nest_depth"]), d["parent_id"]
    return z


def _read(r: CandleRead) -> list:
    return [r.buy_pct, r.sell_pct, r.upper_pct, r.body_pct, r.lower_pct, r.control.value, r.full_control]


def _READ(v: list) -> CandleRead:
    return CandleRead(float(v[0]), float(v[1]), float(v[2]), float(v[3]), float(v[4]), Control(v[5]), bool(v[6]))


def trade_to_json(t) -> dict[str, Any]:
    c, g, p = t.cand, t.cand.trigger, t.cand.plan
    return {
        "id": t.id, "mode": t.mode, "opened_at": t.opened_at, "last_ts": t.last_ts, "tp1_hit": t.tp1_hit,
        "status": t.status.value, "closed_at": t.closed_at, "exit_price": t.exit_price, "note": t.note,
        "exit_reason": t.exit_reason, "mae_usd": t.mae_usd,
        "cand": {
            "side": c.side.value, "zone": _zone(c.zone), "refined": _zone(c.refined), "exec_zone": _zone(c.exec_zone),
            "reject": c.reject, "distance": c.distance, "comps": c.comps, "raw": c.raw,
            "trigger": {"kind": g.kind, "tf": g.tf.value, "side": g.side.value, "candle": _c(g.candle), "idx": g.idx,
                        "read": _read(g.read), "quality": g.quality, "rejection": _c(g.rejection),
                        "rejection_idx": g.rejection_idx, "wick_pct": g.wick_pct, "strong_wick": g.strong_wick,
                        "cross_tf": g.cross_tf, "touch_n": g.touch_n,
                        "engulf_top": g.engulf_top, "engulf_bottom": g.engulf_bottom},
            "plan": {"side": p.side.value, "entry": p.entry, "limit_alt": p.limit_alt, "sl": p.sl, "tp1": p.tp1,
                     "tp2": p.tp2, "rr_tp1": p.rr_tp1, "rr_tp2": p.rr_tp2, "tp_projected": p.tp_projected,
                     "sl_note": p.sl_note},
        },
    }


def trade_from_json(d: dict[str, Any]):
    from .strategy_engine import OpenTrade, _Candidate
    c, g, p = d["cand"], d["cand"]["trigger"], d["cand"]["plan"]
    trig = Trigger(g["kind"], TF(g["tf"]), Side(g["side"]), _C(g["candle"]), int(g["idx"]), _READ(g["read"]),
                   float(g["quality"]), rejection=_C(g["rejection"]), rejection_idx=int(g["rejection_idx"]),
                   wick_pct=float(g["wick_pct"]), strong_wick=bool(g["strong_wick"]), cross_tf=list(g["cross_tf"]),
                   touch_n=int(g["touch_n"]), engulf_top=g.get("engulf_top"), engulf_bottom=g.get("engulf_bottom"))
    plan = TradePlan(Side(p["side"]), float(p["entry"]), float(p["limit_alt"]), float(p["sl"]), float(p["tp1"]),
                     float(p["tp2"]), float(p["rr_tp1"]), float(p["rr_tp2"]), bool(p["tp_projected"]), str(p["sl_note"]))
    cand = _Candidate(Side(c["side"]), _ZONE(c["zone"]), _ZONE(c["refined"]), trig, plan, None, SetupState.ACTIVE,
                      c["reject"], float(c["distance"]), dict(c["comps"]), float(c["raw"]), _ZONE(c["exec_zone"]))
    return OpenTrade(d["id"], d["mode"], cand, int(d["opened_at"]), int(d["last_ts"]), bool(d["tp1_hit"]),
                     SetupState(d["status"]), d["closed_at"], d["exit_price"], d["note"],
                     d.get("exit_reason"), float(d.get("mae_usd", 0.0)))


def export_book(engine) -> dict[str, Any]:
    """Open book + recently resolved trades: the daily cap (and the daily loss guard) read both."""
    return {"v": 1, "book": [trade_to_json(t) for t in engine.book.values()],
            "closed": [trade_to_json(t) for t in list(engine.closed_trades)[-KEEP_CLOSED:]],
            "closed_ids": {m: list(q) for m, q in engine.closed_ids.items()}}


def import_book(engine, data: dict[str, Any] | None) -> int:
    """Restore open and resolved trades; returns the number of OPEN-book rows. Corrupt or foreign data is ignored."""
    from collections import deque
    if not data or data.get("v") != 1:
        return 0
    n = 0
    for d in data.get("book", []):
        try:
            t = trade_from_json(d)
        except (KeyError, ValueError, TypeError):
            continue
        engine.book[t.mode] = t
        n += 1
    have = {t.id for t in engine.closed_trades}
    for d in data.get("closed", []):
        try:
            t = trade_from_json(d)
        except (KeyError, ValueError, TypeError):
            continue
        if t.id not in have and t.closed_at is not None:
            engine.closed_trades.append(t)
            have.add(t.id)
    for m, ids in (data.get("closed_ids") or {}).items():
        engine.closed_ids[m] = deque(ids, maxlen=200)
    return n


def save_book_file(path: str, data: dict[str, Any]) -> None:
    """Atomic write (tmp + replace): a crash mid-write leaves the previous file intact."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def load_book_file(path: str) -> dict[str, Any] | None:
    """The saved book, or None when there is none. An unreadable file is moved aside (never silently overwritten) and logged."""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("v") != 1:
            raise ValueError("not a trade book")
        return data
    except (OSError, ValueError) as e:
        log.warning("mode trade state unreadable (%s): kept as .corrupt, today's mode daily cap starts empty", type(e).__name__)
        try:
            os.replace(path, path + ".corrupt")
        except OSError:
            pass
        return None
