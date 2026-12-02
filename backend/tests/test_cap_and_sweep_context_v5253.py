"""v5.25.3: the 1 trade/day COUNTS cap survives restarts (the ledger CSV is part of the count), ingestion/closing is
idempotent by id, and `sweep_context` is a new LAST CSV column (safe migration, context only)."""
from __future__ import annotations

import csv

from app.engine.entities import Candle
from app.engine.paper_tracker import CSV_COLUMNS, PaperTracker, closed_rows
from tests.test_pin_paper_v524 import sig

DAY = 1_800_000_000 // 86400 * 86400            # a UTC midnight
H = 3600


def _close_it(t: PaperTracker, ts: int) -> None:
    t.update([Candle(ts, 100, 100, 80, 85)], ts + 300)          # low 80 < SL 88 -> stopped out, logged to the CSV


def test_cap_still_blocks_after_a_restart_and_the_next_utc_day_is_free(tmp_path):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    assert t.ingest([sig("A", DAY + 10 * H)]) == 1
    _close_it(t, DAY + 10 * H)
    assert t.views("counts")[0]["status"] == "SL"
    t2 = PaperTracker(log, st)                                      # RESTART: closed trades are ids only in memory
    assert t2.trades == {}
    t2.ingest([sig("B", DAY + 12 * H)])
    assert [v["book"] for v in t2.views()] == ["shadow"]            # same UTC day -> over the cap -> shadow, not COUNTS
    t2.ingest([sig("C", DAY + 86400 + 1 * H)])                      # next UTC day is NOT blocked
    assert {v["id"]: v["book"] for v in t2.views()}["C"] == "counts"


def test_the_day_is_fixed_by_opened_utc_and_book_comes_from_the_column_not_the_outcome(tmp_path):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    t.ingest([sig("W", DAY + 5 * H), sig("X", DAY + 6 * H, counts=False, extra=True)])   # W counts, X is shadow
    _close_it(t, DAY + 5 * H)
    t.update([Candle(DAY + 6 * H, 100, 100, 80, 85)], DAY + 6 * H + 300)
    t2 = PaperTracker(log, st)
    assert t2._counts_on_day(DAY // 86400) == 1                     # the shadow row is not a COUNTS slot
    assert t2._counts_on_day(DAY // 86400 + 1) == 0
    # a COUNTS row that LOST and a COUNTS row that WON both hold the day (outcome is irrelevant)
    t2.ingest([sig("Y", DAY + 20 * H)])
    assert {v["id"]: v["book"] for v in t2.views()}["Y"] == "shadow"


def test_an_open_trade_in_memory_and_in_the_csv_is_counted_once_and_duplicate_csv_rows_do_not_skew(tmp_path):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st, max_trades_per_day=2)
    t.ingest([sig("A", DAY + 2 * H)])
    _close_it(t, DAY + 2 * H)
    rows = list(csv.DictReader(open(log)))
    with open(log, "a", newline="") as f:                            # the same row twice more (double-write by a 2nd process)
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writerow(rows[0]); w.writerow(rows[0])
    t2 = PaperTracker(log, st, max_trades_per_day=2)
    assert t2._counts_on_day(DAY // 86400) == 1                     # not 3
    t2.trades["A"] = PaperTracker(log, st).trades.get("A") or t.trades["A"]   # the same id also in memory: still one
    assert t2._counts_on_day(DAY // 86400) == 1
    assert len([r for r in closed_rows(log) if r["id"] == "A"]) == 1  # read once; the file itself is never rewritten
    assert len(list(csv.DictReader(open(log)))) == 3


def test_two_processes_closing_the_same_trade_write_one_ledger_row(tmp_path):
    log, st1, st2 = str(tmp_path / "c.csv"), str(tmp_path / "s1.json"), str(tmp_path / "s2.json")
    a, b = PaperTracker(log, st1), PaperTracker(log, st2)           # an old server and a new one overlapping on restart
    for t in (a, b):
        t.ingest([sig("DUP", DAY + 3 * H)])
    _close_it(a, DAY + 3 * H)
    _close_it(b, DAY + 3 * H)                                       # b has not re-read the file yet
    assert [r["id"] for r in csv.DictReader(open(log))].count("DUP") == 1


def test_ingest_is_idempotent_by_id_across_a_restart(tmp_path):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    t.ingest([sig("Z", DAY + H)])
    _close_it(t, DAY + H)
    t2 = PaperTracker(log, st)
    assert t2.ingest([sig("Z", DAY + H)]) == 0 and t2.trades == {}


# ---- sweep_context ----------------------------------------------------------------------------------------------
def test_sweep_context_is_the_last_column_and_the_rest_of_the_header_is_unchanged():
    assert CSV_COLUMNS[-1] == "sweep_context" and CSV_COLUMNS[-2] == "zone_tf" and CSV_COLUMNS[0] == "id"
    assert len(CSV_COLUMNS) == len(set(CSV_COLUMNS))


def test_sweep_context_is_written_at_ingest_and_persists_through_the_csv_and_state(tmp_path):
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    t.ingest([sig("S1", DAY + H, sweep_context={"id": "sweep-bearish-H1-123", "level": 3633.0, "type": "bearish"}),
              sig("S2", DAY + 86400 + H)])
    assert PaperTracker(log, st).trades["S1"].sweep_context == "sweep-bearish-H1-123"      # survives a restart while open
    t.update([Candle(DAY + H, 100, 100, 80, 85), Candle(DAY + 86400 + H, 100, 100, 80, 85)], DAY + 86400 + H + 300)
    rows = {r["id"]: r for r in csv.DictReader(open(log))}
    assert rows["S1"]["sweep_context"] == "sweep-bearish-H1-123" and rows["S2"]["sweep_context"] == ""
    assert {r["id"]: r["sweep_context"] for r in closed_rows(log)}["S1"] == "sweep-bearish-H1-123"


def test_a_sweep_never_changes_the_book_or_takes_a_slot(tmp_path):
    t = PaperTracker(str(tmp_path / "c.csv"), "")
    t.ingest([sig("N", DAY + H, counts=False, extra=False, sweep_context={"id": "sweep-x"})])   # sweep-only: no counts/extra
    assert t.trades == {}                                            # a sweep alone never creates a trade
    t.ingest([sig("N2", DAY + H, counts=False, tradeable=True, sweep_context={"id": "sweep-y"})])
    assert [v["book"] for v in t.views()] == ["shadow"] and t._counts_on_day(DAY // 86400) == 0


def test_header_migration_adds_sweep_context_last_keeps_rows_and_makes_a_premigrate_backup(tmp_path):
    log = tmp_path / "c.csv"
    old = [c for c in CSV_COLUMNS if c != "sweep_context"]
    with open(log, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=old)
        w.writeheader()
        w.writerow({**{c: "" for c in old}, "id": "OLD1", "book": "counts", "side": "BUY", "tf": "H1",
                    "opened_utc": "2026-11-20 10:00", "entry": "100", "outcome": "SL", "r": "-1.0"})
    before = log.read_text()
    t = PaperTracker(str(log), "")
    t.ingest([sig("NEW1", DAY + H, sweep_context={"id": "sweep-bullish-H1-9"})])
    _close_it(t, DAY + H)
    bak = tmp_path / "c.csv.premigrate.bak"
    assert bak.read_text() == before                                # untouched copy of the old file
    rows = list(csv.DictReader(open(log)))
    assert list(rows[0].keys()) == CSV_COLUMNS                      # same order, new column LAST
    assert [r["id"] for r in rows] == ["OLD1", "NEW1"]
    assert rows[0]["sweep_context"] == "" and rows[0]["entry"] == "100" and rows[0]["outcome"] == "SL"
    assert rows[1]["sweep_context"] == "sweep-bullish-H1-9"


def test_an_older_premigrate_backup_is_never_overwritten(tmp_path):
    log = tmp_path / "c.csv"
    (tmp_path / "c.csv.premigrate.bak").write_text("precious older backup\n")
    old = [c for c in CSV_COLUMNS if c != "sweep_context"]
    with open(log, "w", newline="") as f:
        csv.DictWriter(f, fieldnames=old).writeheader()
    t = PaperTracker(str(log), "")
    t.ingest([sig("Q", DAY + H)])
    _close_it(t, DAY + H)
    assert (tmp_path / "c.csv.premigrate.bak").read_text() == "precious older backup\n"
    assert len(list(tmp_path.glob("c.csv.premigrate.*.bak"))) == 1
