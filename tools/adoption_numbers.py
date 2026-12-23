#!/usr/bin/env python3
"""XC-376: the numbers of the adoption page, one line a week, and the check that no past line is rewritten.

    python3 tools/adoption_numbers.py --add      read the sources and add today's line to docs/site/adoption/history.jsonl
    python3 tools/adoption_numbers.py --check    exit 1 when the history is not well formed, when a line that an earlier commit
                                                 held is gone or changed, or when the page reads anything but the history

Four different things are called adoption. Two are counted from docs/ADOPTION.md: runs by arrangement, and projects that run
the suite in their own CI. The second counts only a row whose linked workflow has run in the last 30 days, as the forge's
public API says; how many rows have not is a number beside it, and no project is named or marked. The third is the hosted
server's counter of MCP sessions, which is no count of clients. The fourth, repeat use, can't be counted, because the service
stores neither the caller nor the URL; the page says so. The npm registry's weekly downloads are given as its own number.

A source that cannot be read stops --add: there is no line with a hole in it, and none is guessed. The page reads the newest
line and those before it when somebody opens it, so a new row of docs/ADOPTION.md makes nothing here stale.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HISTORY = "docs/site/adoption/history.jsonl"
PAGE = "docs/site/adoption/index.html"
SOURCE = "docs/ADOPTION.md"
ARRANGED, IN_CI = "Runs by arrangement", "Repositories running the suite in CI"
PACKAGES = ("x402-conformance-mcp", "x402-conformance-svm")
RUNNING_DAYS = 30
LARGEST = 1024 * 1024
WORKFLOW = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/actions/workflows/([\w.-]+\.ya?ml)")
Json = dict[str, Any]
# A read returns (status, document); the document is None when the answer is no JSON.
Read = Callable[[str], "tuple[int, Any]"]
MEMBERS = {"date": str, "runs_by_arrangement": int, "in_own_ci": int, "in_own_ci_not_running": int, "mcp_sessions_7d": int,
           "counted_since": str, "npm_weekly": dict}


class NoLine(Exception):
    """A source could not be read, so there is no line today."""


class Shallow(Exception):
    """The commits that held the earlier lines are not in this checkout."""


def read_public(url: str) -> tuple[int, Any]:
    """One GET, no credential but the workflow's own token for the forge's API, which only raises its rate limit."""
    headers = {"accept": "application/json", "user-agent": "x402-conformance-adoption-numbers"}
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return r.status, json.loads(r.read(LARGEST))
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, OSError, ValueError):
        return 0, None


def rows(text: str, heading: str) -> list[str]:
    """The rows of the first table under a heading, without its head."""
    part = re.split(rf"^## {re.escape(heading)}\n", text, maxsplit=1, flags=re.M)
    if len(part) != 2:
        raise NoLine(f"{SOURCE} has no section {heading!r}")
    section = re.split(r"^## ", part[1], maxsplit=1, flags=re.M)[0]
    table = re.search(r"^\|[^\n]*\n\|[-| :]+\|\n((?:\|[^\n]*\n?)*)", section, re.M)
    if table is None:
        raise NoLine(f"{SOURCE} has no table under {heading!r}")
    return [line for line in table.group(1).splitlines() if line.startswith("|")]


def runs(row: str, today: datetime.date, read: Read) -> bool:
    """Whether the workflow a row links has run in the last 30 days."""
    link = WORKFLOW.search(row)
    if link is None:
        return False
    status, doc = read(f"https://api.github.com/repos/{link.group(1)}/actions/workflows/{link.group(2)}/runs?per_page=1")
    if status == 404:   # the workflow or the repository is no longer public
        return False
    if status != 200 or not isinstance(doc, dict) or not isinstance(doc.get("workflow_runs"), list):
        raise NoLine(f"the forge answered {status} for a linked workflow")   # which one stays unsaid
    newest = [datetime.date.fromisoformat(r["created_at"][:10]) for r in doc["workflow_runs"][:1]]
    return bool(newest) and (today - newest[0]).days <= RUNNING_DAYS


def line(root: Path, today: datetime.date, read: Read) -> Json:
    """Today's numbers, each from its own source."""
    text = (root / SOURCE).read_text(encoding="utf-8")
    in_ci = [runs(row, today, read) for row in rows(text, IN_CI)]
    base = json.loads((root / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))["mcp_base"]
    status, stats = read(f"{base}/stats")
    try:
        sessions, since = stats["windows"]["7d"]["mcp_sessions"], stats["since"]
    except (KeyError, TypeError):
        raise NoLine(f"the hosted counters answered {status}") from None
    npm: dict[str, Any] = {}
    for package in PACKAGES:
        status, doc = read(f"https://api.npmjs.org/downloads/point/last-week/{package}")
        if (status != 200 or not isinstance(doc, dict) or doc.get("package") != package
                or not isinstance(doc.get("downloads"), int)):
            raise NoLine(f"the npm registry answered {status} for {package}")
        npm[package] = {"downloads": doc["downloads"], "from": doc["start"], "to": doc["end"]}
    return {"date": today.isoformat(), "runs_by_arrangement": len(rows(text, ARRANGED)), "in_own_ci": sum(in_ci),
            "in_own_ci_not_running": len(in_ci) - sum(in_ci), "mcp_sessions_7d": sessions, "counted_since": since,
            "npm_weekly": npm}


def shape_problems(text: str) -> list[str]:
    """What is wrong with a history: every line is one object with the known members, and the days only go up."""
    problems, last = [], ""
    if text and not text.endswith("\n"):
        problems.append("the last line has no end")
    for n, raw in enumerate(text.splitlines(), 1):
        try:
            doc = json.loads(raw)
        except ValueError:
            doc = None
        if not isinstance(doc, dict) or {k: type(v) for k, v in doc.items()} != MEMBERS:
            problems.append(f"line {n} does not hold the members of a line and nothing else")
            continue
        numbers = [v for v in doc.values() if isinstance(v, int)] + [p.get("downloads") for p in doc["npm_weekly"].values()
                                                                    if isinstance(p, dict)]
        if sorted(doc["npm_weekly"]) != sorted(PACKAGES) or any(not isinstance(v, int) or v < 0 for v in numbers):
            problems.append(f"line {n} holds something that is no count")
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", doc["date"]) or doc["date"] <= last:
            problems.append(f"line {n} is not of a later day than the line before it")
        last = doc["date"]
    return problems


def earlier(root: Path) -> list[tuple[str, str]]:
    """The history as every commit this checkout knows has held it, oldest first."""
    def git(*argv: str) -> str:
        return subprocess.run(["git", "-C", str(root), *argv], capture_output=True, text=True, check=True).stdout

    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise Shallow("this checkout has not the whole history, so nobody can say whether a past line was changed: "
                      "git fetch --unshallow")
    commits = git("log", "--reverse", "--format=%H", "--diff-filter=AM", "--", HISTORY).split()
    return [(c, git("show", f"{c}:{HISTORY}")) for c in commits]


def grown_problems(versions: list[tuple[str, str]], now: str) -> list[str]:
    """A history only grows: what a commit held is the beginning of what every later one holds."""
    steps = [*versions, ("this tree", now)]
    return [f"a line that commit {a[0][:12]} held is gone or changed in {b[0][:12]}"
            for a, b in zip(steps, steps[1:], strict=False) if not b[1].startswith(a[1])]


def page_problems(html: str) -> list[str]:
    """The page reads the history and nothing else: no other request, no script or picture of another file."""
    problems = []
    if re.findall(r"\bfetch\(([^)]*)\)", html) != ['"history.jsonl"']:
        problems.append("the page does not read history.jsonl and nothing else")
    if re.search(r"<(?:script|img|iframe|link|object|embed)\b[^>]*\b(?:src|href)=|XMLHttpRequest|import\s*\(|sendBeacon"
                 r"|WebSocket", html):
        problems.append("the page loads something else")
    return problems


def check(root: Path = ROOT) -> list[str]:
    now = (root / HISTORY).read_text(encoding="utf-8")
    try:
        grown = grown_problems(earlier(root), now)
    except Shallow as e:
        grown = [str(e)]
    return shape_problems(now) + grown + page_problems((root / PAGE).read_text(encoding="utf-8"))


def add(root: Path = ROOT, today: datetime.date | None = None, read: Read = read_public) -> str:
    """Adds one line and returns it. Refused when the history is broken or already has a line of today."""
    path = root / HISTORY
    text = path.read_text(encoding="utf-8")
    if shape_problems(text):
        raise NoLine(f"the history is not well formed: {shape_problems(text)[0]}")
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    if text and json.loads(text.splitlines()[-1])["date"] >= today.isoformat():
        raise NoLine(f"there is a line of {json.loads(text.splitlines()[-1])['date']} already")
    new = json.dumps(line(root, today, read), separators=(", ", ": "))
    with open(path, "a", encoding="utf-8") as f:
        f.write(new + "\n")
    return new


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--add", action="store_true")
    which.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.add:
        try:
            print(add())
        except NoLine as e:
            print(f"adoption_numbers: no line added: {e}", file=sys.stderr)
            return 1
        return 0
    problems = check()
    lines = len((ROOT / HISTORY).read_text(encoding="utf-8").splitlines())
    print("\n".join(problems) or f"adoption_numbers: {lines} lines, and the history only grew")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
