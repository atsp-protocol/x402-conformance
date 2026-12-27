#!/usr/bin/env python3
"""XC-473: the fix texts of one release as a page of the project site, /fixes/X.Y.Z/, where every link of a released build
leads (src/x402conf/fix_page.py). It is that release's own docs/FIXES.md, with its known faults on top (XC-479) and each
correction made since in its place, marked with its day (docs/corrections.json, laid in by tools/pages_match_release.py).

    python3 tools/fix_pages.py TREE X.Y.Z OUT      TREE is the release's tree; writes OUT/fixes/X.Y.Z/index.html

A page is kept for every release from 2.1.0 on: a result that somebody keeps must not lead nowhere."""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MAIN = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/"
FIRST = (2, 1, 0)
NEWEST = re.compile(r"^This page is the newest text, .*?\n\n", re.M | re.S)   # true of main's page alone
SPAN = re.compile(r"(`[^`]+`)|\[([^\]]+)\]\(([^)\s]+)\)|\*\*(.+?)\*\*|(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", re.S)


class CantShow(ValueError):
    """A text in a form that isn't a paragraph or a flat list."""


def inline(text: str) -> str:
    out, at = [], 0
    for m in SPAN.finditer(text):
        out.append(html.escape(text[at:m.start()], quote=False))
        at = m.end()
        code, words, to, strong, slanted = m.groups()
        if code:
            out.append(f"<code>{html.escape(code[1:-1], quote=False)}</code>")
        elif to:
            there = to if to.startswith(("https://", "#")) else MAIN + to
            out.append(f'<a href="{html.escape(there)}">{inline(words)}</a>')
        else:
            tag = "strong" if strong else "em"
            out.append(f"<{tag}>{inline(strong or slanted)}</{tag}>")
    return "".join(out) + html.escape(text[at:], quote=False)


def blocks(text: str) -> str:
    """Paragraphs and flat lists: all that docs/FIXES.md is written in. Anything else stops the build."""
    out = []
    for part in re.split(r"\n\s*\n", text.strip("\n")):
        if re.search(r"^\s*(```|\||>|#|\d+\. |<)", part, re.M):
            raise CantShow(f"docs/FIXES.md: a form that this page can't show: {part.strip()[:80]!r}")
        said, *items = re.split(r"^\s*- ", part, flags=re.M)
        if said.strip():
            out.append(f"<p>{inline(said.strip())}</p>")
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(x.strip())}</li>" for x in items) + "</ul>")
    return "\n".join(out)


def faults_of(doc: dict[str, Any], version: str) -> list[dict[str, Any]]:
    return [e for e in doc["entries"] if version in e["releases"]]


def _fault(e: dict[str, Any], ids: set[str]) -> str:
    where = ", ".join(f'<a href="#{w.lower()}">{w}</a>' if w in ids else inline(w) for w in e["where"])
    line = " or ".join({"pass": "passed", "fail": "failed"}.get(b, b) for b in e.get("beside", ()))
    mended = f" Mended in {e['mended_in']}." if e.get("mended_in") else ""
    return f"<li>{where}{f' ({line})' if line else ''}: {inline(e.get('sentence') or e['wrong'])}{mended}</li>"


def page(text: str, version: str, faults: list[dict[str, Any]]) -> str:
    head, *rest = re.split(r"^## +", NEWEST.sub("", text), flags=re.M)
    title, _, intro = head.partition("\n")
    sections = [(name.strip(), body) for name, _, body in (r.partition("\n") for r in rest)]
    ids = {name for name, _ in sections}
    top = (f"<h2>Known faults of {version}: {len(faults)}</h2>\n<ul>\n" + "\n".join(_fault(e, ids) for e in faults) + "\n</ul>"
           if faults else f"<p>No fault of {version} is known.</p>")
    body = "\n".join(f'<h2 id="{html.escape(name.lower())}">{inline(name)}</h2>\n{blocks(said)}' for name, said in sections)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title.lstrip('# '))}: x402-conformance {version}</title>
<style>
body {{ font: 16px/1.55 system-ui, sans-serif; max-width: 46rem; margin: 0 auto; padding: 1rem }}
body {{ color: #1b1f24; background: #fff }}
code {{ font-size: .92em; background: #f1f3f5; padding: .1em .3em; overflow-wrap: anywhere }}
a {{ color: #0757b5 }}
h2:target {{ background: #fff3c4 }}
.faults {{ border-left: 4px solid #9a6700; padding: .2rem 1rem }}
@media (prefers-color-scheme: dark) {{
  body {{ color: #e6e8eb; background: #14171a }} code {{ background: #262b30 }} a {{ color: #7ab7ff }}
  h2:target {{ background: #4a3b00 }}
}}
</style>
</head>
<body>
<h1>{inline(title.lstrip('# '))}</h1>
<p>This is the text of <strong>release {version}</strong>: its results link here.
A text that was corrected since says so, with the day. The newest text, for the checks of
today, is <a href="{MAIN}FIXES.md">docs/FIXES.md</a>.</p>
<div class="faults">
{top}
</div>
{blocks(intro)}
{body}
</body>
</html>
"""


def write(tree: Path, version: str, out: Path, faults: list[dict[str, Any]]) -> Path:
    """The page of one release, from its tree (with the corrections laid in) and the known faults that are read from main."""
    at = out / "fixes" / version / "index.html"
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(page((tree / "docs/FIXES.md").read_text(encoding="utf-8"), version, faults), encoding="utf-8")
    return at


if __name__ == "__main__":
    known = json.loads((ROOT / "docs/known-faults.json").read_text(encoding="utf-8"))
    print(write(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), faults_of(known, sys.argv[2])))
