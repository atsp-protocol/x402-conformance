#!/usr/bin/env python3
"""Withdraw a matrix row whose latest run did not pass every check it ran (XC-165).

    python3 tools/matrix_withdraw.py --slug SLUG --report REF [--root DIR] [--no-pr]
    python3 tools/matrix_withdraw.py --due --results DIR [--today YYYY-MM-DD] [--root DIR]

A row shows the latest version whose run passed every check it ran. When a later run does not pass, the run queue and
the weekly check leave the row as it is; the full results go to the project privately. Once the project has them, the
maintainer withdraws the row:

  --slug SLUG --report REF   REF is the maintainer's private reference to the report the project received; without it
                             the tool refuses and writes nothing. REF is never written, printed or passed on. The tool
                             deletes matrix/rows/SLUG.json, its evidence (evidence/impl-matrix/<its run>) and its
                             verified attestation (matrix/attestations/SLUG.json), records SLUG in
                             matrix/withdrawn.json (slugs only), regenerates the matrix (tools/compat_matrix.py and
                             tools/matrix_rows.py --write; the badge becomes a grey 'not listed' SVG at the same URL),
                             and opens the pull request on a new branch: the commit message, the title and the body are
                             exactly MESSAGE and nothing more. --no-pr stops after the files.
  --due --results DIR        DIR is a private results folder outside the repository: DIR/SLUG/*.json (or DIR/SLUG.json),
                             each a run.json or an attestation. For each listed row whose latest run there did not pass,
                             print "SLUG: latest run did not pass, N days ago"; exit 1 when any is 14 days or more. It
                             prints no check id or count and writes nothing.

A project is listed again by a later passing run: tools/row_from_evidence.py, tools/attestation.py and the form write
the row back, and its badge returns.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import attestation as A  # noqa: E402
import row_from_evidence as E  # noqa: E402

ROWS = "matrix/rows"
ATT = "matrix/attestations"
WITHDRAWN = "matrix/withdrawn.json"
MESSAGE = "withdrawn: latest run did not pass every check"
DUE_DAYS = 14
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
EVIDENCE = re.compile(r"^evidence/impl-matrix/([a-z0-9][a-z0-9._-]{0,79})$")
PATHS = ["matrix/rows", "matrix/attestations", WITHDRAWN, "evidence/impl-matrix", "docs/MATRIX.md",
         "docs/compat-matrix.json", "docs/site/badge", "docs/site/matrix", "README.md"]


def run(cmd: list[str], root: str) -> int:
    return subprocess.run(cmd, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode


def withdraw(slug: str, root: str, pr: bool) -> int:
    rp = os.path.join(root, ROWS, f"{slug}.json")
    if not SLUG.match(slug) or not os.path.isfile(rp):
        print(f"matrix_withdraw: no listed row {slug!r}; nothing written")
        return 1
    row = json.load(open(rp, encoding="utf-8"))
    m = EVIDENCE.match(str(row.get("evidence") or ""))
    os.remove(rp)
    if m:
        shutil.rmtree(os.path.join(root, "evidence", "impl-matrix", m.group(1)), ignore_errors=True)
    att = os.path.join(root, ATT, f"{slug}.json")
    if os.path.isfile(att):
        os.remove(att)
    wp = os.path.join(root, WITHDRAWN)
    have = json.load(open(wp, encoding="utf-8")) if os.path.isfile(wp) else []
    with open(wp, "w", encoding="utf-8") as f:
        json.dump(sorted({*[str(x) for x in have if isinstance(x, str)], slug}), f, indent=1)
        f.write("\n")
    for tool in ("compat_matrix.py", "matrix_rows.py"):
        if run([sys.executable, os.path.join(ROOT, "tools", tool), "--write", "--root", root], root):
            print(f"matrix_withdraw: tools/{tool} --write failed; the files are left for review")
            return 1
    print(f"matrix_withdraw: {slug} withdrawn")
    if not pr:
        return 0
    branch = f"matrix-withdraw/{slug}"
    steps = [["git", "checkout", "-q", "-b", branch], ["git", "add", "-A", "--", *PATHS],
             ["git", "commit", "-q", "-m", MESSAGE], ["git", "push", "-q", "origin", branch],
             ["gh", "pr", "create", "--base", "main", "--head", branch, "--title", MESSAGE, "--body", MESSAGE]]
    for s in steps:
        if run(s, root):
            print(f"matrix_withdraw: {s[0]} {s[1]} failed; the files are written, open the pull request by hand")
            return 1
    print(f"matrix_withdraw: pull request opened from {branch}")
    return 0


def latest(paths: list[str]) -> tuple[str, bool] | None:
    """The newest run among paths (by its run date) and whether it passed every check it ran."""
    best: tuple[str, bool] | None = None
    for p in paths:
        try:
            doc = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        day = str(doc.get("run_at") or doc.get("generated_at") or "")[:10]
        try:
            datetime.date.fromisoformat(day)
        except ValueError:
            continue
        if isinstance(doc.get("results"), dict):
            ok = A.passing(doc) == ""
        elif isinstance(doc.get("results"), list):
            got = E.outcomes(doc)
            ok = "other" not in got and "pass" in got
        else:
            ok = False
        if best is None or day >= best[0]:
            best = (day, ok)
    return best


def due(results: str, root: str, today: str) -> int:
    if not os.path.isdir(results):
        print("matrix_withdraw: --results must be a private results folder")
        return 2
    if os.path.commonpath([os.path.realpath(results), os.path.realpath(root)]) == os.path.realpath(root):
        print("matrix_withdraw: --results must be outside the repository")
        return 2
    t = datetime.date.fromisoformat(today)
    late = 0
    d = os.path.join(root, ROWS)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not name.endswith(".json"):
            continue
        slug = name[:-5]
        sd, sf = os.path.join(results, slug), os.path.join(results, f"{slug}.json")
        paths = ([os.path.join(sd, n) for n in sorted(os.listdir(sd)) if n.endswith(".json")] if os.path.isdir(sd)
                 else []) + ([sf] if os.path.isfile(sf) else [])
        got = latest(paths)
        if got is None or got[1]:
            continue
        n = (t - datetime.date.fromisoformat(got[0])).days
        late += n >= DUE_DAYS
        print(f"{slug}: latest run did not pass, {n} days ago" + (" (withdraw now)" if n >= DUE_DAYS else ""))
    return 1 if late else 0


def main(argv: list[str]) -> int:
    keys = ("--slug", "--report", "--root", "--results", "--today")
    opt = {k: argv[argv.index(k) + 1] for k in keys if k in argv and argv.index(k) + 1 < len(argv)}
    root = os.path.abspath(opt.get("--root", ROOT))
    if "--due" in argv:
        return due(opt.get("--results", ""), root, opt.get("--today") or datetime.date.today().isoformat())
    if "--slug" in opt:
        if not opt.get("--report", "").strip() or opt["--report"].startswith("--"):
            print("matrix_withdraw: refused, nothing written: --report must name the private report the project "
                  "received before its row is withdrawn")
            return 1
        return withdraw(opt["--slug"], root, "--no-pr" not in argv)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
