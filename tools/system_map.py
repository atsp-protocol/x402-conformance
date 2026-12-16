#!/usr/bin/env python3
"""Check docs/SYSTEM-MAP.md: every stage has existing code, unit tests and an e2e test that names its tool."""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = "docs/SYSTEM-MAP.md"

def _paths(cell: str) -> list[str]:
    return [p for p in re.findall(r"`([^`]+)`", cell) if "/" in p or "." in p]

def rows(text: str) -> list[list[str]]:
    out = []
    for line in text.splitlines():
        if re.match(r"^\|\s*[0-9]+\s*\|", line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 6:
                out.append(cells)
    return out

def check(root: str) -> list[str]:
    p = os.path.join(root, MAP)
    if not os.path.isfile(p):
        return [f"{MAP} is missing"]
    rs = rows(open(p, encoding="utf-8").read())
    bad = []
    if len(rs) != 12:
        bad.append(f"{MAP}: {len(rs)} stage rows, need 12")
    for cells in rs:
        num, stage, code, unit, e2e, tool = cells[:6]
        for label, cell in (("code", code), ("unit test", unit)):
            ps = _paths(cell)
            if not ps:
                bad.append(f"stage {num} ({stage}): no {label} path named")
            for rel in ps:
                if not os.path.exists(os.path.join(root, rel)):
                    bad.append(f"stage {num} ({stage}): missing {label} path {rel}")
        eps = _paths(e2e)
        if not eps:
            bad.append(f"stage {num} ({stage}): names no end-to-end test")
        token = tool.strip("` ")
        if not token:
            bad.append(f"stage {num} ({stage}): names no main tool or workflow")
        for rel in eps:
            fp = os.path.join(root, rel)
            if not os.path.exists(fp):
                bad.append(f"stage {num} ({stage}): missing end-to-end test {rel}")
            elif token and token not in open(fp, encoding="utf-8").read():
                bad.append(f"stage {num} ({stage}): end-to-end test {rel} does not mention {token}")
    return bad

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    bad = check(a.root)
    for b in bad:
        print("system-map:", b)
    if a.check:
        path = os.path.join(a.root, MAP)
        n = len(rows(open(path, encoding="utf-8").read())) if os.path.isfile(path) else 0
        print(f"system-map: {n} stages, {len(bad)} problem(s)")
        return 1 if bad else 0
    print(__doc__)
    return 0

if __name__ == "__main__":
    sys.exit(main())
