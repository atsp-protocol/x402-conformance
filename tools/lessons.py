#!/usr/bin/env python3
"""XC-494: what we got wrong, and what holds it now. docs/lessons.json is the file, docs/LESSONS.md is made from it.

    python3 tools/lessons.py           writes the page
    python3 tools/lessons.py --check   ends with 1 when the page is stale or an entry breaks a rule (CI runs it)

An entry is never taken away: one that turns out to be no fault gets a member `withdrawn` with the reason. It says what was
wrong and who could lose by it, never the steps by which somebody brings that loss about. It names no project, person or
host but our own and the standards', no advisory, and no check that the public catalogue doesn't have; an entry about
somebody else's software needs their public yes, as a link in `public_yes`."""
from __future__ import annotations

import datetime
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA, PAGE = "docs/lessons.json", "docs/LESSONS.md"
KINDS = ("a run of our own", "a second reader", "a gate", "a report from outside")
MEMBERS = ("id", "day", "where", "releases", "wrong", "who_could_lose", "found", "mend", "tests", "lesson")
OPTIONAL = ("withdrawn", "public_yes")
OUR_HOSTS = ("github.com/atsp-protocol/x402-conformance", "atsp-protocol.github.io/x402-conformance",
             "x402conformance.dev")
STANDARDS = ("github.com/x402-foundation/x402", "docs.x402.org", "eips.ethereum.org",
             "www.rfc-editor.org", "datatracker.ietf.org")
ADVISORY = re.compile(r"\bGHSA-|\bCVE-\d|security/advisories", re.I)
CHECK = re.compile(r"(?<![\w-])(?:[CDFPRSX]\d{1,2}[a-d]?)(?![\w-])")
FILES = r"(?:py|ts|mjs|js|json|md|txt|yml|html)"
HOST = re.compile(rf"(?<![\w./@-])(?:[a-z0-9-]+\.)+(?!{FILES}\b)[a-z]{{2,}}(?:/[\w./-]*)?", re.I)
OWNER_REPO = re.compile(rf"(?<![\w./@-])[A-Za-z0-9-]+/[A-Za-z0-9_-]+(?![\w/.-]*\.{FILES}\b)(?![\w/])")
PAIRS = ("CI/CD", "and/or", "either/or", "yes/no")   # two words with a stroke between them, and no repository
AT = re.compile(r"(?<![\w.])@[A-Za-z0-9-]+(?!/)")
UNCLAIMED = ", and that task is not claimed"


def catalogue(root: Path) -> set[str]:
    sys.path.insert(0, str(root / "src"))
    return set(importlib.import_module("x402conf.spec").CATALOG)


def _words(entry: dict[str, Any]) -> str:
    found = entry.get("found")
    parts = [entry.get(m) for m in ("wrong", "who_could_lose", "lesson", "withdrawn", "releases")]
    parts.append(found.get("how") if isinstance(found, dict) else None)
    return "\n".join(str(p) for p in parts if p)


def _names(entry: dict[str, Any], ids: set[str]) -> list[str]:
    text = _words(entry) + "\n" + "\n".join(str(w) for w in entry.get("where") or [])
    return names_of_others(text, ids, bool(entry.get("public_yes")))


def names_of_others(text: str, ids: set[str], public_yes: bool = False) -> list[str]:
    """What an entry may not name: a host, a repository or a person that isn't ours, an advisory, an unknown check. The list of
    known faults (tools/known_faults.py) keeps the same rule."""
    said = [f"an advisory: {m.group(0)}" for m in ADVISORY.finditer(text)]
    said += [f"a check the catalogue doesn't have: {c}" for c in sorted(set(CHECK.findall(text)) - ids)]
    if public_yes:
        return said
    plain = re.sub(r"https?://", "", text)
    for ours in (*OUR_HOSTS, *STANDARDS):
        plain = plain.replace(ours, " ")
    said += [f"a host: {m.group(0)}" for m in HOST.finditer(plain)]
    paths = re.sub(r"(?<![\w])/(?:settle|verify|supported)\b", " ", HOST.sub(" ", plain))
    pairs = [m.group(0) for m in OWNER_REPO.finditer(paths)]
    said += [f"a repository: {p}" for p in pairs if p not in PAIRS and not re.fullmatch(r"\d+/\d+", p)]
    said += [f"a person: {m.group(0)}" for m in AT.finditer(plain)]
    return said


def test_is_there(root: Path, file: str, name: str) -> bool:
    path = root / file
    if ".." in Path(file).parts or not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    if file.endswith(".py"):
        return re.search(rf"^\s*def {re.escape(name)}\(", text, re.M) is not None
    return any(name in line for line in text.splitlines() if re.match(r"\s*(?:test|it)\(", line))


def problems(root: Path, data: Any, ids: set[str], claimed: set[str]) -> list[str]:
    if (not isinstance(data, dict) or data.get("schema") != "x402-conformance.lessons/1"
            or not isinstance(data.get("entries"), list)):
        return [f"{DATA} is no x402-conformance.lessons/1 file"]
    out: list[str] = []
    for n, entry in enumerate(data["entries"], 1):
        if not isinstance(entry, dict):
            out.append(f"entry {n} is no object")
            continue
        at = str(entry.get("id"))
        if at != f"L{n}":
            out.append(f"entry {n} has the id {at}: the ids go L1, L2 and on without a gap: none is taken away")
        out += [f"{at}: no words in {m}" for m in MEMBERS if not entry.get(m)]
        out += [f"{at}: an unknown member {m}" for m in entry if m not in (*MEMBERS, *OPTIONAL)]
        try:
            datetime.date.fromisoformat(str(entry.get("day")))
        except ValueError:
            out.append(f"{at}: {entry.get('day')} is no date")
        found = entry.get("found")
        if not isinstance(found, dict) or not found.get("how") or found.get("kind") not in KINDS:
            out.append(f"{at}: found needs how, and a kind out of: {', '.join(KINDS)}")
        mend = entry.get("mend")
        if (not isinstance(mend, dict) or mend.get("state") not in ("mended", "open")
                or not re.fullmatch(r"XC-\d+", str(mend.get("task")))):
            out.append(f"{at}: mend needs a state, mended or open, and a task")
        elif mend["state"] == "mended" and mend["task"] not in claimed:
            out.append(f"{at}: says that {mend['task']} mended it{UNCLAIMED}")
        for t in entry.get("tests") or []:
            if not isinstance(t, dict) or not test_is_there(root, str(t.get("file")), str(t.get("name"))):
                out.append(f"{at}: the test is not there: {t}")
        out += [f"{at} names {what}" for what in _names(entry, ids)]
    return out


def page(data: dict[str, Any]) -> str:
    lines = ["# What we got wrong, and what holds it now", "",
             "Generated from [lessons.json](lessons.json) by `python3 tools/lessons.py`; do not edit.", "",
             "Every fault of ours in a released check, example or text, and faults that were caught before a release where",
             "the catch teaches something. An entry is never taken away. False alarms that others report have a register of",
             "their own: [FALSE-POSITIVES.md](FALSE-POSITIVES.md). If you copied an example or followed a text that is named",
             "here, look at its entry."]
    for e in reversed(data["entries"]):
        lines += ["", f"## {e['id']}: {', '.join(f'`{w}`' for w in e['where'])}", ""]
        if e.get("withdrawn"):
            lines += [f"**Withdrawn.** {e['withdrawn']}", ""]
        mend = e["mend"]
        tests = "; ".join(f"`{t['file']}`: {t['name']}" for t in e["tests"])
        lines += [f"**What was wrong.** {e['wrong']}", "", f"- Who could lose: {e['who_could_lose']}", f"- In: {e['releases']}",
                  f"- Found on {e['day']} by {e['found']['kind']}. {e['found']['how']}",
                  f"- Mend: {mend['task']}{'' if mend['state'] == 'mended' else ', open'}. Held by {tests}",
                  "", f"**The lesson.** {e['lesson']}"]
        if e.get("public_yes"):
            lines += ["", f"Named with their yes: {e['public_yes']}"]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    data = json.loads((ROOT / DATA).read_text(encoding="utf-8"))
    claimed = set(json.loads((ROOT / "vv" / "claims.json").read_text(encoding="utf-8"))["done"])
    bad = problems(ROOT, data, catalogue(ROOT), claimed)
    for line in bad:
        print(f"lessons: {line}", file=sys.stderr)
    # as in known_faults.py: a missing claim keeps --check red and stops no writing
    if [p for p in bad if not p.endswith(UNCLAIMED)] or bad and "--check" in argv:
        return 1
    made, file = page(data), ROOT / PAGE
    if "--check" in argv:
        if not file.is_file() or file.read_text(encoding="utf-8") != made:
            print(f"lessons: {PAGE} is stale: run python3 tools/lessons.py", file=sys.stderr)
            return 1
        print(f"lessons: {len(data['entries'])} entries, current")
        return 0
    file.write_text(made, encoding="utf-8")
    print(f"lessons: {PAGE} written, {len(data['entries'])} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
