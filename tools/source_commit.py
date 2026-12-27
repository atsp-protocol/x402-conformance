#!/usr/bin/env python3
"""The commit a package is built from, written into it before it is built (XC-387).

    python3 tools/source_commit.py                 write the checked-out commit into the Python and the TypeScript package
    python3 tools/source_commit.py --commit SHA    the same, and refuse unless SHA is the checked-out commit
    python3 tools/source_commit.py --pack          the same for npm's prepack step: outside a checkout of this repository
                                                   (a copy in a container) it removes a file left from before and goes on
    python3 tools/source_commit.py --catalogue [--check]
                                                   write, or check, the sha256 of agent/catalog.json in both sources

A commit cannot stand in a file of its own tree, so the two files are ignored by git and never committed. A tree whose
tracked files have changes is refused: what would be built is not what the commit holds. In a checkout a run asks git and
does not read them (src/x402conf/source_commit.py, ts/src/source-commit.ts); they are for the package and the image."""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from x402conf import source_commit as S  # noqa: E402
from x402conf.fix_page import tree_is_released  # noqa: E402

FILES = ("src/x402conf/source_commit.txt", "ts/src/source-commit.txt")
CATALOGUE = "agent/catalog.json"
HASHES = {
    "src/x402conf/catalogue_hash.py": '"""Written by tools/source_commit.py --catalogue: the sha256 of agent/catalog.json."""\n'
                                      'CATALOGUE_SHA256 = "{}"\n',
    "ts/src/catalogue-hash.ts": "// Written by tools/source_commit.py --catalogue: the sha256 of agent/catalog.json.\n"
                                'export const CATALOGUE_SHA256 = "{}";\n'}


def write(root: Path = ROOT, commit: str | None = None, pack: bool = False) -> int:
    head = S.checkout_head(root)
    if head is None:
        if pack:
            for rel in FILES:
                (root / rel).unlink(missing_ok=True)
            print("source_commit: no checkout of this repository: the package will not name its commit", file=sys.stderr)
            return 0
        print("source_commit: this is no checkout of x402-conformance; nothing written", file=sys.stderr)
        return 1
    if commit is not None and commit != head:
        print(f"source_commit: {commit} is not the checked-out commit {head}; nothing written", file=sys.stderr)
        return 1
    changed = S.changes(root)
    if changed:
        print("source_commit: tracked files have changes that are not committed; nothing written:\n  "
              + "\n  ".join(changed[:10]), file=sys.stderr)
        return 1
    for rel in FILES:
        if (root / rel).parent.is_dir():
            (root / rel).write_text(f"{head}{' released' if tree_is_released(root) else ''}\n", encoding="utf-8")
    print(f"source_commit: {head}", file=sys.stderr)
    return 0


def catalogue(root: Path = ROOT, check: bool = False) -> int:
    digest, stale = hashlib.sha256((root / CATALOGUE).read_bytes()).hexdigest(), []
    for rel, form in HASHES.items():
        p, want = root / rel, form.format(digest)
        if not p.is_file() or p.read_text(encoding="utf-8") != want:
            stale.append(rel)
            if not check:
                p.write_text(want, encoding="utf-8")
    if check and stale:
        print(f"{', '.join(stale)}: not the hash of {CATALOGUE}; run python3 tools/source_commit.py --catalogue",
              file=sys.stderr)
        return 1
    print(f"source_commit: {CATALOGUE} is {digest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="the commit a package is built from", allow_abbrev=False)
    ap.add_argument("--commit")
    ap.add_argument("--pack", action="store_true")
    ap.add_argument("--catalogue", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.check and not a.catalogue:
        ap.error("--check goes with --catalogue")
    return catalogue(check=a.check) if a.catalogue else write(commit=a.commit, pack=a.pack)


if __name__ == "__main__":
    sys.exit(main())
