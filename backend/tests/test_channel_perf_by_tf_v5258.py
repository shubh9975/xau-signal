"""v5.25.8: the shadow_channel performance row split by CHANNEL timeframe (ledger `zone_tf`), next to the unchanged mixed total."""
from app.api.perf import build_summary, level_views
from app.engine.channels import CHANNEL_TFS
from app.engine.paper_tracker import PaperTracker
from tests.test_pin_paper_v524 import bar, sig
from tests.test_signal_summary_v5257 import TS, ledger

TFS = [t.value for t in CHANNEL_TFS]


def ch(sid, ts, channel_tf, confirm_tf="M5"):
    return sig(sid, ts, counts=False, trigger_type="channel_breakout", tradeable=True, tf=confirm_tf, zone_tf=channel_tf)


def real_ledger(tmp_path, monkeypatch):
    """Through the real tracker: every trade closes (CSV) or stays open (state file), then is read back as /performance does."""
    log, st = str(tmp_path / "c.csv"), str(tmp_path / "s.json")
    t = PaperTracker(log, st)
    t.ingest([ch("m5-loss", TS, "M5"), ch("h4-win", TS + 600, "H4"), ch("m5-loss2", TS + 1800, "M5", "M15"),
              ch("w1-win", TS + 2400, "W1"), ch("d1-open", TS + 4000, "D1"),
              sig("live1", TS + 5000), sig("other", TS + 5100, counts=False, extra=True, zone_tf="H1")])
    t.update([bar(TS, 100, 101, 80, 85), bar(TS + 600, 100, 140, 99, 138), bar(TS + 1800, 100, 101, 80, 85),
              bar(TS + 2400, 100, 140, 99, 138), bar(TS + 4000, 100, 101, 99, 100)], TS + 4300)
    monkeypatch.setenv("PAPER_LEVEL_LOG_PATH", log)
    monkeypatch.setenv("PAPER_LEVEL_STATE_PATH", st)
    return level_views(None)


def test_each_channel_timeframe_has_its_own_bucket_keyed_by_channel_tf_not_confirm_tf(tmp_path, monkeypatch):
    s = build_summary(real_ledger(tmp_path, monkeypatch))
    by = s["shadow_channel_by_tf"]
    assert list(by) == TFS == ["M5", "M15", "M30", "H1", "H4", "D1", "W1"]
    # "m5-loss2" is an M5 channel confirmed on M15: it belongs to M5, and the M15 channel bucket stays empty
    assert (by["M5"]["signals"], by["M5"]["closed"], by["M5"]["win_rate"], by["M5"]["avg_r"]) == (2, 2, 0.0, -1.0)
    assert by["M15"]["signals"] == 0 and by["M15"]["win_rate"] is None and by["M15"]["avg_r"] is None
    assert (by["H4"]["signals"], by["H4"]["win_rate"], by["H4"]["avg_r"]) == (1, 100.0, 3.0)
    assert (by["W1"]["signals"], by["W1"]["win_rate"]) == (1, 100.0)
    assert (by["D1"]["signals"], by["D1"]["open"], by["D1"]["closed"]) == (1, 1, 0)
    assert by["H1"]["signals"] == 0                                        # the non-channel H1 shadow row is not a channel row


def test_mixed_total_is_unchanged_and_the_parts_add_up_to_it(tmp_path, monkeypatch):
    s = build_summary(real_ledger(tmp_path, monkeypatch))
    total, by = s["shadow_channel"], s["shadow_channel_by_tf"]
    assert (total["signals"], total["closed"], total["open"], total["wins"]) == (5, 4, 1, 2)
    for k in ("signals", "closed", "open", "wins", "total_r", "total_usd"):
        assert sum(b[k] for b in by.values()) == total[k], k
    assert s["live"]["signals"] == 1 and s["shadow_other"]["signals"] == 1


def test_unknown_or_blank_channel_tf_is_kept_under_other():
    base = {"book": "shadow", "trigger_type": "channel_breakout", "opened_ts": TS, "side": "BUY", "entry": 100, "sl": 90, "tp1": 120,
            "tp2": 130, "open": False, "status": "SL", "r": -1.0, "kind": "", "tf": "M5", "rr1": 2, "rr2": 3, "rr_warning": None,
            "risk_usd": 10, "pnl_usd": -10, "pnl_pips": -100, "mfe_usd": 0, "mfe_pips": 0, "mae_usd": 10, "id": "x", "closed_ts": TS}
    s = build_summary([{**base, "zone_tf": ""}, {**base, "zone_tf": "H1", "id": "y"}])
    assert s["shadow_channel_by_tf"]["other"]["signals"] == 1 and s["shadow_channel_by_tf"]["H1"]["signals"] == 1
    assert "other" not in build_summary([])["shadow_channel_by_tf"]


def test_period_filter_applies_to_the_breakdown(tmp_path, monkeypatch):
    views = real_ledger(tmp_path, monkeypatch)
    old = build_summary(views, 1, now=TS + 10 * 86400)
    assert all(b["signals"] == 0 for b in old["shadow_channel_by_tf"].values())


def test_api_returns_the_breakdown(tmp_path, monkeypatch):
    d = ledger(tmp_path, monkeypatch).get("/api/v1/performance?source=journal").json()["summary"]
    assert set(TFS) <= set(d["shadow_channel_by_tf"])
    assert sum(b["signals"] for b in d["shadow_channel_by_tf"].values()) == d["shadow_channel"]["signals"] == 3
