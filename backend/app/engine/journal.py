"""Paper-trade journal (adopted from Muse AI paper_log/telemetry): one CSV row per RESOLVED trade, so a forward
test survives restarts without Redis. Append-only, deduplicated by trade id. Never edit the file by hand."""
from __future__ import annotations

import csv
import os
from datetime import datetime, timezone

from .strategy_engine import OpenTrade, trade_r

COLUMNS = ["id", "mode", "side", "opened_utc", "closed_utc", "entry", "sl", "tp1", "tp2", "risk_usd",
           "rr_tp1", "outcome", "exit", "r", "mae_usd", "confidence_raw", "trigger_kind", "zone_tf",
           "zone_touches", "rules"]
_OUT = {"TP2_HIT": "TP2", "TP1_HIT": "TP1", "STOPPED": "SL", "INVALIDATED": "INVALID"}


def _utc(ts: int | None) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M") if ts else ""


def row(t: OpenTrade) -> dict:
    c, p = t.cand, t.cand.plan
    out = _OUT.get(t.status.name, t.status.name)
    if out == "INVALID" and t.exit_reason == "expired":
        out = "EXP"
    rules = [k for k, v in c.comps.items() if v and k not in ("structure", "zone", "trigger", "rr", "pattern")]
    return {"id": t.id, "mode": t.mode, "side": p.side.value, "opened_utc": _utc(t.opened_at),
            "closed_utc": _utc(t.closed_at), "entry": p.entry, "sl": p.sl, "tp1": p.tp1, "tp2": p.tp2,
            "risk_usd": round(abs(p.entry - p.sl), 2), "rr_tp1": p.rr_tp1, "outcome": out,
            "exit": round(t.exit_price, 2) if t.exit_price is not None else "", "r": round(trade_r(t), 3),
            "mae_usd": t.mae_usd, "confidence_raw": round(c.raw, 1),
            "trigger_kind": c.trigger.kind if c.trigger else "", "zone_tf": c.zone.tf.value,
            "zone_touches": len(c.zone.touches), "rules": " ".join(rules)}


class Journal:
    def __init__(self, path: str):
        self.path = path
        self.logged: set[str] = set()
        if path and os.path.exists(path):
            with open(path, newline="") as f:
                self.logged = {r["id"] for r in csv.DictReader(f)}

    def record(self, trades) -> int:
        """Append closed trades not yet logged. Returns how many rows were written."""
        if not self.path:
            return 0
        new = [t for t in trades if not t.open and t.id not in self.logged and t.cand.plan is not None]
        if not new:
            return 0
        head = not os.path.exists(self.path) or os.path.getsize(self.path) == 0     # missing or 0-byte: header
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            if head:
                w.writeheader()
            for t in new:
                w.writerow(row(t))
                self.logged.add(t.id)
        return len(new)
