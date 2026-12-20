#!/usr/bin/env python3
"""The release gate in docs/ROADMAP.md (XC-285): every ticked item links its evidence, every linked file exists, and
every unticked item says what evidence it still needs. Ticking an item stays the owner's call; this only checks that a
tick is backed and an open item is specific.

    python3 tools/release_gate.py --check      exit 1 on any problem
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def items(root: str = ROOT) -> list[dict]:
    text = open(os.path.join(root, "docs", "ROADMAP.md"), encoding="utf-8").read()
    sec = text.split("## The release gate", 1)[1].split("\n## ", 1)[0]
    out: list[dict] = []
    for line in sec.splitlines():
        m = re.match(r"- \[( |x)\] \*\*(.+?)\*\*", line)
        if m:
            out.append({"ticked": m.group(1) == "x", "name": m.group(2).rstrip("."), "evidence": [], "needed": ""})
        elif out and line.startswith("  "):
            body = line.strip()
            if body.startswith(("Evidence:", "In place:")):
                out[-1]["evidence"] += re.findall(r"`([^`]+)`", body)
            elif body.startswith("Still needed:"):
                out[-1]["needed"] = body[len("Still needed:"):].strip()
            elif out[-1]["needed"]:
                out[-1]["needed"] += " " + body
    return out


def problems(root: str = ROOT) -> list[str]:
    out = []
    its = items(root)
    if len(its) != 6:
        out.append(f"the release gate has {len(its)} items, not 6")
    for it in its:
        for p in it["evidence"]:
            if not os.path.exists(os.path.join(root, p)):
                out.append(f"{it['name']}: links {p}, which does not exist")
        if it["ticked"] and not it["evidence"]:
            out.append(f"{it['name']}: ticked without a linked evidence file")
        if not it["ticked"] and not it["needed"]:
            out.append(f"{it['name']}: unticked without saying what evidence it still needs")
    return out


def main(argv: list[str]) -> int:
    p = problems()
    for x in p:
        print(f"release_gate: {x}")
    print(f"release_gate: {len(p)} problem(s)")
    return 1 if p else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
