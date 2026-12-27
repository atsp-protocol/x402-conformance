#!/usr/bin/env python3
"""XC-456: does a fresh run of a stock example server agree with its kept run?

    python3 tools/impl_matrix_agree.py FRESH KEPT     two run.json files of `x402conf-svm probe`; rc 0 when they agree

They are compared by check id and verdict, never by their number: a check that is newer than the kept run is named and turns
nothing red. Red: a check of the kept run that is gone or has another verdict, a new check that failed (these are stock
servers), and a run without results. No kept run is ever changed here."""

from __future__ import annotations

import json
import sys
from typing import Any


def verdicts(run: Any) -> dict[str, str]:
    """Check id to verdict. A check that stands twice has to say the same twice, or it counts as failed."""
    out: dict[str, str] = {}
    for r in run.get("results", []) if isinstance(run, dict) else []:
        cid = str(r.get("check", "")).split(" ")[0].rstrip(":")
        said = str(r.get("status") or ("pass" if r.get("pass") else "fail"))
        out[cid] = said if out.get(cid, said) == said else "fail"
    return {k: v for k, v in out.items() if k}


def compare(fresh: Any, kept: Any) -> tuple[list[str], list[str]]:
    """(what is wrong, what is only new)"""
    now, then = verdicts(fresh), verdicts(kept)
    wrong = [f"the {name} run has no results" for name, run in (("fresh", now), ("kept", then)) if not run]
    if wrong:
        return wrong, []
    for cid, was in then.items():
        if cid not in now:
            wrong.append(f"{cid} is gone: the kept run says {was}")
        elif now[cid] != was:
            wrong.append(f"{cid} says {now[cid]}, and the kept run says {was}")
    new = {cid: v for cid, v in now.items() if cid not in then}
    wrong += [f"{cid} is new and failed on a stock server" for cid, v in new.items() if v == "fail"]
    return wrong, [f"{cid} is not in the kept run: {v}" for cid, v in new.items()]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    runs = []
    for path in argv:
        with open(path, encoding="utf-8") as f:
            runs.append(json.load(f))
    wrong, new = compare(*runs)
    for line in new + [f"RED {w}" for w in wrong]:
        print(line)
    print(f"impl_matrix_agree: {len(verdicts(runs[1]))} checks of the kept run, {len(new)} new, {len(wrong)} problem(s)")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
