"""A docker for tests that have none: a program of that name, first on the PATH. `run` has its container made MADE_AFTER
seconds later by a daemon that outlives the command, as docker's does, and stays until the container is gone; a container is
a file in `box`, named as it is."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = """#!/usr/bin/env python3
import os, subprocess, sys, time
box, cmd, a = os.environ["BOX"], sys.argv[1], sys.argv[2:]
name = a[a.index("--name") + 1] if cmd == "run" else a[-1]
up = os.path.join(box, name)
if cmd != "build":
    with open(os.path.join(box, "asked"), "a") as f: f.write(" ".join([cmd, *(a if cmd != "run" else [name])]) + chr(10))
if cmd == "run":
    late = f"import time; time.sleep({os.environ['MADE_AFTER']}); open({up!r}, 'w').close()"
    subprocess.Popen([sys.executable, "-c", late], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while not os.path.exists(up): time.sleep(0.05)
    while os.path.exists(up): time.sleep(0.05)
elif cmd in ("kill", "rm"):
    if not os.path.exists(up): sys.exit(1)
    if cmd == "kill": time.sleep(float(os.environ.get("KILL_TAKES", "0")))
    os.remove(up)
"""


class StandInDocker:
    def __init__(self, folder: str) -> None:
        self.box = Path(folder, "box")
        self.box.mkdir()
        self.folder = folder
        Path(folder, "docker").write_text(PROGRAM, encoding="utf-8")
        Path(folder, "docker").chmod(0o755)

    def env(self, **more: str) -> dict[str, str]:
        return {**os.environ, "BOX": str(self.box), "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}", **more}

    def up(self) -> list[str]:
        return sorted(p.name for p in self.box.iterdir() if p.name != "asked")

    def asked(self) -> list[list[str]]:
        """What was asked of it, in order; an image that is taken away is not a container."""
        said = [w.split() for w in Path(self.box, "asked").read_text(encoding="utf-8").splitlines()]
        return [w for w in said if w[0] != "image"]

    def told_to_stop(self, test: unittest.TestCase, args: list[str], env: dict[str, str]) -> None:
        """tools/maintainer_run.py as a program: told to stop once its container is up, and once more while it cleans up."""
        env = {**env, **{k: v for k, v in self.env().items() if k in ("BOX", "PATH")}, "MADE_AFTER": "0.2", "KILL_TAKES": "1"}
        p = subprocess.Popen([sys.executable, str(ROOT / "tools" / "maintainer_run.py"), *args], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        until = time.monotonic() + 60
        while not self.up() and p.poll() is None and time.monotonic() < until:
            time.sleep(0.05)
        test.assertEqual(len(self.up()), 1, "its container is up")
        p.send_signal(signal.SIGTERM)
        time.sleep(0.5)
        p.send_signal(signal.SIGTERM)
        said = p.communicate(timeout=60)
        test.assertEqual((p.returncode, self.up()), (143, []), said)
