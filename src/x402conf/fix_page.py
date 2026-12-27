"""XC-473: where the fix texts of THIS release stand. ts/src/fix-page.ts is its twin.

A released build leads to the project site's page of its own release: that release's text, with its known faults on top and each
later correction marked with its day. main's text would speak of checks the reader's release doesn't have, and a page at a tag
could never be corrected. A build between two releases leads to main.

A tree says by itself which of the two it is: changes wait in changes/*.md, or under 'Unreleased' in CHANGELOG.md, until a
release takes them in. A package has no change log: tools/source_commit.py writes the answer beside the commit. Where neither
stands, as after an installation straight from a branch, it is main."""
from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Final

from . import __version__
from . import source_commit as SC

MAIN: Final = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/FIXES.md"
SITE: Final = "https://atsp-protocol.github.io/x402-conformance/fixes/"


def tree_is_released(root: Path) -> bool | None:
    """Whether a tree of this repository holds nothing that waits for a release; None when it is no such tree."""
    if not all((root / f).is_file() for f in (*SC.OURS, "CHANGELOG.md")):
        return None
    if any((root / "changes").glob("*.md")):
        return False
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    waits = re.search(r"^## Unreleased[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return not (waits and waits[1].strip()) and re.search(rf"^## {re.escape(__version__)}\b", text, re.M) is not None


def released(here: Path = SC.HERE) -> bool:
    try:
        tree = tree_is_released(here.parent.parent)
        return tree if tree is not None else "released" in (here / "source_commit.txt").read_text(encoding="utf-8").split()
    except (OSError, UnicodeDecodeError):
        return False


@cache
def fixes() -> str:
    """The page of the fix texts, without an anchor."""
    return f"{SITE}{__version__}/" if released() else MAIN


def fix_url(check_id: str) -> str:
    return f"{fixes()}#{check_id.lower()}"
