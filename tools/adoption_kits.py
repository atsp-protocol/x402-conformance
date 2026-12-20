"""Generate one adoption kit per x402 SDK under kits/.

A kit is what a project needs to put x402-conformance in its own CI: the workflow file for that repository,
the README badge line, and the pull request text. It is generated from agent/templates, so the wording stays
the same everywhere, and it is outward text: it goes into other people's repositories, so it carries no
internal term and no AI attribution.

Nothing here opens a pull request or an issue anywhere. Each opening is the owner's yes, one by one.

Usage: python3 tools/adoption_kits.py            write kits/
       python3 tools/adoption_kits.py --check    exit 1 when a kit is stale
"""

from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BADGE = ("[![Tested with x402-conformance](https://img.shields.io/badge/tested%20with%20x402--conformance-2ea44f)]"
         "(https://github.com/atsp-protocol/x402-conformance)")

# One entry per SDK. `pending` names the SDKs the signed XC-293 description lists that are not built here yet, so a
# missing one is visible instead of silent. c owns the rest of XC-293; this slice is the Express kit.
KITS: dict[str, dict[str, str]] = {
    "express": {
        "sdk": "@x402/express",
        "project": "x402 Express example",
        "repo": "https://github.com/x402-foundation/x402",
        "commit": "5a7491165101cfeb52125fed3e7dd364978ed236",
        "example": "examples/typescript/servers/express",
        "default_branch": "main",
        "row": "express-example",
        "runtime": "node",
        "start": "npm run dev",
        "port": "4021",
        "route": "/weather",
    },
}
PENDING: tuple[str, ...] = ("@x402/hono", "@x402/core", "@x402/fetch", "x402 (Python SDK)", "x402 FastAPI example")
NAMED_SDKS: tuple[str, ...] = ("@x402/express",) + PENDING

# The gates for text that leaves this repository. Internal terms would leak the machinery; an AI attribution would
# follow the kit into someone else's commits, which the owner forbids.
OUTWARD = ("proofline", "xc-", "oc-7", "seat", "hivevault", "owner key", "internal", "todo", "placeholder",
           "example.com", "lorem ipsum")
# The repository's own attribution pattern, imported from tools/vv.py (its HYGIENE rule "attribution"), not copied: one
# definition, and no product names in this file.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vv as _vv  # noqa: E402

ATTRIBUTION = tuple(p for p, what in _vv.HYGIENE if what == "attribution")


def gate(text: str) -> list[str]:
    """Every forbidden term in text, lowercased and sorted. Empty means it may go outward."""
    low = text.lower()
    return sorted({t for t in OUTWARD if t in low} | {p for p in ATTRIBUTION if re.search(p, low)})


def _read(rel: str, root: str = ROOT) -> str:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def _fill(text: str, values: dict[str, str]) -> str:
    for k, v in values.items():
        text = text.replace(f"<{k}>", v)
    return text


def kit_files(slug: str, root: str = ROOT) -> dict[str, str]:
    k = KITS[slug]
    ci = _fill(_read("agent/templates/github-actions.yml", root), {
        "DEFAULT_BRANCH": k["default_branch"], "ROW_SLUG": k["row"], "SERVER_PATH": k["example"],
        "RUNTIME": k["runtime"], "START_COMMAND": k["start"], "PORT": k["port"], "ROUTE": k["route"]})
    pr = _fill(_read("agent/templates/pull-request.md", root),
               {"PROJECT_NAME": k["project"], "DEFAULT_BRANCH": k["default_branch"]})
    return {f"kits/{slug}/ci.yml": ci, f"kits/{slug}/README-badge.md": BADGE + "\n", f"kits/{slug}/PULL-REQUEST.md": pr}


def build(root: str = ROOT) -> dict[str, str]:
    out: dict[str, str] = {}
    for slug in KITS:
        out.update(kit_files(slug, root))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if a kit is stale")
    ap.add_argument("--root", default=ROOT, help="another checkout (the tests use a copy)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    files = build(root)
    stale = []
    for rel, text in files.items():
        full = os.path.join(root, rel)
        try:
            with open(full, encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = None
        if current != text:
            stale.append(rel)
            if not a.check:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(text)
    if a.check:
        if stale:
            print("stale kits: " + ", ".join(stale) + " (run python3 tools/adoption_kits.py)", file=sys.stderr)
            return 1
        print(f"kits current: {len(files)} files, {len(KITS)} SDK(s), {len(PENDING)} pending")
        return 0
    print(f"kits written: {len(files)} files" + (f" ({len(stale)} changed)" if stale else " (no change)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
