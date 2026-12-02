"""Paper tracker for LEVEL / PIN-CANDLE signals (PAPER ONLY: nothing here places, simulates or prepares a real order).

Two separate books so the user can audit both without one distorting the other:
  * `counts`: every signal flagged `counts` becomes an ACTIVE paper trade the moment it is seen. These feed
    Performance -> Live paper.
  * `shadow`: `extra` signals (RR under the minimum, shown with an RR badge) and counts-signals beyond the daily cap.
    Tracked identically but reported separately, never mixed into the COUNTS stats.

Resolution mirrors the engine: bars are walked in order, the stop is checked first (conservative), TP1 is kept if the
stop is hit afterwards, TP2 completes the trade, and a trade older than `max_hold_s` expires at the last close.
Money is per 1 oz (1 price point = $1; 1 pip = $0.10). Every trade carries MFE / MAE, PnL ($ / points / pips) and R.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import time
import shutil
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)
BACKEND = Path(__file__).resolve().parents[2]
PIP_USD = 0.10
COUNTS, SHADOW = "counts", "shadow"
CSV_COLUMNS = ["id", "book", "side", "trigger_type", "kind", "tf", "opened_utc", "closed_utc", "entry", "sl", "tp1",
               "tp2", "risk_usd", "rr_tp1", "rr_tp2", "rr_warning", "sl_clamped", "outcome", "exit", "r", "pnl_usd",
               "pnl_pips", "mfe_usd", "mfe_pips", "mae_usd", "mae_pips", "mae_points", "sl_structural_usd", "zone_top", "zone_bottom", "zone_tf",
               "sweep_context"]      # appended LAST: never reorder (older CSVs are migrated in place, new column empty)


def resolve_path(p: str) -> str:
    """Relative data paths resolve against the backend directory (like marked_levels_path), never the cwd."""
    if not p or os.path.isabs(p):
        return p
    return str(BACKEND / p)


@dataclass
class PaperTrade:
    id: str
    book: str
    side: str
    trigger_type: str
    kind: str
    tf: str
    entry: float
    sl: float
    tp1: float
    tp2: float
    opened_ts: int
    rr1: float = 0.0
    rr2: float = 0.0
    rr_warning: str | None = None
    sl_clamped: bool = False
    sl_structural_usd: float | None = None     # $ the wick-based stop needed before the $10 floor / $17 cap
    zone_top: float | None = None              # the zone / marked level the signal came from (audit against TradingView)
    zone_bottom: float | None = None
    zone_tf: str = ""
    sweep_context: str = ""                   # id of the same-TF liquidity sweep behind this signal (context only), or ""
    last_ts: int = 0
    tp1_hit: bool = False
    status: str = "OPEN"                       # OPEN | TP1 | TP2 | SL | EXP
    exit: float | None = None
    closed_ts: int | None = None
    mfe_usd: float = 0.0                       # best favourable excursion from entry, $ per oz
    mae_usd: float = 0.0                       # worst adverse excursion, $ per oz (UNCAPPED: may exceed the stop distance)
    last_price: float | None = None
    note: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def open(self) -> bool:
        return self.status == "OPEN"

    @property
    def risk_usd(self) -> float:
        return round(abs(self.entry - self.sl), 2)

    @property
    def sign(self) -> int:
        return 1 if self.side == "BUY" else -1

    def r(self) -> float:
        risk = self.risk_usd or 1e-9
        if self.exit is None and self.status in ("TP2", "TP1", "SL"):    # legacy rows without an exit price
            return self.rr2 if self.status == "TP2" else self.rr1 if self.status == "TP1" else -1.0
        px = self.exit if self.exit is not None else self.last_price     # closed: R comes from the recorded exit
        return round(self.sign * (px - self.entry) / risk, 3) if px is not None else 0.0

    def pnl_usd(self) -> float:
        return round(self.r() * self.risk_usd, 2)

    def view(self) -> dict:
        """JSON for the API / UI: all levels, MFE, PnL and R in $, points and pips."""
        pnl = self.pnl_usd()
        return {"id": self.id, "book": self.book, "side": self.side, "trigger_type": self.trigger_type,
                "kind": self.kind, "tf": self.tf, "status": self.status, "open": self.open,
                "opened_ts": self.opened_ts, "closed_ts": self.closed_ts,
                "entry": self.entry, "sl": self.sl, "risk_usd": self.risk_usd, "tp1": self.tp1, "rr1": self.rr1,
                "tp2": self.tp2, "rr2": self.rr2, "rr_warning": self.rr_warning, "sl_clamped": self.sl_clamped,
                "sl_structural_usd": self.sl_structural_usd, "zone_top": self.zone_top,
                "zone_bottom": self.zone_bottom, "zone_tf": self.zone_tf, "sweep_context": self.sweep_context, "closed_utc": _utc(self.closed_ts),
                "exit": self.exit, "r": self.r(), "pnl_usd": pnl, "pnl_points": pnl, "pnl_pips": round(pnl / PIP_USD, 1),
                "mfe_usd": self.mfe_usd, "mfe_points": self.mfe_usd, "mfe_pips": round(self.mfe_usd / PIP_USD, 1),
                "mae_usd": self.mae_usd, "mae_points": self.mae_usd, "mae_pips": round(self.mae_usd / PIP_USD, 1),
                "tp1_hit": self.tp1_hit}


def _utc(ts: int | None) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M") if ts else ""


def summarize(trades: list[dict]) -> dict:
    """NOTE: currently unused by the app (reports go through api/perf.py::_bucket); kept as the tracker-local equivalent.
    Stats for a list of `view()` dicts (closed ones count toward win rate / R). Same shape idea as perf._bucket."""
    closed = [t for t in trades if not t["open"]]
    wins = [t for t in closed if t["r"] > 0]
    tot_r = sum(t["r"] for t in closed)
    tot_usd = sum(t["pnl_usd"] for t in closed)
    eq, peak, dd, eq_u, peak_u, dd_u = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    for t in sorted(closed, key=lambda x: x["closed_ts"] or 0):
        eq += t["r"]
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
        eq_u += t["pnl_usd"]
        peak_u = max(peak_u, eq_u)
        dd_u = min(dd_u, eq_u - peak_u)
    n = len(closed)
    mfe = [t["mfe_usd"] for t in closed]                       # closed trades only (open ones are still moving)
    return {"signals": len(trades), "closed": n, "open": len(trades) - n, "wins": len(wins),
            "win_rate": round(100 * len(wins) / n, 1) if n else None,
            "avg_r": round(tot_r / n, 3) if n else None, "total_r": round(tot_r, 2), "max_dd_r": round(dd, 2),
            "total_usd": round(tot_usd, 2), "total_pips": round(tot_usd / PIP_USD, 1),
            "avg_usd": round(tot_usd / n, 2) if n else None, "max_dd_usd": round(dd_u, 2),
            "avg_mfe_usd": round(sum(mfe) / len(mfe), 2) if mfe else None,
            "max_mfe_usd": round(max(mfe), 2) if mfe else None,
            "outcomes": {k: sum(1 for t in closed if t["status"] == k) for k in ("TP1", "TP2", "SL", "EXP")}}


class PaperTracker:
    """Active + closed paper trades for level signals. `path` is the CSV of CLOSED trades (both books, `book` column);
    `state_path` keeps ACTIVE trades across restarts. Either may be "" (memory only)."""

    def __init__(self, path: str = "", state_path: str = "", max_trades_per_day: int = 1,
                 max_hold_s: int = 24 * 3600):
        self.path, self.state_path = resolve_path(path), resolve_path(state_path)
        self.cap, self.max_hold_s = max_trades_per_day, max_hold_s
        self.trades: dict[str, PaperTrade] = {}
        self._load()

    # ---------------------------------------------------------------- persistence
    def _read_state(self, path: str) -> dict[str, PaperTrade]:
        known = {f.name for f in fields(PaperTrade)}
        out: dict[str, PaperTrade] = {}
        with open(path) as f:
            rows = json.load(f)
        for d in rows:
            d = {k: v for k, v in d.items() if k in known and k != "extra"}   # tolerate older / newer state files
            t = PaperTrade(**d)
            out[t.id] = t
        return out

    def _load(self) -> None:
        self._logged: set[str] = set()
        if self.state_path:
            for cand in (self.state_path, self.state_path + ".bak"):
                if not os.path.exists(cand):
                    continue
                try:
                    self.trades = self._read_state(cand)
                    if cand != self.state_path:
                        log.warning("paper state %s unreadable: restored from %s", self.state_path, cand)
                    break
                except (OSError, ValueError, TypeError, AttributeError):
                    log.exception("paper state load failed: %s", cand)
                    self.trades = {}
        if self.path and os.path.exists(self.path):                      # closed ones: ids only, so they never re-open
            try:
                with open(self.path, newline="") as f:
                    self._logged = {r["id"] for r in csv.DictReader(f) if r.get("id")}
            except (OSError, ValueError, KeyError):
                log.exception("paper closed-trade log unreadable: %s", self.path)

    def _save(self) -> None:
        if not self.state_path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.state_path)), exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump([asdict(t) for t in self.trades.values() if t.open], f)
        if os.path.exists(self.state_path):
            try:                                                        # keep the last GOOD copy: never back up a corrupt file
                self._read_state(self.state_path)
                shutil.copy2(self.state_path, self.state_path + ".bak")
            except (OSError, ValueError, TypeError, AttributeError):
                log.exception("paper state not backed up (current file unreadable): %s", self.state_path)
        os.replace(tmp, self.state_path)

    def _ensure_csv_header(self) -> None:
        """An older CSV (fewer columns) is migrated in place to the current header; a copy is kept next to it."""
        if not os.path.exists(self.path) or os.path.getsize(self.path) == 0:
            return
        with open(self.path, newline="") as f:
            rd = csv.DictReader(f)
            head, rows = list(rd.fieldnames or []), list(rd)
        if head == CSV_COLUMNS:
            return
        bak = self.path + ".premigrate.bak"
        if os.path.exists(bak):                                         # keep the older backup: never overwrite it
            bak = f"{self.path}.premigrate.{int(time.time())}.bak"
        shutil.copy2(self.path, bak)
        tmp = self.path + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore", restval="")
            w.writeheader()
            for r in rows:
                w.writerow({k: v for k, v in r.items() if k in CSV_COLUMNS})
        os.replace(tmp, self.path)

    def _log_closed(self) -> None:
        self._logged |= set(self._csv_index())                          # never append an id the ledger already has
        new = [t for t in self.trades.values() if not t.open and t.id not in self._logged]
        if not new or not self.path:
            self._logged |= {t.id for t in new}
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._ensure_csv_header()
        head = not os.path.exists(self.path) or os.path.getsize(self.path) == 0     # missing OR 0-byte: write the header
        with open(self.path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            if head:
                w.writeheader()
            for t in new:
                v = t.view()
                w.writerow({"id": t.id, "book": t.book, "side": t.side, "trigger_type": t.trigger_type, "kind": t.kind,
                            "tf": t.tf, "opened_utc": _utc(t.opened_ts), "closed_utc": _utc(t.closed_ts),
                            "entry": t.entry, "sl": t.sl, "tp1": t.tp1, "tp2": t.tp2, "risk_usd": t.risk_usd,
                            "rr_tp1": t.rr1, "rr_tp2": t.rr2, "rr_warning": t.rr_warning or "",
                            "sl_clamped": int(t.sl_clamped), "outcome": t.status,
                            "exit": round(t.exit, 2) if t.exit is not None else "", "r": v["r"],
                            "pnl_usd": v["pnl_usd"], "pnl_pips": v["pnl_pips"], "mfe_usd": t.mfe_usd,
                            "mfe_pips": v["mfe_pips"], "mae_usd": t.mae_usd, "mae_pips": v["mae_pips"], "mae_points": v["mae_points"],
                            "sl_structural_usd": "" if t.sl_structural_usd is None else t.sl_structural_usd,
                            "zone_top": "" if t.zone_top is None else t.zone_top,
                            "zone_bottom": "" if t.zone_bottom is None else t.zone_bottom, "zone_tf": t.zone_tf,
                            "sweep_context": t.sweep_context})
                self._logged.add(t.id)

    # ---------------------------------------------------------------- intake
    def _csv_index(self) -> dict[str, tuple[str, int]]:
        """id -> (book, UTC day number) for every ledger row; the FIRST row per id wins, so a duplicated row never counts
        twice. The day is fixed by the row's opened_utc date. Re-read only when the file changes (another process may append)."""
        try:
            st = os.stat(self.path) if self.path else None
        except OSError:
            st = None
        key = (st.st_mtime_ns, st.st_size) if st else None
        if hasattr(self, "_idx") and key == self._idx_key:
            return self._idx
        idx: dict[str, tuple[str, int]] = {}
        if st:
            try:
                with open(self.path, newline="") as f:
                    for r in csv.DictReader(f):
                        i = r.get("id")
                        if not i or i in idx:
                            continue
                        try:
                            day = int(datetime.strptime(r.get("opened_utc", ""), "%Y-%m-%d %H:%M")
                                      .replace(tzinfo=timezone.utc).timestamp()) // 86400
                        except ValueError:
                            continue
                        idx[i] = ((r.get("book") or COUNTS).strip().lower(), day)
            except (OSError, ValueError, KeyError):
                log.exception("paper closed-trade log unreadable: %s", self.path)
        self._idx, self._idx_key = idx, key
        return idx

    def _counts_on_day(self, day: int) -> int:
        """COUNTS trades opened on this UTC day = those in memory UNION the CSV ledger, de-duplicated by id (a restart
        forgets closed trades in memory; the ledger remembers them). Book comes from the ledger column, never the outcome."""
        ids = {i for i, (b, d) in self._csv_index().items() if b == COUNTS and d == day}
        ids |= {t.id for t in self.trades.values() if t.book == COUNTS and t.opened_ts // 86400 == day}
        return len(ids)

    def ingest(self, signals: list[dict]) -> int:
        """Open a paper trade for every NEW signal: `counts` -> counts book (subject to the daily cap), `extra`
        (sub-RR with a badge) or over-cap -> shadow book. Returns how many were opened."""
        n = 0
        self._logged |= set(self._csv_index())                          # ids another process / an earlier run already logged
        for s in sorted(signals, key=lambda x: x.get("close_ts") or 0):
            sid = s.get("id")
            if not sid or sid in self.trades or sid in self._logged or s.get("side") not in ("BUY", "SELL") \
                    or not s.get("entry") or not s.get("close_ts") or str(sid).startswith("live-"):
                continue
            if s.get("counts"):
                book = COUNTS
                if self.cap > 0 and self._counts_on_day(s["close_ts"] // 86400) >= self.cap:
                    book = SHADOW                                           # daily cap: audit it, never count it
            elif s.get("tradeable") and not s.get("counts"):               # e.g. the daily slot was already taken
                book = SHADOW                                               # (scan marked counts=False): audit, never drop
            elif s.get("extra") and s.get("rr_warning"):
                book = SHADOW
            else:
                continue
            self.trades[sid] = PaperTrade(
                id=sid, book=book, side=s["side"], trigger_type=s.get("trigger_type") or "Zone", kind=s.get("kind") or "",
                tf=s.get("tf") or "", entry=s["entry"], sl=s["sl"], tp1=s["tp1"], tp2=s["tp2"], opened_ts=s["close_ts"],
                rr1=s.get("rr1") or 0.0, rr2=s.get("rr2") or 0.0, rr_warning=s.get("rr_warning"),
                sl_clamped=bool(s.get("sl_clamped")), sl_structural_usd=s.get("sl_structural_usd"),
                zone_top=s.get("zone_top"), zone_bottom=s.get("zone_bottom"), zone_tf=s.get("zone_tf") or "",
                sweep_context=str((s.get("sweep_context") or {}).get("id") or ""), last_ts=s["close_ts"] - 1)
            n += 1
        self._save()
        return n

    # ---------------------------------------------------------------- resolution
    def update(self, bars: list, now: int) -> int:
        """Walk closed bars (objects with ts/o/h/l/c; 5m recommended) for every open trade. Returns trades closed."""
        closed = 0
        for t in self.trades.values():
            if not t.open:
                continue
            buy = t.side == "BUY"
            for c in bars:
                if c.ts < t.opened_ts or c.ts <= t.last_ts:           # the bar must start at/after the trigger close
                    continue
                fav = (c.h - t.entry) if buy else (t.entry - c.l)
                adv = (t.entry - c.l) if buy else (c.h - t.entry)
                hit_sl = c.l <= t.sl if buy else c.h >= t.sl
                hit_tp1 = c.h >= t.tp1 if buy else c.l <= t.tp1
                hit_tp2 = c.h >= t.tp2 if buy else c.l <= t.tp2
                t.last_ts, t.last_price = c.ts, c.c
                if hit_sl:                                            # stop first (conservative); bar not credited as MFE
                    t.mae_usd = round(max(t.mae_usd, adv, 0.0), 2)
                    if t.tp1_hit:                                     # TP1 was banked earlier: exit AT TP1, R from that exit
                        t.note = "TP1 hit, then stopped on a later bar"
                        self._close(t, "TP1", t.tp1, c.ts)
                    else:
                        self._close(t, "SL", t.sl, c.ts)
                    closed += 1
                    break
                t.mfe_usd = round(max(t.mfe_usd, fav), 2)
                t.mae_usd = round(max(t.mae_usd, adv, 0.0), 2)
                if hit_tp2:
                    self._close(t, "TP2", t.tp2, c.ts)
                    closed += 1
                    break
                if hit_tp1:
                    t.tp1_hit = True
            if t.open and now - t.opened_ts > self.max_hold_s:       # expiry never erases a TP1 win
                self._close(t, "TP1" if t.tp1_hit else "EXP", t.tp1 if t.tp1_hit else (t.last_price or t.entry), now)
                closed += 1
        self._log_closed()
        self._save()
        return closed

    @staticmethod
    def _close(t: PaperTrade, status: str, price: float, ts: int) -> None:
        t.status, t.exit, t.closed_ts = status, price, ts

    # ---------------------------------------------------------------- reporting
    def views(self, book: str | None = None) -> list[dict]:
        return [t.view() for t in sorted(self.trades.values(), key=lambda x: x.opened_ts, reverse=True)
                if book is None or t.book == book]

    def active(self, book: str | None = None) -> list[dict]:
        return [v for v in self.views(book) if v["open"]]


def closed_rows(path: str) -> list[dict]:
    """Closed trades from the CSV as `view()`-shaped dicts (so reports survive restarts)."""
    path = resolve_path(path)
    if not path or not os.path.exists(path):
        return []
    from calendar import timegm
    import time as _t

    def ts(v: str) -> int | None:
        try:
            return timegm(_t.strptime(v, "%Y-%m-%d %H:%M"))
        except (ValueError, TypeError):
            return None

    def f(v, d=0.0) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return d
    out = []
    with open(path, newline="") as fh:
        seen: set[str] = set()
        for r in csv.DictReader(fh):
            o = ts(r.get("opened_utc", ""))
            if o is None or r.get("id") in seen:                        # a duplicated ledger row is read once (file untouched)
                continue
            seen.add(r["id"])
            out.append({"id": r["id"], "book": r.get("book", COUNTS), "side": r.get("side", ""),
                        "trigger_type": r.get("trigger_type", ""), "kind": r.get("kind", ""), "tf": r.get("tf", ""),
                        "status": r.get("outcome", ""), "open": False, "opened_ts": o, "closed_ts": ts(r.get("closed_utc", "")),
                        "entry": f(r.get("entry")), "sl": f(r.get("sl")), "risk_usd": f(r.get("risk_usd")),
                        "tp1": f(r.get("tp1")), "rr1": f(r.get("rr_tp1")), "tp2": f(r.get("tp2")), "rr2": f(r.get("rr_tp2")),
                        "rr_warning": r.get("rr_warning") or None, "sl_clamped": r.get("sl_clamped") == "1",
                        "sl_structural_usd": f(r.get("sl_structural_usd"), None) if r.get("sl_structural_usd") else None,
                        "zone_top": f(r.get("zone_top"), None) if r.get("zone_top") else None,
                        "zone_bottom": f(r.get("zone_bottom"), None) if r.get("zone_bottom") else None,
                        "zone_tf": r.get("zone_tf") or "", "sweep_context": r.get("sweep_context") or "", "closed_utc": r.get("closed_utc") or "",
                        "exit": f(r.get("exit"), None) if r.get("exit") else None, "r": f(r.get("r")),
                        "pnl_usd": f(r.get("pnl_usd")), "pnl_points": f(r.get("pnl_usd")), "pnl_pips": f(r.get("pnl_pips")),
                        "mfe_usd": f(r.get("mfe_usd")), "mfe_points": f(r.get("mfe_usd")), "mfe_pips": f(r.get("mfe_pips")),
                        "mae_usd": f(r.get("mae_usd")), "mae_points": f(r.get("mae_points") or r.get("mae_usd")),
                        "mae_pips": f(r.get("mae_pips")), "tp1_hit": r.get("outcome") == "TP1"})
    return out


def active_rows(state_path: str) -> list[dict]:
    """Active (open) trades from the state file (falling back to its .bak), as `view()` dicts."""
    state_path = resolve_path(state_path)
    if not state_path:
        return []
    known = {f.name for f in fields(PaperTrade)}
    for cand in (state_path, state_path + ".bak"):
        if not os.path.exists(cand):
            continue
        try:
            with open(cand) as f:
                return [PaperTrade(**{k: v for k, v in d.items() if k in known and k != "extra"}).view()
                        for d in json.load(f)]
        except (OSError, ValueError, TypeError, AttributeError):
            log.exception("paper active-state read failed: %s", cand)
    return []
