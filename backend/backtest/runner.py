"""Walk-forward backtest: replay history bar by bar exactly as the live worker would.

At each trigger-TF close the engine only sees candles that were CLOSED at that
moment (no look-ahead). Every new setup (unique trigger bar) is recorded and
then resolved on future M5 bars: TP1 / TP2 / SL / open.

    python -m backtest.runner --csv data/xau_m5.csv          # real data (t,o,h,l,c; t = unix s)
    python -m backtest.runner --mock-days 90 --seed 7        # synthetic smoke run
Output: JSON report + per-bucket hit rates used by backtest/calibrate.py.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import time
from bisect import bisect_right
from dataclasses import field, asdict, dataclass

from app.data.adapters.mock import MockHistory, MockMarket
from app.data.candle_builder import resample
from app.engine.entities import Candle, SetupState, Side, TF
from app.engine.params import ENGINE_TFS, MODES
from app.engine.strategy_engine import StrategyEngine

MOCK_END_TS = 1_795_000_000          # fixed end for reproducible synthetic runs


@dataclass
class TradeRecord:
    mode: str
    side: str
    trigger_ts: int
    entry: float
    sl: float
    tp1: float
    tp2: float
    rr_tp1: float
    raw_score: float
    outcome: str          # TP1 | TP2 | SL | INVALID (early exit) | EXP (72 h expiry before TP1) | OPEN
    r_multiple: float     # result in units of initial risk (0 while OPEN)
    minutes_open: float
    trigger_kind: str
    zone_touches: int
    zone_state: str
    note: str
    comps: dict = field(default_factory=dict)   # confluence components (for weight tuning)
    pattern: str = ""                            # P1–P4 type that counted for this setup, if any
    zone_tf: str = ""
    mae_usd: float = 0.0                         # max adverse excursion before exit, $


def load_csv(path: str) -> list[Candle]:
    out = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            out.append(Candle(int(float(row["t"])), float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"])))
    out.sort(key=lambda c: c.ts)
    return out


_OUT = {SetupState.TP2_HIT: "TP2", SetupState.TP1_HIT: "TP1", SetupState.STOPPED: "SL",
        SetupState.INVALIDATED: "INVALID"}


def _record(t, now: int) -> TradeRecord:
    """Convert an engine OpenTrade into a report row. Outcomes come from the engine's own trade book,
    so the backtest applies exactly the rules users see live (incl. invalidation and expiry)."""
    c, p = t.cand, t.cand.plan
    risk = abs(p.entry - p.sl) or 1e-9
    if t.open:
        outcome, r = "OPEN", 0.0
    else:
        outcome = _OUT[t.status]
        if outcome == "INVALID" and t.exit_reason == "expired":
            outcome = "EXP"
        if outcome == "TP2":
            r = p.rr_tp2
        elif outcome == "TP1":
            r = p.rr_tp1                     # TP1 reached, rest stopped: TP1 counted (partial exit / BE stop)
        elif outcome == "SL":
            r = -1.0
        else:
            sign = 1 if p.side is Side.BUY else -1
            r = sign * ((t.exit_price or p.entry) - p.entry) / risk
    z = c.refined
    return TradeRecord(t.mode, p.side.value, c.trigger.candle.ts, p.entry, p.sl, p.tp1, p.tp2, p.rr_tp1, c.raw,
                       outcome, round(r, 3), round(((t.closed_at or now) - t.opened_at) / 60, 1),
                       c.trigger.kind, len(z.touches) if z else 0, z.state.value if z else "", t.note or "",
                       dict(c.comps), c.pattern.type if c.pattern else "", c.zone.tf.value,
                       getattr(t, "mae_usd", 0.0))


def run(m5: list[Candle], warmup_days: int = 35, modes: tuple[str, ...] = tuple(MODES),
        params=None) -> dict:
    t0 = time.perf_counter()
    series = {tf: (m5 if tf is TF.M5 else resample(m5, tf)) for tf in ENGINE_TFS}
    opens = {tf: [c.ts for c in cs] for tf, cs in series.items()}
    engine = StrategyEngine(params) if params else StrategyEngine()
    start_ts = m5[0].ts + warmup_days * 86400
    step_tf = TF.M15
    steps = 0
    run_ms: list[float] = []
    now = start_ts
    for c in series[step_tf]:
        now = c.ts + step_tf.seconds                 # moment this M15 bar closed
        if now < start_ts:
            continue
        view = {}
        for tf, cs in series.items():
            k = bisect_right(opens[tf], now - tf.seconds)   # bars whose close <= now (no look-ahead)
            view[tf] = cs[max(0, k - 500):k]
        s = time.perf_counter()
        engine.run_all(view, view[TF.M5][-1].c, now)
        run_ms.append((time.perf_counter() - s) * 1000)
        steps += 1
    trades = [_record(t, now) for t in engine.closed_trades if t.mode in modes]
    trades += [_record(t, now) for t in engine.book.values() if t.open and t.mode in modes]
    trades.sort(key=lambda r: r.trigger_ts)
    run_ms.sort()
    return {"steps": steps, "elapsed_s": round(time.perf_counter() - t0, 1),
            "engine_ms_p50": round(run_ms[len(run_ms) // 2], 2) if run_ms else None,
            "engine_ms_p99": round(run_ms[int(len(run_ms) * 0.99)], 2) if run_ms else None,
            "summary": summarize(trades), "trades": [asdict(t) for t in trades]}


def summarize(trades: list[TradeRecord]) -> dict:
    out: dict = {}
    for mode in sorted({t.mode for t in trades}):
        ts = [t for t in trades if t.mode == mode and t.outcome != "OPEN"]
        wins = [t for t in ts if t.r_multiple > 0]
        out[mode] = {"closed": len(ts), "win_rate": round(len(wins) / len(ts), 3) if ts else None,
                     "expectancy_R": round(sum(t.r_multiple for t in ts) / len(ts), 3) if ts else None,
                     "outcomes": {k: sum(1 for t in ts if t.outcome == k) for k in ("TP1", "TP2", "SL", "INVALID", "EXP")},
                     "avg_mae_usd": round(sum(t.mae_usd for t in ts) / len(ts), 2) if ts else None,
                     "open": sum(1 for t in trades if t.mode == mode and t.outcome == "OPEN")}
    return out


def _table(rep: dict, label: str) -> str:
    rows = [f"== {label}  (steps {rep['steps']}, engine p50 {rep['engine_ms_p50']} ms / p99 {rep['engine_ms_p99']} ms, "
            f"{rep['elapsed_s']} s)",
            f"{'mode':<9}{'trades':>7}{'win%':>7}{'avg R':>8}   TP1  TP2   SL  INV  EXP  open"]
    for mode, v in rep["summary"].items():
        o = v["outcomes"]
        wr = f"{v['win_rate'] * 100:.0f}" if v["win_rate"] is not None else "–"
        er = f"{v['expectancy_R']:+.2f}" if v["expectancy_R"] is not None else "–"
        rows.append(f"{mode:<9}{v['closed']:>7}{wr:>7}{er:>8}   {o['TP1']:>3}  {o['TP2']:>3}  {o['SL']:>3}"
                    f"  {o['INVALID']:>3}  {o['EXP']:>3}  {v['open']:>4}")
    return "\n".join(rows)


def data_label(csv_path: str, m5: list) -> str:
    """The report's `data` line. File NAME only: report.json ships with the code, so no local filesystem path goes in it."""
    day = lambda c: time.strftime("%Y-%m-%d", time.gmtime(c.ts))
    return f"{os.path.basename(csv_path)} ({len(m5)} bars, {day(m5[0])} → {day(m5[-1])})"


def main() -> None:
    from dataclasses import replace

    from app.engine.params import DEFAULT_PARAMS

    ap = argparse.ArgumentParser(description="Walk-forward backtest (no look-ahead, engine trade book).")
    ap.add_argument("--csv", help="M5 CSV with columns t,o,h,l,c (see backtest/download_oanda.py)")
    ap.add_argument("--mock-days", type=int, default=90)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--warmup-days", type=int, default=35, help="history the engine sees before trading starts")
    ap.add_argument("--invalidate", choices=["on", "off"], default="off",
                    help="early exit on a close back inside the zone (default off)")
    ap.add_argument("--compare", action="store_true", help="run early exit OFF and ON and print both")
    ap.add_argument("--hack", choices=["on", "off"], default="on", help="E10 hack-candle confidence boost")
    ap.add_argument("--out", default="backtest/report.json")
    a = ap.parse_args()
    if a.csv:
        m5 = load_csv(a.csv)
        if len(m5) < (a.warmup_days + 5) * 200:
            raise SystemExit(f"{a.csv}: only {len(m5)} bars; need well over {a.warmup_days} days of M5 data")
        src = data_label(a.csv, m5)
    else:
        m5 = asyncio.run(MockHistory(MockMarket(seed=a.seed), days=a.mock_days, end_ts=MOCK_END_TS).fetch(TF.M5, 10**7))
        src = f"MOCK random-walk data, {a.mock_days} days (results say nothing about real edge)"
    print("data:", src)
    variants = [("off", False), ("on", True)] if a.compare else [(a.invalidate, a.invalidate == "on")]
    for name, flag in variants:
        rep = run(m5, warmup_days=a.warmup_days, params=replace(DEFAULT_PARAMS, invalidate_on_close_inside=flag,
                                                                hack_enabled=a.hack == "on"))
        rep["config"] = {"invalidate_on_close_inside": flag, "hack_enabled": a.hack == "on", "data": src}
        out = a.out if len(variants) == 1 else a.out.replace(".json", f".invalidate_{name}.json")
        with open(out, "w") as f:
            json.dump(rep, f, indent=1)
        print(_table(rep, f"early exit {name.upper()}  →  {out}"))


if __name__ == "__main__":
    main()
