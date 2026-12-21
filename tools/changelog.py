#!/usr/bin/env python3
"""XC-299: changelog fragments. Each pull request adds changes/<name>.md naming its task; the release assembles them.

    python3 tools/changelog.py --check                    every fragment is non-empty and names a task (XC-nnn)
    python3 tools/changelog.py --release VERSION [DATE]   assemble the fragments, and what is still under Unreleased, under
                                                          '## VERSION (DATE)' and empty changes/
    python3 tools/changelog.py --gate --base origin/main  a pull request that changes source adds a fragment, unless a
                                                          commit on it says 'Changelog: none - <reason>'

A source file is one under src/ or ts/**/src/. A file under changes/ is not source.
"""

from __future__ import annotations

import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRAGMENTS = Path("changes")
TASK = re.compile(r"\bXC-\d+\b")
NONE = re.compile(r"^Changelog:\s*none\s*-\s*(\S.*)$", re.M)


def fragment_paths(root: Path) -> list[Path]:
    d = root / FRAGMENTS
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".md")


def fragment_problems(root: Path) -> list[str]:
    out = []
    for p in fragment_paths(root):
        text = p.read_text(encoding="utf-8").strip()
        if not text:
            out.append(f"{p.name}: empty fragment")
        elif not TASK.search(text):
            out.append(f"{p.name}: names no task (XC-nnn)")
    return out


def task_order(entry: str) -> tuple[int, str]:
    m = TASK.search(entry)
    return (int(m.group(0)[3:]) if m else 0, entry)


def release(root: Path, version: str, date: str) -> str:
    """Move every fragment, and every entry still under Unreleased, to '## VERSION (DATE)' in CHANGELOG.md, and remove
    the fragments. A section VERSION already has is kept: it takes the new date and the new entries go first in it."""
    frags = fragment_paths(root)
    problems = fragment_problems(root)
    if problems:
        raise SystemExit("; ".join(problems))
    changelog = root / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8")
    m = re.search(r"^## Unreleased\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not text.startswith("# Changelog") or not m:
        raise SystemExit("CHANGELOG.md has no Unreleased heading to release under")
    left = m.group(1).strip()
    bodies = [p.read_text(encoding="utf-8").strip() for p in frags]
    entries = [b if b.startswith("- ") else f"- {b}" for b in sorted(bodies, key=task_order)] + ([left] if left else [])
    if not entries:
        raise SystemExit("nothing to release: no fragment and no Unreleased entry")
    heading = f"## {version} ({date})"
    rest = text[m.end():]
    old = re.search(rf"^## {re.escape(version)} \([^)\n]*\)\n", rest, re.M)
    if old:
        rest = rest[:old.start()] + heading + "\n" + "\n".join(entries) + "\n" + rest[old.end():]
    else:
        rest = heading + "\n" + "\n".join(entries) + "\n" + ("\n" + rest if rest else "")
    changelog.write_text(text[:m.start()] + "## Unreleased\n\n" + rest, encoding="utf-8")
    for p in frags:
        p.unlink()
    return heading


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def changed_files(root: Path, base: str) -> list[str]:
    """Every path the branch changes; a fragment it only deletes is left out, so removing one never counts as adding."""
    out = []
    for line in git(root, "diff", "--name-status", "--no-renames", f"{base}...HEAD").splitlines():
        status, path = line.split("\t", 1)
        if not (status == "D" and path.startswith("changes/")):
            out.append(path)
    return out


def is_source(path: str) -> bool:
    if path.startswith("changes/"):
        return False
    return path.startswith("src/") or path.startswith("ts/src/") or (path.startswith("ts/") and "/src/" in path)


def gate_problems(changed: list[str], messages: list[str]) -> list[str]:
    """A pull request that changes source needs a fragment, or a commit that says why it has none."""
    if not any(is_source(p) for p in changed):
        return []
    if any(p.startswith("changes/") and p.endswith(".md") for p in changed):
        return []
    for m in messages:
        found = NONE.search(m)
        if found and found.group(1).strip():
            return []
    src = sorted(p for p in changed if is_source(p))[:3]
    return [f"changes source ({', '.join(src)}) with no changes/<name>.md fragment, and no commit says "
            "'Changelog: none - <reason>'"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--release", nargs="+", metavar=("VERSION", "DATE"))
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--base", default="origin/main")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.release:
        version = a.release[0]
        date = a.release[1] if len(a.release) > 1 else datetime.date.today().isoformat()
        print(f"released {release(root, version, date)}")
        return 0
    if a.gate:
        changed = changed_files(root, a.base)
        messages = git(root, "log", "--format=%B%x00", f"{a.base}..HEAD").split("\x00")
        problems = gate_problems(changed, messages)
    else:
        problems = fragment_problems(root)
    for x in problems:
        print(x, file=sys.stderr)
    print(f"{len(problems)} problem(s)" if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
