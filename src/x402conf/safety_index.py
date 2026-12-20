"""The Safety Index (XC-282): a grade of the run the caller made, returned to the caller and never published.

The index reads one results directory (the run the caller made or passed in), grades only the checks that ran in it,
links every grade to the evidence file and check it rests on, and lists what did not run or does not apply without
grading it. It writes nothing: no file under matrix/, docs/site/ or anywhere else. It looks nothing up: it never grades
a project from a name, a URL or the matrix, only the evidence it is given.

    python3 -m x402conf.safety_index <results directory> [--target <target>]     (prints the index as JSON)

Grades:
  A     every graded check passed
  B     a check failed, and every failure is a warning
  C     at least one check of error severity failed
  none  nothing in the run could be graded

complete is false when any check was unsupported, and grade_covers then says the grade covers only what was graded.

A check the probe could not grade (status unsupported: a network or scheme it cannot pay on) is listed apart, like a
check that does not apply, and never counts as a failure: the run says nothing about it either way.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import cli as C
from . import tiers as T

SCHEMA = "x402-conformance.safety-index/1"


class NotTheCallersRun(ValueError):
    """The request names something the given run does not contain."""


def index(results_dir: str, target: str | None = None) -> dict[str, Any]:
    """Grade the run in results_dir; with target, only that target's rows. Raises NotTheCallersRun for a missing
    directory or a target the run does not contain."""
    if not os.path.isdir(results_dir):
        raise NotTheCallersRun(f"{results_dir}: no results directory; the index grades only a run the caller made")
    rows, problems = C.collect_checked(results_dir)
    targets = sorted({r["target"] for r in rows})
    if target is not None:
        if target not in targets:
            raise NotTheCallersRun(f"{target!r} is not a target of this run (its targets: {targets}); the index grades "
                                   "only what the caller ran")
        rows = [r for r in rows if r["target"] == target]
    graded, not_applicable, unsupported = [], [], []
    for r in rows:
        entry = {"id": r["id"], "check": r["check"], "target": r["target"],
                 "evidence": {"file": r["source"], "check": r["id"]}}
        if r.get("status") == "not_applicable":
            not_applicable.append(entry)
            continue
        if _unsupported(r):
            unsupported.append(entry)
            continue
        graded.append({**entry, "pass": r["pass"], "severity": r["severity"]})
    ran = {g["id"] for g in graded} | {n["id"] for n in not_applicable} | {u["id"] for u in unsupported}
    not_run = [i for i in T.pinned_checks() if i not in ran]
    failed = [g for g in graded if not g["pass"]]
    if not graded:
        grade = "none"
    elif not failed:
        grade = "A"
    elif all(g["severity"] == "warning" for g in failed):
        grade = "B"
    else:
        grade = "C"
    complete = not unsupported
    return {
        "schema": SCHEMA,
        "run": os.path.abspath(results_dir),
        "targets": [target] if target is not None else targets,
        "grade": grade,
        # XC-302: a run with a check the probe could not grade is partial; the grade covers only what was graded.
        "complete": complete,
        "grade_covers": "every check that ran" if complete else
                        f"only the {len(graded)} graded checks: {len(unsupported)} could not be graded (see unsupported)",
        "graded": len(graded),
        "passed": len(graded) - len(failed),
        "failed": [{"id": g["id"], "evidence": g["evidence"]} for g in failed],
        "checks": graded,
        "not_applicable": not_applicable,
        "unsupported": unsupported,
        "not_run": not_run,
        "unreadable": [{"file": name, "why": why} for name, why in problems],
        "published": False,
        "note": "This index is for the caller only. It is never written to the matrix or the site, and it grades "
                "nothing but the run it was given.",
    }


def _unsupported(r: dict[str, Any]) -> bool:
    """A row the probe could not grade: collect_checked keeps it as pass False with the status in its detail (as the
    Action summary reads it, cli.py), or a row may carry the status itself."""
    d = r.get("detail")
    return r.get("status") == "unsupported" or (isinstance(d, dict) and d.get("status") == "unsupported")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m x402conf.safety_index",
                                 description="Grade the run in a results directory; print the index; write nothing.")
    ap.add_argument("results_dir")
    ap.add_argument("--target")
    a = ap.parse_args(argv)
    try:
        doc = index(a.results_dir, a.target)
    except NotTheCallersRun as e:
        print(f"safety_index: {e}", file=sys.stderr)
        return 2
    print(json.dumps(doc, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
