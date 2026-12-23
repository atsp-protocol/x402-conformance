#!/usr/bin/env python3
"""XC-306: the privacy, terms and support pages of the project site, built only from text the owner approved.

The texts are docs/legal/privacy.md, terms.md and support.md. docs/legal/approval.json records the owner's approval of
each file's exact bytes; a changed file is unapproved again. docs/legal/legal.json holds the retention period.

    SUPPORT_CONTACT=<address> python3 tools/legal_pages.py [--out docs/site/legal]    build the pages
    python3 tools/legal_pages.py --check                                              approvals and retention only

The support address is never committed. The Pages workflow passes it from a repository secret, and the build stops
when it is unset. The built pages hold it, so they are never committed either.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEGAL = Path("docs/legal")
PAGES = {"privacy": "Privacy", "terms": "Terms", "support": "Support"}
TOKEN = "{{SUPPORT_CONTACT}}"
MONITOR = "**The payment monitor.**"
MONITOR_DAYS = 35   # KEEP_DAYS of the receiver (deploy/cloudflare/mcp-container/src/monitor.mjs)
CONTACT = re.compile(r"[^\s@<>\"'&]+@[^\s@<>\"'&]+\.[A-Za-z]{2,}")


class Refused(Exception):
    pass


def approved_texts(root: Path) -> dict[str, str]:
    """Each text, when approval.json names its exact bytes and says who approved it, and when."""
    try:
        approval = json.loads((root / LEGAL / "approval.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused("docs/legal/approval.json is missing or unreadable") from None
    out = {}
    for page in PAGES:
        name = f"{page}.md"
        data = (root / LEGAL / name).read_bytes()
        a = approval.get(name) if isinstance(approval, dict) else None
        if not (isinstance(a, dict) and a.get("approved_by") and a.get("approved_at")):
            raise Refused(f"{name} has no recorded approval")
        digest = hashlib.sha256(data).hexdigest()
        if a.get("sha256") != digest:
            raise Refused(f"{name} is not the approved text: its sha256 is {digest}")
        out[page] = data.decode("utf-8")
    return out


def stated_days(parts: list[str]) -> set[int]:
    return {int(n) for part in parts for n in re.findall(r"(\d+)\s+days", part)}


def retention_days(root: Path, privacy: str) -> int:
    """legal.json's retention period, which the privacy text must state. The paragraph on the payment monitor states the
    period of its counts and no other (XC-401); a number of days anywhere else is held against legal.json."""
    try:
        days = json.loads((root / LEGAL / "legal.json").read_text(encoding="utf-8")).get("retention_days")
    except (OSError, ValueError, AttributeError):
        days = None
    if type(days) is not int or days < 1:
        raise Refused("docs/legal/legal.json has no retention_days")
    parts = re.split(r"\n\s*\n", privacy)
    counts = [p for p in parts if p.startswith(MONITOR)]
    if counts and stated_days(counts) != {MONITOR_DAYS}:
        raise Refused(f"the privacy text states {sorted(stated_days(counts))} days for the monitor, not {MONITOR_DAYS}")
    stated = stated_days([p for p in parts if p not in counts])
    if stated != {days}:
        raise Refused(f"the privacy text states {sorted(stated)} days and legal.json {days}")
    return days


def inline(text: str, contact: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"https://[^\s<]+", lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', out)
    return out.replace(TOKEN, f'<a href="mailto:{contact}">{contact}</a>')


def page_html(page: str, text: str, contact: str) -> str:
    body: list[str] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        if m := re.fullmatch(r"(#{1,2}) (.+)", block):
            body.append(f"<h{len(m.group(1))}>{inline(m.group(2), contact)}</h{len(m.group(1))}>")
        elif lines[0].startswith("- "):
            items = re.split(r"\n(?=- )", block)
            body.append("<ul>\n" + "\n".join(f"<li>{inline(' '.join(x[2:].split()), contact)}</li>" for x in items) + "\n</ul>")
        else:
            body.append(f"<p>{inline(' '.join(block.split()), contact)}</p>")
    nav = " ".join(f'<a href="../{p}/">{PAGES[p]}</a>' for p in PAGES)
    title = f"{PAGES[page]} - x402 Conformance"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;color:#1f2328;background:#fff;line-height:1.5}}
main{{max-width:44rem;margin:0 auto;padding:1rem}} a{{color:#0969da;overflow-wrap:anywhere}} nav a{{margin-right:1rem}}
</style>
</head>
<body>
<main>
<nav><a href="../../">Home</a> {nav}</nav>
{chr(10).join(body)}
</main>
</body>
</html>
"""


def build(root: Path, out: Path, contact: str) -> list[Path]:
    """Write every page, or none: everything is checked and rendered before the first write."""
    texts = approved_texts(root)
    retention_days(root, texts["privacy"])
    if not CONTACT.fullmatch(contact):
        raise Refused("SUPPORT_CONTACT is unset or is not an e-mail address")
    if TOKEN not in texts["support"]:
        raise Refused("support.md has no place for the support address")
    pages = {out / page / "index.html": page_html(page, text, contact) for page, text in texts.items()}
    for path, text in pages.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return sorted(pages)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="check the approvals and the retention period, build nothing")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--out", help="where the pages go (default docs/site/legal)")
    a = ap.parse_args(argv)
    root = Path(a.root)
    try:
        if a.check:
            print(f"the legal texts are approved; retention {retention_days(root, approved_texts(root)['privacy'])} days")
            return 0
        done = build(root, Path(a.out) if a.out else root / "docs" / "site" / "legal",
                     os.environ.get("SUPPORT_CONTACT", "").strip())
    except Refused as e:
        print(f"no page built: {e}", file=sys.stderr)
        return 1
    print(f"built {len(done)} pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
