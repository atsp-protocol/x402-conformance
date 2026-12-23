#!/usr/bin/env python3
"""The coverage ledger, docs/coverage-ledger.json (XC-54, XC-394): what stands behind every inventoried item.

    python3 tools/coverage_ledger.py --check    exit 1 when a cell says something else than the tree shows
    python3 tools/coverage_ledger.py --write    write each cell's state and checks again; evidence, task and reason are
                                                written by hand and never by this script

A cell is in one of three states, each with its proof: MEANS says what each one says, and stands in the ledger too. An
out-of-reach reason may stand beside an open cell, and the cell is open all the same."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import open_cells  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = "docs/coverage-ledger.json"
REASONS = ("hosted-only", "mainnet-only", "needs-credentials", "needs-proprietary-runtime",
           "spec-only-no-implementation")
EVIDENCE, CHECKS, OPEN = STATES = ("evidence", "checks, no run on record", "open")
NO_TASK = "no task yet"
MEANS = {
    EVIDENCE: "a run of the suite's own on reference code, on loopback or a test network, is recorded in the folder named, "
              "with its hashes",
    CHECKS: "the catalogue has the checks named, each run against correct and faulty builds of the suite's own, and no such "
            "run on reference code is recorded; runs of listed projects stand in docs/MATRIX.md and are not counted here",
    OPEN: "the catalogue has no check for it and no run is recorded; the task named can fill it, or there is no task yet",
}
# The words by which a task's description names a kind. The ledger's languages are SDK languages, and the tasks about them
# say SDK.
KINDS = {"facilitators": r"facilitators?", "chains": r"chains?", "languages": r"languages?|SDKs?", "schemes": r"schemes?",
         "transports": r"transports?", "extensions": r"extensions?"}
# The checks that hold a chain family's own rules in their code, by hand: a published text may cite one chain's spec as the
# source of a rule for all of them, so a name in it is no check of that chain.
CHAIN_CHECKS = {"xrpl": ("P4",)}   # drops for XRP and decimal values for issued currencies, by the pinned XRPL scheme
Catalogue = Mapping[str, Mapping[str, Any]]


def tasks_of(root: str) -> dict[str, str]:
    """Every task of the contract with its description."""
    try:
        doc = json.load(open(os.path.join(root, "proofline.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(t["id"]): str(t.get("description", "")) for t in doc.get("tasks", []) if isinstance(t, dict) and t.get("id")}


def catalogue(root: str) -> Catalogue:
    return open_cells.catalogue(root if os.path.isdir(os.path.join(root, "src", "x402conf")) else ROOT)


def checks_for(kind: str, row: Mapping[str, Any], cat: Catalogue) -> list[str]:
    """The checks the catalogue has for a cell: for a scheme, a transport and an extension by the rule of
    tools/open_cells.py, for a chain by CHAIN_CHECKS. No check is about one facilitator or one language."""
    if kind in open_cells.KINDS:
        return open_cells.checks_of(str(row.get("name")), cat)
    return [c for c in CHAIN_CHECKS.get(str(row.get("name")), ()) if c in cat] if kind == "chains" else []


def written(kind: str, row: Mapping[str, Any], cat: Catalogue) -> dict[str, Any]:
    """The row with the state the tree gives it."""
    kept = {k: v for k, v in row.items() if k not in ("state", "checks")}
    if "evidence" in kept:
        return {**kept, "state": EVIDENCE}
    checks = checks_for(kind, row, cat)
    if checks:
        return {**{k: v for k, v in kept.items() if k not in ("task", "reason")}, "state": CHECKS, "checks": checks}
    return {**{k: v for k, v in kept.items() if k != "task"}, "state": OPEN, "task": kept.get("task", NO_TASK)}


def state_problems(kind: str, row: Mapping[str, Any], tasks: Mapping[str, str], cat: Catalogue) -> list[str]:
    state, checks, task = row.get("state"), checks_for(kind, row, cat), row.get("task")
    bad: list[str] = []
    if state not in STATES:
        bad.append(f"state {state!r} is none of {', '.join(repr(s) for s in STATES)}")
    if state == EVIDENCE and "evidence" not in row:
        bad.append("says 'evidence' and names no recorded run")
    if state != EVIDENCE and "evidence" in row:
        bad.append(f"names a recorded run and says {state!r}")
    if state not in (EVIDENCE, CHECKS) and checks:
        bad.append(f"waits while the catalogue has checks for it: {', '.join(checks)}")
    if state == CHECKS and (row.get("checks") != checks or not checks):
        bad.append(f"its checks are {row.get('checks')}, the catalogue has {checks}")
    if state != CHECKS and "checks" in row:
        bad.append(f"lists checks and says {state!r}")
    if state == OPEN and not task:
        bad.append(f"open with neither a task nor the words {NO_TASK!r}")
    if state in (EVIDENCE, CHECKS) and task:
        bad.append(f"says {state!r} and still waits for a task")
    if task and str(task) in tasks and not re.search(rf"\b(?:{KINDS[kind]})\b", tasks[str(task)], re.I):
        bad.append(f"the description of {task} names no {kind[:-1]}, so it can't fill this cell")
    return bad


def verify_evidence(path: str, root: str) -> list[str]:
    bad: list[str] = []
    if not isinstance(path, str) or not path.startswith("evidence/"):
        return [f"evidence link must be under evidence/: {path!r}"]
    d = os.path.join(root, path)
    sums = os.path.join(d, "SHA256SUMS")
    if not os.path.isdir(d) or not os.path.isfile(sums):
        return [f"evidence link has no SHA256SUMS: {path}"]
    seen = 0
    try:
        lines = open(sums, encoding="utf-8").read().splitlines()
    except OSError:
        return [f"cannot read {path}/SHA256SUMS"]
    for line in lines:
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 2:
            bad.append(f"{path}/SHA256SUMS: malformed line")
            continue
        digest, name = parts
        if "/" in name or "\\" in name or name in ("", ".", ".."):
            bad.append(f"{path}/SHA256SUMS: unsafe file name {name!r}")
            continue
        fp = os.path.join(d, name)
        if not os.path.isfile(fp):
            bad.append(f"{path}: file named in SHA256SUMS is missing: {name}")
            continue
        got = hashlib.sha256(open(fp, "rb").read()).hexdigest()
        if got != digest:
            bad.append(f"{path}: hash does not verify for {name}")
        seen += 1
    if not seen:
        bad.append(f"{path}/SHA256SUMS lists no files")
    return bad


def problems(doc: Any, root: str = ROOT) -> list[str]:
    if not isinstance(doc, dict):
        return ["coverage ledger is not a JSON object"]
    tasks, cat = tasks_of(root), catalogue(root)
    bad: list[str] = [] if doc.get("states") == MEANS else ["states: not the words of tools/coverage_ledger.py"]
    for kind in KINDS:
        rows = doc.get(kind)
        if not isinstance(rows, list) or not rows:
            bad.append(f"{kind}: expected a non-empty list")
            continue
        for i, row in enumerate(rows):
            label = f"{kind}[{i}]" + (f" ({row.get('name')})" if isinstance(row, dict) and row.get("name") else "")
            if not isinstance(row, dict):
                bad.append(f"{label}: row is not an object")
                continue
            if not row.get("name"):
                bad.append(f"{label}: missing name")
            has_ev, has_task, has_reason = "evidence" in row, "task" in row, "reason" in row
            if not (has_ev or has_task or has_reason or row.get("checks")):
                bad.append(f"{label}: neither evidence nor task nor out-of-reach reason")
            if "result" in row or "status" in row and row.get("status") == "gap" and not has_task:
                bad.append(f"{label}: carries a result or an untasked gap")
            if has_ev:
                ev = row.get("evidence")
                if isinstance(ev, dict):
                    ev = ev.get("path")
                bad += [f"{label}: {p}" for p in verify_evidence(ev, root)]
            bad += [f"{label}: {p}" for p in state_problems(kind, row, tasks, cat)]
            if has_task and str(row.get("task")) not in {*tasks, NO_TASK}:
                bad.append(f"{label}: task {row.get('task')!r} is not in proofline.json")
            if has_reason and row.get("reason") not in REASONS:
                bad.append(f"{label}: reason {row.get('reason')!r} is not in the fixed list")
            covered = has_ev or row.get("covered_by") or row.get("verify") or row.get("settle")
            if kind == "facilitators" and row.get("kind") == "hosted" and covered:
                bad.append(f"{label}: a hosted facilitator cannot be marked covered by a /verify or /settle run")
    return bad


def check(root: str = ROOT) -> tuple[bool, str]:
    p = os.path.join(root, LEDGER)
    try:
        doc = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, f"{LEDGER}: cannot read ({type(e).__name__})"
    bad = problems(doc, root)
    if bad:
        return False, "\n".join(f"coverage-ledger: {b}" for b in bad)
    counts = {k: len(doc[k]) for k in KINDS}
    said = [r["state"] for k in KINDS for r in doc[k]]
    none = sum(1 for k in KINDS for r in doc[k] if r.get("task") == NO_TASK)
    return True, f"coverage ledger: {counts['facilitators']} facilitators, {counts['chains']} chains, " \
                 f"{counts['languages']} languages, {counts['schemes']} schemes, {counts['transports']} transports, " \
                 f"{counts['extensions']} extensions; {said.count(EVIDENCE)} with evidence, {said.count(CHECKS)} with checks " \
                 f"and no run on record, {said.count(OPEN)} open, {none} of them with no task yet; 0 problem(s)"


def write(root: str = ROOT) -> None:
    p, cat = os.path.join(root, LEDGER), catalogue(root)
    with open(p, encoding="utf-8") as f:
        doc = json.load(f)
    head = {k: v for k, v in doc.items() if k not in KINDS and k != "states"}
    doc = {**head, "states": MEANS, **{k: [written(k, r, cat) for r in doc[k]] for k in KINDS}}
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    if a.write:
        write(a.root)
    ok, msg = check(a.root)
    print(msg)
    if a.check:
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
