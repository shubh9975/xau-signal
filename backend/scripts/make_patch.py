"""Write a clean cumulative patch between two project folders (for review hand-offs).

    python3 backend/scripts/make_patch.py <old_folder> <new_folder> <out.patch>      # apply with: patch -p1 < out.patch

Headers are only "--- a/<path>" / "+++ b/<path>": no folder names, no timestamps, no command-line options, so a patch never
carries a local machine path. Env files (every ".env*" except ".env.example"), runtime data, logs, archives and build output
are never read. Binary files that differ are listed on stdout and left out. Standard library only.
"""
from __future__ import annotations

import difflib
import os
import sys

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist", "build", "zone_truth_bars"}
SKIP_ROOT_DATA = ("data/", "backend/data/")          # NOT backend/app/data/, which is source
SKIP_SUFFIXES = (".log", ".zip", ".tsbuildinfo", ".corrupt", ".tmp", ".pyc")


def wanted(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    if name.startswith(".env") and name != ".env.example":
        return False
    if name == ".DS_Store" or name.endswith(SKIP_SUFFIXES) or rel.startswith(SKIP_ROOT_DATA):
        return False
    return not (rel.startswith("backend/backtest/report") and name.endswith(".json"))


def files(root: str) -> set[str]:
    out: set[str] = set()
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            path = os.path.join(folder, n)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if not os.path.islink(path) and wanted(rel):          # decided by name, before anything is opened
                out.add(rel)
    return out


def lines(root: str, rel: str, present: bool) -> list[str] | None:
    """The file's lines, [] when it does not exist on that side, None when it is not UTF-8 text."""
    if not present:
        return []
    with open(os.path.join(root, rel), "rb") as f:
        raw = f.read()
    if b"\0" in raw:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    parts = text.split("\n")                                      # only "\n" ends a line for `patch`
    return [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def make_patch(old: str, new: str) -> tuple[str, list[str]]:
    a, b = files(old), files(new)
    out: list[str] = []
    binary: list[str] = []
    for rel in sorted(a | b):
        x, y = lines(old, rel, rel in a), lines(new, rel, rel in b)
        if x is None or y is None:
            if rel not in a or rel not in b or open(os.path.join(old, rel), "rb").read() != open(os.path.join(new, rel), "rb").read():
                binary.append(rel)
            continue
        diff = difflib.unified_diff(x, y, f"a/{rel}" if rel in a else "/dev/null", f"b/{rel}" if rel in b else "/dev/null")
        for line in diff:
            out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out), binary


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    old, new, dest = argv
    text, binary = make_patch(old, new)
    with open(dest, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print(f"{text.count(chr(10) + '+++ ')} text files in the patch")
    for rel in binary:
        print("binary, not in the patch:", rel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
