"""The commit this copy of the suite was built from (XC-387), or None. Never guessed, and never another repository's.

In a checkout of this repository git says it, and a file left from an earlier build is not read; with changes to tracked
files that are not committed it is None, because the commit is not what ran. An installed package mostly stands inside
its user's own repository, so git counts only where this package's own source is tracked at its own place. Outside a
checkout the file that tools/source_commit.py wrote before the build is read."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHA = re.compile(r"[0-9a-f]{40}")
OURS = ("src/x402conf/source_commit.py", "tools/source_commit.py", "ts/src/source-commit.ts")   # no other tree has all three


def _git(root: Path, *args: str) -> str | None:
    # a hook's GIT_DIR names another repository; and `git status` would refresh the index, a write under the user's lock
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_OPTIONAL_LOCKS": "0"}
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def checkout_head(root: Path) -> str | None:
    """The checked-out commit when `root` is the top of a checkout of this repository, else None."""
    if _git(root, "rev-parse", "--show-prefix") != "\n" or _git(root, "ls-files", "--error-unmatch", "--", *OURS) is None:
        return None
    head = (_git(root, "rev-parse", "HEAD") or "").strip()
    return head if SHA.fullmatch(head) else None


def changes(root: Path) -> list[str]:
    """Tracked files with changes that are not committed; an unreadable answer counts as one."""
    out = _git(root, "status", "--porcelain", "--untracked-files=no")
    return ["(git status gave no answer)"] if out is None else out.splitlines()


def source_commit(here: Path = HERE) -> str | None:
    root = here.parent.parent
    head = checkout_head(root)
    if head is not None:
        return None if changes(root) else head
    try:
        text = (here / "source_commit.txt").read_text(encoding="utf-8").strip()
        text = text.split()[0] if text else ""   # a second word says whether it is a release (fix_page.py)
    except (OSError, UnicodeDecodeError):
        return None
    return text if SHA.fullmatch(text) else None
