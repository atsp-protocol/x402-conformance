"""What a test gives a step of pages.yml that it runs itself. The step reads pyproject.toml with tomllib, which the runner's
Python has and 3.10 lacks; this suite runs there too, so below 3.11 the step gets the copy that pip carries."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def step_env(folder: str | Path, **more: str) -> dict[str, str]:
    """This process's environment and `more`, without its PYTHONPATH: the step has none. `folder` is the test's own."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | more
    if sys.version_info < (3, 11):
        lib = Path(folder, "lib-for-the-step")
        lib.mkdir(exist_ok=True)
        (lib / "tomllib.py").write_text("from pip._vendor.tomli import load, loads\n", encoding="utf-8")
        env["PYTHONPATH"] = str(lib)
    return env
