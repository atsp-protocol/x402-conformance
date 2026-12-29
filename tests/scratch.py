"""The one place where the tests make a git repository (XC-602). Git tidies up by itself: a commit starts
`git maintenance run --auto` in the background, which moves the objects of a repository while a test clones it, and the clone
ends with 'failed to copy file'. Both switches are written into the repository's own configuration, so that every later git
command there is quiet as well, a program's under test too. tests/test_scratch_repositories.py names a test that makes one by
itself."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

SWITCHES = {"gc.auto": "0", "maintenance.auto": "false"}


def _git(*args: str) -> None:
    # none of the caller's GIT_DIR and its like: they'd lead the command to another repository
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", *args], capture_output=True, text=True, env=env, check=False)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)}: rc {r.returncode}\n{r.stderr[-2000:]}")


def init(at: str | Path, *options: str) -> None:
    """`git init -q` of `at`, with both switches off before anything else happens there."""
    _git("init", "-q", *options, str(at))
    for name, value in SWITCHES.items():
        _git("-C", str(at), "config", name, value)


def clone(source: str | Path, at: str | Path, *options: str) -> None:
    """`git clone -q` of `source` into `at`; -c writes a switch into the new repository's configuration."""
    off = [x for name, value in SWITCHES.items() for x in ("-c", f"{name}={value}")]
    _git("clone", "-q", *off, *options, str(source), str(at))
