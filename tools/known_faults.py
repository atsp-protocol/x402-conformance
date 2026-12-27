#!/usr/bin/env python3
"""XC-479: the known faults of each release. docs/known-faults.json is the file; made from it are the page docs/KNOWN-FAULTS.md
and the copy that each package carries.

    python3 tools/known_faults.py                 writes them
    python3 tools/known_faults.py --check         ends with 1 when one is stale or an entry breaks a rule (CI runs it)
    python3 tools/known_faults.py --notice X.Y.Z  prints the notice for the page of that release

After each release, a fault of the suite's own that is found in it gets an entry, and the file the next `version` and the
day as its `date`. An entry needs a test that shows the fault, says plainly what the line in front of a reader is worth, and
names nobody else's software. A release that no entry speaks of stands in `none_known`, or the list says nothing of it."""
from __future__ import annotations

import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

import lessons

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from x402conf import __version__, known_faults  # noqa: E402

DATA, PAGE = "docs/known-faults.json", "docs/KNOWN-FAULTS.md"
PYTHON, NODE = "src/x402conf/fixtures/known-faults.json", "ts/src/known-faults-data.ts"
KINDS = ("false alarm", "let pass", "wrong advice", "exit code", "other")
MEMBERS = ("id", "releases", "kind", "where", "wrong", "mended_in", "task", "tests")
OPTIONAL = ("releases_note", "only_in", "beside", "sentence")
LINES = {"pass": "a passed", "fail": "a failed", "unsupported": "an unsupported"}
PROGRAMS = {"x402conf": "the Python command", "x402conf-svm": "the Node command"}
UNCLAIMED = " is not claimed as done, so it mended nothing yet"
PLAIN = {"false alarm": "can be left as it is", "let pass": "This pass does not show"}


def _number(release: str) -> tuple[int, ...]:
    return tuple(int(n) for n in release.split(".")) if re.fullmatch(r"\d+\.\d+\.\d+", release) else ()


def _of_an_entry(root: Path, e: dict[str, Any], ids: set[str], claimed: set[str], out_there: set[str]) -> list[str]:
    said = [f"no words in {m}" for m in MEMBERS if not e.get(m)]
    said += [f"an unknown member {m}" for m in e if m not in (*MEMBERS, *OPTIONAL)]
    if said:
        return said
    if e["kind"] not in KINDS:
        said.append(f"its kind is one of: {', '.join(KINDS)}")
    said += [f"{r} is no release of the change log" for r in (*e["releases"], e["mended_in"]) if r not in out_there]
    if any(_number(e["mended_in"]) <= _number(r) for r in e["releases"]):
        said.append("the release that mends it is later than those that have it")
    if e["task"] not in claimed:
        said.append(f"{e['task']}{UNCLAIMED}")
    said += [f"the catalogue has no check {w}" for w in e["where"] if lessons.CHECK.fullmatch(w) and w not in ids]
    beside, sentence = e.get("beside"), str(e.get("sentence", ""))
    if any(w in ids for w in e["where"]) != bool(beside) or bool(beside) != bool(sentence):
        said.append("an entry that names a check has beside and sentence, and no other has them")
    if beside and not set(beside) <= set(LINES):
        said.append(f"beside takes {', '.join(LINES)}")
    if beside and PLAIN.get(e["kind"], "") not in sentence:
        said.append(f"the sentence of a {e['kind']} says plainly: {PLAIN[e['kind']]}")
    if e.get("only_in", "x402conf") not in PROGRAMS:
        said.append(f"only_in takes {', '.join(PROGRAMS)}")
    said += [f"the test is not there: {t}" for t in e["tests"] if not lessons.test_is_there(root, t["file"], t["name"])]
    others = [w for w in e["where"] if not (root / w).exists()]   # a path of ours reads like a repository's name
    text = "\n".join([e["wrong"], sentence, *others, str(e.get("releases_note", ""))])
    return said + [f"it names {what}" for what in lessons.names_of_others(text, ids)]


def problems(root: Path, data: Any) -> list[str]:
    ids = lessons.catalogue(root)
    try:
        faults = known_faults.accept(data)   # what the commands themselves ask of a list
    except known_faults.NotRead as e:
        return [f"{DATA}: {e}: releases, where, beside and sentence hold plain text, and sentence one line"]
    out: list[str] = []
    try:
        datetime.date.fromisoformat(faults.date)
    except ValueError:
        out.append(f"{faults.date} is no date")
    claimed = set(json.loads((root / "vv" / "claims.json").read_text(encoding="utf-8"))["done"])
    out_there = set(re.findall(r"^## (\d+\.\d+\.\d+)\b", (root / "CHANGELOG.md").read_text(encoding="utf-8"), re.M))
    for n, e in enumerate(data["entries"], 1):
        if e["id"] != f"K{n}":
            out.append(f"entry {n} has the id {e['id']}: the ids go K1, K2 and on without a gap: none is taken away")
        out += [f"{e['id']}: {p}" for p in _of_an_entry(root, e, ids, claimed, out_there)]
    named = {r for e in data["entries"] for r in e["releases"]}
    out += [f"{r} can't have a known fault and none" for r in sorted(named & set(faults.none_known))]
    if __version__ not in named | set(faults.none_known):
        out.append(f"the list says nothing of {__version__}, the release of this tree: an entry, or its place in none_known")
    return out


def _entry(e: dict[str, Any]) -> list[str]:
    one = f" Only in {PROGRAMS[e['only_in']]}." if "only_in" in e else ""
    where = ", ".join(f"`{w}`" for w in e["where"])
    out = [f"**{e['id']}**, {where}: {e['kind']}, mended in {e['mended_in']}. {e['wrong']}{one}"]
    if "sentence" in e:
        out.append(f"  - Beside {' or '.join(LINES[b] for b in e['beside'])} line: {e['sentence']}")
    return out


def _releases(data: dict[str, Any]) -> list[str]:
    """Every release that the list speaks of, the newest first."""
    named = {r for e in data["entries"] for r in e["releases"]} | set(data["none_known"])
    return sorted(named, key=_number, reverse=True)


def page(data: dict[str, Any]) -> str:
    out = ["# The known faults of each release", "",
           "Generated from [known-faults.json](known-faults.json) by `python3 tools/known_faults.py`; do not edit.", "",
           f"Version {data['version']} of the list, {data['date']}. It holds the suite's own faults that were found after a",
           "release was out: a check that fails sound software, a check that lets something pass, advice that was wrong. A",
           "fault in somebody else's software is never in it. [LESSONS.md](LESSONS.md) says how faults of ours were found and",
           "what holds them now.", "",
           "Every result names this list, with the version and the date it used, and puts the sentence of an entry beside the",
           "line it speaks of. No command fetches it unasked: a package carries the list as it was at its release. To read",
           "a newer one, give its address or a file:", "",
           f"    --known-faults {known_faults.FILE}", "",
           "`x402conf report` puts the sentences beside a result that an earlier release made. No verdict and no exit code",
           "changes by any of it."]
    for release in _releases(data):
        entries = [e for e in data["entries"] if release in e["releases"]]
        out += ["", f"## {release}", ""]
        if not entries:
            out.append(f"No fault of {release} is known that is not mended in it.")
        for e in entries:
            out += [f"- {line}" if not line.startswith(" ") else line for line in _entry(e)]
            tests = "; ".join(f"`{t['file']}`: {t['name']}" for t in e["tests"])
            note = f"; {e['releases_note']}" if e.get("releases_note") else ""
            out.append(f"  - In {', '.join(e['releases'])}{note}. {e['task']}, shown by {tests}")
    return "\n".join(out) + "\n"


def notice(data: dict[str, Any], release: str) -> str:
    """The text for the page of one release, from the same file."""
    out = [f"## Known faults of {release}", "",
           f"By version {data['version']} of {data['date']} of "
           "[the list](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/KNOWN-FAULTS.md).", ""]
    entries = [e for e in data["entries"] if release in e["releases"]]
    if entries:
        out += [f"- {line}" if not line.startswith(" ") else line for e in entries for line in _entry(e)]
    elif release in data["none_known"]:
        out.append(f"No fault of {release} is known that is not mended in it.")
    else:
        out.append(f"The list says nothing of {release}.")
    return "\n".join(out) + "\n"


def files(data: dict[str, Any]) -> dict[str, str]:
    """Everything that is made from the list, by its path."""
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    return {PAGE: page(data), PYTHON: text,
            NODE: "// written by tools/known_faults.py from docs/known-faults.json: the list as it was at release (XC-479)\n"
                  f"export const DATA: unknown = {text.rstrip()};\n"}


def main(argv: list[str]) -> int:
    data = json.loads((ROOT / DATA).read_text(encoding="utf-8"))
    bad = problems(ROOT, data)
    for line in bad:
        print(f"known_faults: {line}", file=sys.stderr)
    # a mend is claimed when the release is signed, and the packages carry the list before that: a missing claim keeps --check
    # red and stops no writing; a fault of the list itself stops both
    if [p for p in bad if not p.endswith(UNCLAIMED)] or bad and argv:
        return 1
    if argv[:1] == ["--notice"] and len(argv) == 2:
        print(notice(data, argv[1]), end="")
        return 0
    if argv not in ([], ["--check"]):
        print("known_faults: takes --check, or --notice X.Y.Z", file=sys.stderr)
        return 2
    made = files(data)
    stale = [p for p, text in made.items() if not (ROOT / p).is_file() or (ROOT / p).read_text(encoding="utf-8") != text]
    if argv and stale:
        print(f"known_faults: stale: {', '.join(stale)}: run python3 tools/known_faults.py", file=sys.stderr)
        return 1
    for p in stale:
        (ROOT / p).write_text(made[p], encoding="utf-8")
    print(f"known_faults: version {data['version']} of {data['date']}, {len(data['entries'])} entries, "
          + ("current" if argv else f"{len(stale)} files written"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
