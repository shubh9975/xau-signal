"""v5.25.8 audit, second batch: snapshot overlay (M11), old swept pools (M6), type drift (M12) and repository hygiene (M14-M20).
Display / packaging only: no signal, zone, channel, pattern or risk rule is involved."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.data.m1_backfill import M1Backfill
from app.engine.entities import TF
from app.engine.sweeps import detect_sweeps
from app.main import create_app
from app.models import schemas as S
from app.workers.engine_runner import K_FEED, k_snap
from tests.test_ict_v5258 import ATR, BASE, OLD, end, pools_at, series

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


# ---- M11: the current feed status goes onto the TOP-LEVEL fields ----------------------------------------------------------------
def test_snapshot_overlay_sets_the_top_level_fields_whatever_the_json_order():
    app = create_app(Settings(feeds=["mock"], history_bars=150))
    with TestClient(app) as c:
        for _ in range(200):
            if c.get("/api/v1/snapshot").status_code == 200:
                break
            time.sleep(0.05)

        async def fake_get(key, real=app.state.store.get_json):
            if key == k_snap("intraday"):          # a nested object with the same field names comes FIRST
                return {"price": {"data_status": "LIVE", "is_mock": False}, "data_status": "LIVE", "is_mock": False}
            if key == K_FEED:
                return {"status": "STALE", "is_mock": True}
            return await real(key)

        app.state.store.get_json = fake_get
        body = c.get("/api/v1/snapshot").json()
    assert (body["data_status"], body["is_mock"]) == ("STALE", True)
    assert body["price"] == {"data_status": "LIVE", "is_mock": False}


# ---- M6: an old pool that was swept stays listed ---------------------------------------------------------------------------------
def test_old_swept_pool_stays_while_its_sweep_is_active_even_with_one_close_back_beyond():
    rows = OLD + [(122, 104, 112), (121, 110, 120.4)]                  # one close above 120: not yet accepted (needs 2)
    assert [p["status"] for p in pools_at(rows, level=120)] == ["SWEPT"]
    assert pools_at(rows, level=120)[0]["sweep_id"] is None and pools_at(rows, level=120)[0]["counts"] is False
    assert pools_at(rows + [(121.5, 118, 120.8)], level=120) == []     # two closes above: accepted, dropped as before


def test_a_poke_while_young_does_not_hide_a_later_sweep_of_the_old_pool():
    young_poke = (131, 108, 119)                                       # closed back, but too deep (> 0.9 ATR): no sweep
    rows = BASE + [(120, 108), (108, 96), (104, 95), (103, 95), (105, 97), young_poke] + [(104, 95)] * 64 + [(122, 104, 112)]
    cs = series(TF.H1, rows)
    assert [s for s in detect_sweeps(cs, TF.H1, ATR, end(cs, TF.H1), include_inactive=True) if s["level"] == 120] == []
    assert [(p["status"], p["sweep_id"], p["swept_ts"]) for p in pools_at(rows, level=120)] == [("SWEPT", None, cs[-1].ts)]


# ---- M12: the frontend types declare what the backend sends ----------------------------------------------------------------------
TYPES = (ROOT / "frontend" / "src" / "lib" / "types.ts").read_text()


def interface(name: str) -> str:
    start = TYPES.index(f"export interface {name} ")
    depth = 0
    for i in range(TYPES.index("{", start), len(TYPES)):
        depth += {"{": 1, "}": -1}.get(TYPES[i], 0)
        if depth == 0:
            return TYPES[start:i]
    raise AssertionError(name)


def declares(body: str, field: str) -> bool:
    return re.search(rf"(?<![\w]){field}\??:", body) is not None


@pytest.mark.parametrize("model,iface", [(S.SignalSnapshot, "SignalSnapshot"), (S.FeedStatusOut, "FeedStatus"),
                                         (S.ZoneOut, "Zone"), (S.Setup, "Setup"), (S.PatternOut, "Pattern"),
                                         (S.SignalAlert, "SignalAlert")])
def test_every_schema_field_is_typed(model, iface):
    assert [f for f in model.model_fields if not declares(interface(iface), f)] == []


def test_untyped_dict_fields_are_typed_too():
    stats = M1Backfill(None, None).stats
    assert [k for k in stats if not declares(interface("M1BackfillStats"), k)] == []
    assert all(declares(interface("LevelSignal"), k) for k in ("zone_id", "pattern_ref"))
    assert declares(interface("LiveSignal"), "pattern_ref")
    assert all(declares(interface("ChannelSignal"), k) for k in ("upper_slope", "lower_slope", "resolution"))
    assert "touch_ts?: number[] }" in interface("SignalSnapshot")


# ---- M14-M20: repository hygiene -------------------------------------------------------------------------------------------------
# v5.25.9 (user decision, private repository): only heavy / temporary files are ignored. The .env files and the data folders are TRACKED.
IGNORED = ["server.log", "backend/x.log", "release.zip", "fix.patch", "frontend/dist/a.js", "backend/.venv/bin/python",
           "frontend/node_modules/a/index.js", "backend/app/__pycache__/a.pyc", "backend/.pytest_cache/v", ".DS_Store"]
KEPT = ["backend/.env", "frontend/.env", ".env", "backend/.env.example", "frontend/.env.example", "backend/data/mode_state.json",
        "backend/data/paper_level_trades.csv", "data/xau_m5.csv", "backend/app/data/m1_backfill.py", "backend/app/data/adapters/twelvedata.py",
        "backend/marked_levels.json", "backend/scripts/make_patch.py", "setup_env.sh", "CLAUDE.md"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_gitignore_keeps_source_and_drops_secrets_and_generated_files(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    shutil.copy(ROOT / ".gitignore", work / ".gitignore")
    (work / "frontend").mkdir()
    shutil.copy(ROOT / "frontend" / ".gitignore", work / "frontend" / ".gitignore")
    for rel in IGNORED + KEPT:
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).touch()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    git = ["git", "--git-dir", str(tmp_path / "g"), "--work-tree", str(work)]
    subprocess.run(git + ["init", "-q"], check=True, env=env, cwd=work)
    seen = set(subprocess.run(git + ["ls-files", "--others", "--exclude-standard"], check=True, env=env, cwd=work,
                              capture_output=True, text=True).stdout.split())
    assert [p for p in IGNORED if p in seen] == []
    assert [p for p in KEPT if p not in seen] == []


def test_dockerignore_keeps_secrets_data_and_the_venv_out_of_the_build_context():
    lines = (BACKEND / ".dockerignore").read_text().split("\n")
    assert {".env", ".env.*", ".venv", "data", "*.log", "*.zip"} <= set(lines)
    assert "app/data" not in lines and "**/data" not in lines


def test_env_example_lists_every_setting_without_breaking_a_fresh_copy():
    text = (BACKEND / ".env.example").read_text()
    listed = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.M))
    assert sorted(f.upper() for f in Settings.model_fields if f.upper() not in listed) == []
    assert re.search(r"^TWELVEDATA_API_KEY=[ \t]*(#.*)?$", text, re.M), "the key stays empty: start.sh checks for a value"
    fresh = Settings(_env_file=str(BACKEND / ".env.example"))      # an added empty "KEY=" would fail validation here
    assert fresh.twelvedata_api_key == "" and fresh.symbol == "XAU/USD"
    assert "VITE_API_URL=" in (ROOT / "frontend" / ".env.example").read_text()


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("awk") is None, reason="needs bash and awk")
def test_setup_env_never_puts_the_key_on_a_command_line(tmp_path):
    shutil.copy(ROOT / "setup_env.sh", tmp_path / "setup_env.sh")
    (tmp_path / "backend").mkdir()
    shutil.copy(BACKEND / ".env.example", tmp_path / "backend" / ".env.example")
    bin_dir, argv_log = tmp_path / "bin", tmp_path / "argv.txt"
    bin_dir.mkdir()
    for tool in ("awk", "sed", "grep"):                            # record every argument, then run the real tool
        shim = bin_dir / tool
        shim.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" >> "{argv_log}"\nexec "{shutil.which(tool)}" "$@"\n')
        shim.chmod(0o755)
    fake = "k" * 32
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    r = subprocess.run(["bash", str(tmp_path / "setup_env.sh")], input=fake + "\n", text=True, capture_output=True, env=env)
    written = tmp_path / "backend" / ".env"
    assert r.returncode == 0, r.stderr
    assert f"\nTWELVEDATA_API_KEY={fake}\n" in written.read_text()
    assert fake not in argv_log.read_text() and fake not in r.stdout + r.stderr
    assert written.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(shutil.which("patch") is None, reason="patch not installed")
def test_make_patch_has_clean_headers_skips_env_files_and_applies(tmp_path):
    old, new = tmp_path / "old-tree", tmp_path / "new-tree"
    marker = "-".join(["do", "not", "copy"])
    for root, body in ((old, "a = 1\n"), (new, "a = 2")):
        (root / "backend" / "app" / "data").mkdir(parents=True)
        (root / "backend" / "app" / "data" / "x.py").write_text(body)
        (root / "backend" / ".env").write_text(f"K={marker}{body}")
    (new / "backend" / "added.py").write_text("b = 3\n")
    out = tmp_path / "p.patch"
    subprocess.run([sys.executable, str(BACKEND / "scripts" / "make_patch.py"), str(old), str(new), str(out)], check=True, capture_output=True)
    text = out.read_text()
    assert marker not in text and ".env" not in text and str(tmp_path) not in text and "old-tree" not in text
    assert [ln for ln in text.splitlines() if ln.startswith(("--- ", "+++ "))] == [
        "--- /dev/null", "+++ b/backend/added.py", "--- a/backend/app/data/x.py", "+++ b/backend/app/data/x.py"]
    subprocess.run(["patch", "-p1", "-s", "-i", str(out)], cwd=old, check=True)
    assert (old / "backend/app/data/x.py").read_text() == "a = 2" and (old / "backend/added.py").read_text() == "b = 3\n"
