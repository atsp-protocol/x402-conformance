"""The files of this repository under a folder: what a test reads when it goes over the whole tree. A neighbour may have
installed something in there (tools/quickstart.sh puts a Python environment into examples/fastapi), and the pages of an
installed package are not ours."""

from __future__ import annotations

import os
from collections.abc import Collection, Iterator
from pathlib import Path

NEVER = frozenset({".git", "node_modules", ".next", "__pycache__"})


def our_files(folder: str | Path, skip: Collection[str] = ()) -> Iterator[Path]:
    """Every file below `folder`, in order, as a path that begins with it. Never below a folder of NEVER or `skip`, and never
    in a Python environment, whatever its name: that is a folder with a pyvenv.cfg."""
    for at, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in NEVER and d not in skip
                         and not os.path.exists(os.path.join(at, d, "pyvenv.cfg")))
        yield from (Path(at, n) for n in sorted(names))
