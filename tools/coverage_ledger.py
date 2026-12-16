#!/usr/bin/env python3
"""Check docs/coverage-ledger.json (XC-54): every inventoried item has evidence, a task, or an out-of-reach reason."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = "docs/coverage-ledger.json"
REASONS = ("hosted-only", "mainnet-only", "needs-credentials", "needs-proprietary-runtime",
           "spec-only-no-implementation")
KINDS = ("facilitators", "chains", "languages", "schemes", "transports", "extensions")


def task_ids(root: str) -> set[str]:
    try:
        doc = json.load(open(os.path.join(root, "proofline.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(t["id"]) for t in doc.get("tasks", []) if isinstance(t, dict) and t.get("id")}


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
    tasks = task_ids(root)
    bad: list[str] = []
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
            if not (has_ev or has_task or has_reason):
                bad.append(f"{label}: neither evidence nor task nor out-of-reach reason")
            if "result" in row or "status" in row and row.get("status") == "gap" and not has_task:
                bad.append(f"{label}: carries a result or an untasked gap")
            if has_ev:
                ev = row.get("evidence")
                if isinstance(ev, dict):
                    ev = ev.get("path")
                bad += [f"{label}: {p}" for p in verify_evidence(ev, root)]
            if has_task and str(row.get("task")) not in tasks:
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
    counts = {k: len(doc.get(k, [])) for k in KINDS}
    if bad:
        return False, "\n".join(f"coverage-ledger: {b}" for b in bad)
    return True, f"coverage ledger: {counts['facilitators']} facilitators, {counts['chains']} chains, " \
                 f"{counts['languages']} languages, {counts['schemes']} schemes, {counts['transports']} transports, " \
                 f"{counts['extensions']} extensions; 0 problem(s)"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    ok, msg = check(a.root)
    print(msg)
    if a.check:
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
