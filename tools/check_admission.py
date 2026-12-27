#!/usr/bin/env python3
"""XC-386: a new check is admitted by one written rule, docs/CHECK-ADMISSION.md.

    python3 tools/check_admission.py           print each check that is newer than the last release, and what it lacks
    python3 tools/check_admission.py --check   the same; exit 1 when one of them lacks a part

A check is new when the catalogue (src/x402conf/spec.py) holds its id and the last release tag does not. Checks that a
release holds are not judged again. Of a new one six parts are asked:

  class        normative, security-profile or resilience
  ground       normative: a clause anchor in the pinned specification (docs/check-ids.json, resolved by traceability.py);
               the other two: the failure that was reproduced, in the proposal
  faulty build at least one that the check is proven to catch, resolved as tools/mutation_matrix.py resolves it
  control      at least one passing control, resolved the same way; never a reference that is a faulty build too
  fix text     a section in docs/FIXES.md
  proposal     docs/proposals/checks/<id>.md: how the specification was read, and where to object

Of a TypeScript reference this gate asks more than the matrix does: a test( or it( call whose title begins with it, not in
a comment, not skipped and not a todo. That the test passes is the ts job's to show.

Of EVERY check of the catalogue, a released one too, one thing more is asked (XC-415): at least one of the test files that
hold its controls and faulty builds uses code of the suite, and each title stands in one. An entry that is only a model says
so where it runs, in the words of tools/build_coverage.py MODEL.

Of a new check whose proposal says that it comes from a finding a seventh part is asked (XC-444): its record in
evidence/seen-on-the-real-thing.json, red on a published version for the fault's own reason, green on a mended one, and the
sound case accepted; or 'not run' and why. The reason is looked for in the kept output, not the colour alone.

A check that comes from a coordinated disclosure has no proposal: docs/proposals/checks/disclosed.json names its id and
the day the finding became public, and nothing else. A description there is refused.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_coverage  # noqa: E402
import check_ids  # noqa: E402
import mutation_matrix  # noqa: E402
from agent_surface import fix_sections  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROPOSALS = "docs/proposals/checks"
DISCLOSED = f"{PROPOSALS}/disclosed.json"
CLASSES = ("normative", "security-profile", "resilience")
READING, FAILURE, OBJECT = "Reading of the specification", "The reproduced failure", "Where to object"
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# What the TypeScript of a test file is made of, as far as a title needs it: comments, regular expressions and strings are
# stepped over whole, so that a call inside one of them is no call.
_STR = r"""\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`"""
_TOKEN = re.compile(rf"""/\*.*?\*/|//[^\n]*|(?<=[(,=:\[!&|?{{}};])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*
                    |(?<![\w.$])(?:test|it)\(\s*(?P<title>{_STR})|{_STR}""", re.S | re.X)
# Code of the suite in a test file: a module or a built command of ts/src, or the Python package. A comment is none.
SUITE_TS = re.compile(r"""["'`](?:\.\./)+src/[\w./-]+["'`]""")
SUITE_PY = re.compile(r"^\s*(?:from|import)\s+x402conf\b", re.M)
COMMENT = re.compile(r"/\*.*?\*/|(?:^|(?<=\s))//[^\n]*", re.S)
PARTS = ("class", "ground", "faulty build", "control", "fix text", "proposal", "real thing")
SEEN, RUNS_ASKED = "evidence/seen-on-the-real-thing.json", ("red", "green", "sound")   # XC-444
RUN_NAMES = ("package", "version", "integrity", "case", "reason", "day", "output")
FROM_A_FINDING = re.compile(r"^Comes from a finding: (yes|no)\.$", re.M)


def read(root: str, rel: str) -> str | None:
    try:
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None


def sections(text: str) -> dict[str, str]:
    """The text under each '## ' heading; a comment is no text."""
    out: dict[str, str] = {}
    for part in re.split(r"^## ", re.sub(r"<!--.*?-->", "", text, flags=re.S), flags=re.M)[1:]:
        head, _, body = part.partition("\n")
        out[head.strip()] = body.strip()
    return out


def test_titles(root: str) -> list[str]:
    """The titles of the tests under ts/test/ that run: test.skip and test.todo are no such call."""
    out: list[str] = []
    folder = os.path.join(root, "ts", "test")
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".ts"):
            out += titles_of(read(root, f"ts/test/{name}") or "")
    return out


def titles_of(text: str) -> list[str]:
    return [re.sub(r"\\(.)", r"\1", m["title"][1:-1]) for m in _TOKEN.finditer(text) if m["title"]]


def hollow(catalog: dict[str, dict[str, Any]], runs: dict[str, str], ts: dict[str, str],
           py: dict[str, str]) -> dict[str, str]:
    """The entries whose tests touch nothing of the suite, each with the reason. ts and py: the test files, name to text.
    A double or a guard of the suite (fault:, guard:) is code of the suite by itself."""
    titles = {name: titles_of(text) for name, text in ts.items()}
    out: dict[str, str] = {}
    for cid, e in catalog.items():
        used, seen = False, set()
        for ref in [*(e.get("controls") or []), *(e.get("faulty") or [])]:
            kind, _, name = str(ref).partition(":")
            if kind in ("fault", "guard"):
                used = True
                continue
            if kind == "ts":
                files = {f for f, have in titles.items() if any(t.startswith(name) for t in have)}
                used = used or any(SUITE_TS.search(COMMENT.sub("", ts[f])) for f in files)
            else:
                short = name.rsplit(".", 1)[-1]
                files = {f for f, text in py.items() if re.search(rf"def {re.escape(short)}\(", text)}
                used = used or any(SUITE_PY.search(py[f]) for f in files)
            if not name or not files:
                out[cid] = f"no test file holds the test it names: {ref}"
            seen |= files
        model = build_coverage.MODEL in runs.get(cid, "")
        if cid in out:
            continue
        if not used and not model:
            out[cid] = (f"its tests use nothing of the suite ({', '.join(sorted(seen))}): make it a check, or say where it "
                        f"runs that it is {build_coverage.MODEL}")
        elif used and model:
            out[cid] = "it says that it is a model, and its tests use the suite: take the words away"
    return out


def tree(root: str, folder: str, ending: str) -> dict[str, str]:
    at = os.path.join(root, *folder.split("/"))
    names = sorted(os.listdir(at)) if os.path.isdir(at) else []
    return {f"{folder}/{n}": read(root, f"{folder}/{n}") or "" for n in names if n.endswith(ending)}


def disclosed(raw: str | None, today: datetime.date) -> tuple[dict[str, str], dict[str, str]]:
    """The marks that hold, and why each other one does not."""
    good: dict[str, str] = {}
    bad: dict[str, str] = {}
    marks = json.loads(raw) if raw is not None else {}
    if not isinstance(marks, dict):
        raise SystemExit(f"check_admission: {DISCLOSED} is not an object of ids and days")
    for cid, day in marks.items():
        if not isinstance(day, str) or not DAY.fullmatch(day):
            bad[cid] = f"its mark in {DISCLOSED} holds more or other than a day (YYYY-MM-DD): no description belongs there"
            continue
        try:
            when = datetime.date.fromisoformat(day)
        except ValueError:
            bad[cid] = f"its mark in {DISCLOSED} is no day of the calendar"
            continue
        if when > today:
            bad[cid] = f"its mark in {DISCLOSED} names a day to come: the finding is not public yet"
        else:
            good[cid] = day
    return good, bad


def judge(cid: str, entry: dict[str, Any], *, anchor: Any, proven: dict[str, bool], fix: str | None, proposal: str | None,
          mark: str | None = None, bad_mark: str | None = None) -> dict[str, str]:
    """What the check lacks, by part; empty when it is admitted. `proven` says of each reference whether it holds."""
    lacks: dict[str, str] = {}
    kind = entry.get("profile")
    if kind not in CLASSES:
        lacks["class"] = f"its class is {kind!r}, not one of {', '.join(CLASSES)}"
    text = sections(proposal) if proposal is not None else {}
    if kind == "normative" and not anchor:
        lacks["ground"] = "a normative check needs an anchor in the pinned specification (docs/check-ids.json)"
    elif kind in CLASSES[1:] and not mark and not text.get(FAILURE):
        lacks["ground"] = f"a {kind} check needs the failure it guards against, reproduced: '## {FAILURE}' in its proposal"
    for part, key, what in (("faulty build", "faulty", "is proven to catch"), ("control", "controls", "passes")):
        refs = [str(r) for r in entry.get(key) or []]
        if not refs:
            lacks[part] = f"no {part} is named that it {what}"
        elif missing := [r for r in refs if not proven.get(r)]:
            lacks[part] = f"not shown: {', '.join(missing)}"
    both = sorted({str(r) for r in entry.get("faulty") or []} & {str(r) for r in entry.get("controls") or []})
    if both:
        lacks.setdefault("control", f"one test cannot be the faulty build and the control: {', '.join(both)}")
    if not (fix or "").strip():
        lacks["fix text"] = "no section in docs/FIXES.md"
    if bad_mark:
        lacks["proposal"] = bad_mark
    elif mark and proposal is not None:
        lacks["proposal"] = f"it has a proposal and a mark in {DISCLOSED}: one of the two"
    elif not mark:
        where = f"{PROPOSALS}/{cid}.md"
        if proposal is None:
            lacks["proposal"] = f"{where} is missing"
        elif not text.get(READING):
            lacks["proposal"] = f"{where} does not say how the specification was read: '## {READING}'"
        elif "https://" not in text.get(OBJECT, ""):
            lacks["proposal"] = f"{where} does not say where to object, with an address: '## {OBJECT}'"
    return lacks


def output_of(root: str, ref: str) -> str | None:
    """The part of a kept output that a run was read from, as JSON text: 'file.json#A.b'. None when it isn't there."""
    rel, _, at = ref.partition("#")
    raw = read(root, rel) if rel.startswith("evidence/") and ".." not in rel else None
    try:
        node = json.loads(raw) if raw is not None else None
        for key in at.split("."):
            node = node[key] if node is not None else None
    except (ValueError, KeyError, TypeError):
        return None
    return None if node is None else json.dumps(node, ensure_ascii=False)


def unseen(root: str, cid: str, rec: Any) -> str | None:
    """Why a record doesn't show the check on the real thing (XC-444), or None. 'not run' and why is a record, and no cover."""
    if not isinstance(rec, dict):
        return f"it comes from a finding and {SEEN} has no record of it"
    if "not_run" in rec:
        why = rec["not_run"]
        told = set(rec) == {"not_run"} and isinstance(why, str) and len(why.strip()) >= 20
        return None if told else "its record says 'not run' and not why"
    for name in RUNS_ASKED:
        r = rec.get(name)
        if not isinstance(r, dict):
            return f"its record has no {name} run"
        if lack := [k for k in RUN_NAMES if not str(r.get(k) or "").strip()]:
            return f"its {name} run does not name: {', '.join(lack)}"
        if not DAY.fullmatch(r["day"]):
            return f"its {name} run has no day (YYYY-MM-DD)"
        out = output_of(root, r["output"])
        if out is None:
            return f"the output of its {name} run is not there: {r['output']}"
        if r["reason"] not in out:
            return f"its {name} run: the output does not hold the reason {r['reason']!r}, so it is no record of this"
        failed = '"status": "fail"' in out
        if failed != (name == "red"):
            return f"its {name} run {'failed' if failed else 'did not fail'}"
    if rec["red"]["version"] != rec["sound"]["version"] or rec["red"]["package"] != rec["sound"]["package"]:
        return "its red and its sound run are not of the same package and version"
    return None


def new_checks(root: str) -> tuple[str, dict[str, dict[str, Any]]]:
    tags = check_ids.release_tags(root)
    if not tags:
        raise SystemExit("check_admission: no release tags in this clone: fetch the tags (git fetch --tags) and run again")
    held = check_ids.catalog_at(root, tags[-1])
    if not held:
        raise SystemExit(f"check_admission: the catalogue at {tags[-1]} cannot be read")
    return tags[-1], {i: e for i, e in check_ids.current_catalog(root).items() if i not in held}


def run(root: str, today: datetime.date) -> tuple[str, dict[str, dict[str, str]]]:
    last, new = new_checks(root)
    good, bad = disclosed(read(root, DISCLOSED), today)
    if not new:
        return last, {}
    trace = json.loads(read(root, "docs/traceability.json") or '{"rows": []}')
    anchors = {r["id"]: r.get("anchor") for r in trace["rows"]}
    fixes = fix_sections(read(root, "docs/FIXES.md") or "")
    mutation_matrix._load(root)
    ts, titles = mutation_matrix.ts_titles(root), test_titles(root)
    ran = mutation_matrix.ahead(r for e in new.values() for r in [*(e.get("faulty") or []), *(e.get("controls") or [])])

    def holds(cid: str, ref: str) -> bool:
        kind, _, name = ref.partition(":")
        if kind == "ts":
            return bool(name) and any(t.startswith(name) for t in titles)
        try:
            return bool(mutation_matrix.resolve(cid, ref, root, ts, ran)["caught"])
        except (ImportError, AttributeError):   # a test that does not exist proves nothing
            return False
    out = {}
    records = (json.loads(read(root, SEEN) or "{}") or {}).get("checks", {})
    for cid, e in sorted(new.items()):
        proven = {str(r): holds(cid, str(r)) for r in [*(e.get("faulty") or []), *(e.get("controls") or [])]}
        out[cid] = judge(cid, e, anchor=anchors.get(cid), proven=proven, fix=fixes.get(cid),
                         proposal=read(root, f"{PROPOSALS}/{cid}.md"), mark=good.get(cid), bad_mark=bad.get(cid))
        if (text := read(root, f"{PROPOSALS}/{cid}.md")) is not None:
            says = FROM_A_FINDING.findall(text)
            if len(says) != 1:
                out[cid]["real thing"] = "its proposal does not say, once, 'Comes from a finding: yes.' or '... no.'"
            elif says == ["yes"] and (why := unseen(root, cid, records.get(cid))):
                out[cid]["real thing"] = why
    return last, out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when a new check lacks a part")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    last, judged = run(a.root, datetime.datetime.now(datetime.timezone.utc).date())
    for cid, lacks in judged.items():
        print(f"{cid}: " + ("admitted" if not lacks else "NOT ADMITTED"))
        for part in PARTS:
            if part in lacks:
                print(f"  {part}: {lacks[part]}")
    refused = sum(1 for x in judged.values() if x)
    catalog = check_ids.current_catalog(a.root)
    kept = (json.loads(read(a.root, SEEN) or "{}") or {}).get("checks", {})
    wrong = {cid: why for cid, rec in kept.items()
             if (why := unseen(a.root, cid, rec) or (None if cid in catalog else "no such check"))}
    for cid, why in wrong.items():
        print(f"{cid}: ITS RECORD IS REFUSED: {why}")
    empty = hollow(catalog, build_coverage.RUNS, tree(a.root, "ts/test", ".ts"), tree(a.root, "tests", ".py"))
    for cid, why in empty.items():
        print(f"{cid}: REFUSED: {why}")
    print(f"check_admission: {len(judged)} check(s) newer than {last}, {refused} not admitted; {len(catalog)} in the "
          f"catalogue, {len(empty)} without a test of the suite's own code")
    print(f"check_admission: {sum('not_run' not in r for r in kept.values())} check(s) seen on the real thing, "
          f"{sum('not_run' in r for r in kept.values())} not run and why, {len(wrong)} record(s) refused")
    return 1 if a.check and (refused or empty or wrong) else 0


if __name__ == "__main__":
    sys.exit(main())
