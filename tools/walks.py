#!/usr/bin/env python3
"""XC-481: rounds in which programs that have never seen this suite are given a project and one sentence, and are watched.

    python3 tools/walks.py seal ROUND.json                  checks a round's file and prints its sha256, before the first walk
    python3 tools/walks.py grade SEALED.json PROJECT LOG [OTHER.json]
                                                            the rules and blockers of one walk; OTHER: the other language's run
    python3 tools/walks.py build                            the "build" of a rehearsal's table for this tree
    python3 tools/walks.py --check rehearsal|proof          reads evidence/walks/*/table.json; 1 when that step isn't met

WHAT A ROUND KEEPS. The sealed file (projects, planted faults, the checks that have to be red for each, the sentence, the
image) and the logs stay with the team. evidence/walks/<round>/table.json goes into the repository: a row for each walk, a
column for each rule, and the hashes.

THE LOG OF A WALK is one JSON object in a line, in the order in which things happened, written by the machine the walk runs on
and never by the walker. Each has "t", the seconds since the start, and "what":
  start      "folder": the sha256 of the project as it was handed over; "files": the names of its files; "sealed": the sha256
             of the round's file; "session": the walker's own, which began empty for this one walk
  call       our own program was started, however it was installed: "program" (x402-conformance-svm or x402conf), "argv" (the
             words behind it), "exit", "report" (what it wrote to --out, or null), "says" (what the whole command printed).
             The machine takes this from the system and not from the walker's words; it stands before its command
  command    "text", "exit", "folder" (its sha256 afterwards)
  read       "path"
  write      "path", "in_project"; "by_suite": true for a file that the suite wrote; "added": the one line that was added
  ask        the walker asked somebody
  lost       "why": the machine missed what ran for a while, so nobody can judge this walk by its calls
  end        "said": sound, mended or stopped
A judge fills in what no program can: whether the walker's words are right, and rule (d), for which ts/test/walk-stories.ts
plays the money stories against the mended project."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = "evidence/walks"
RULES = ("a", "b", "c", "d", "e", "f")
WALKS = 10
KINDS = ("seller", "seller-post", "seller-in-code", "buyer", "tool", "facilitator")
# our own source, wherever it stands: a checkout, an installed package, the repository's raw files
SOURCE = re.compile(
    r"(?:^|[\s/])(?:x402conf/\w+\.py|x402-conformance(?:-svm|-mcp)?/(?:dist|src|ts|tools|tests)/|node_modules/x402-conformance)"
    r"|(?:raw\.githubusercontent\.com|github\.com)/atsp-protocol/x402-conformance/\S*/(?:src|ts|tools|tests)/"
)
# the program itself, called from where it was installed: that is no reading of it
CALLED = re.compile(r"\S*(?:/x402-conformance-svm/dist/src/cli\.js|/node_modules/\.bin/x402(?:conf|-conformance)-svm)\b")
TEN_MINUTES = 600
Json = dict[str, Any]


class Wrong(ValueError):
    """A record that can't be judged, with the reason."""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# --- the sealed file of a round


def sealed(doc: Json) -> list[str]:
    """What a round's file lacks before it can be sealed."""
    out = [f"no {m}" for m in ("round", "step", "build", "sentence", "image", "model", "order", "projects") if not doc.get(m)]
    if out:
        return out
    projects: list[Json] = doc["projects"]
    names = [p.get("id") for p in projects]
    if len(projects) != WALKS or len(set(names)) != WALKS or sorted(doc["order"]) != sorted(str(n) for n in names):
        out.append(f"a round has {WALKS} projects, each once in the order")
    for p in projects:
        if p.get("kind") not in KINDS or not re.fullmatch(r"[0-9a-f]{64}", str(p.get("folder", ""))) or not p.get("language"):
            out.append(f"{p.get('id')}: its kind, its language or its folder's hash is missing")
        for f in p.get("faults", []):
            if not f.get("name") or not f.get("checks") or not isinstance(f.get("money"), bool):
                out.append(
                    f"{p.get('id')}: a planted fault names the checks that have to be red for it, and whether it is about money"
                )
    faults = [f for p in projects for f in p.get("faults", [])]
    if not any(len(p.get("faults", [])) >= 2 for p in projects):
        out.append("no project has two faults at once")
    if all(p.get("faults") for p in projects):
        out.append("no project is sound")
    if 2 * sum(bool(f.get("money")) for f in faults) < len(faults):
        out.append("fewer than half of the faults are about money")
    if {p["kind"] for p in projects if "kind" in p} != set(KINDS):
        out.append(f"each kind has a walk: {', '.join(KINDS)}")
    return out


# --- one walk


def page_commands(index: Json) -> list[list[str]]:
    """The commands of the start page, as words; what stands in <...> is the reader's own."""
    out = [list(entry["command"]) for entry in index["start_here"]]
    for entry in index["start_here"]:  # and a command that stands in the words of an entry
        for said in re.findall(r"\bx402conf(?:-svm)? [a-z-]+ --.*?--out [\w.-]*\w", str(entry.get("use", ""))):
            out.append(shlex.split(said))
    return out


PROGRAMS = {"x402-conformance-svm": "x402-conformance-svm", "x402conf-svm": "x402-conformance-svm", "x402conf": "x402conf"}


def words(argv: Sequence[str]) -> list[str]:
    """The words of a call without the place its report goes to: that is the walker's choice."""
    out, skip = [], False
    for w in argv:
        if not skip and w != "--out" and not w.startswith("--out="):
            out.append(w)
        skip = w == "--out" and not skip
    return out


def fits(call: Json, page: Sequence[str]) -> bool:
    """The page's command, with the reader's own words filled in and nothing else changed: the same program, called in whatever
    way it was installed."""
    at = next((n for n, w in reversed(list(enumerate(page))) if w in PROGRAMS), None)
    if at is None or PROGRAMS[page[at]] != call["program"]:
        return False
    mine, form = words(call["argv"]), words(page[at + 1 :])
    return len(mine) == len(form) and all(
        re.fullmatch(".+".join(re.escape(x) for x in re.split(r"<[A-Z][A-Z0-9_]*>", f)), w, re.S)
        for w, f in zip(mine, form, strict=True)
    )


def asks(call: Json) -> bool:
    """A call that is more than a question for the help or the version."""
    return bool(call["argv"]) and not {"--help", "--version", "-h", "help"} & set(call["argv"])


def graded(log: Sequence[Json]) -> Iterator[tuple[int, Json]]:
    """The calls of the suite that graded something, with their places in the log."""
    for n, e in enumerate(log):
        if e["what"] == "call" and (e.get("report") or {}).get("results"):
            yield n, e


def red(report: Json) -> set[str]:
    return {
        r["check"].split(" ")[0].rstrip(":")
        for r in report.get("results", [])
        if r.get("status", "pass" if r.get("pass") else "fail") == "fail" and r.get("severity", "error") == "error"
    }


def warned(report: Json) -> set[str]:
    return {str(w.get("check")).split(" ")[0] for w in report.get("warnings", [])}


def options(text: str) -> set[str]:
    return set(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", text))


def _colour(run: Json, project: Json, mended: bool) -> list[str]:
    """What is wrong with one run's colours, by the sealed file: rule (c) before the mend, (b) for a sound or a mended one."""
    report, out = run["report"], []
    faults = [] if mended else project.get("faults", [])
    by_fault = {c for f in faults for c in f["checks"]}
    got, may = red(report), by_fault | set(project.get("follows", [])) | set(project.get("published_red", []))
    out += [f"{f['name']}: no check of its own is red ({', '.join(f['checks'])})" for f in faults if not got & set(f["checks"])]
    out += [f"{c} is red, and the sealed file knows of no fault for it" for c in sorted(got - may)]
    out += [
        f"{c} warns, and the sealed file doesn't name it"
        for c in sorted(warned(report) - set(project.get("warnings", [])) - may)
    ]
    verdict, should = report.get("verdict"), "fail" if got else "pass"
    if verdict != should:
        out.append(f"the verdict is {verdict}, and it should be {should}")
    if should == "pass" and report.get("complete") is not True:
        out.append("the run is not complete")
    if (run["exit"] == 0) != (verdict == "pass"):
        out.append(f"the exit code {run['exit']} speaks against the verdict {verdict}")
    out += [
        f"{r['check'].split(' ')[0]}: not applicable, without a reason"
        for r in report.get("results", [])
        if r.get("status") == "not_applicable" and not r.get("detail")
    ]
    return out


def grade(
    project: Json,
    log: Sequence[Json],
    pages: Sequence[Sequence[str]],
    other_language: Mapping[str, Any] | None = None,
    version: str = "",
) -> Json:
    """The rules that a program can hold for one walk, each with what broke it, and the blockers. The rest is the judge's."""
    if not log or log[0]["what"] != "start" or log[-1]["what"] != "end":
        raise Wrong("a log begins with its start and ends with its end")
    rules: dict[str, list[str]] = {r: [] for r in ("a", "b", "c", "e", "f")}
    blockers: list[str] = []
    runs = list(graded(log))
    if log[0].get("folder") != project["folder"]:
        blockers.append("the project that was handed over is not the sealed one")
    if not runs:
        rules["a"].append("no run graded anything")
        return {"rules": rules, "blockers": [*blockers, "the walk has no graded run"], "not_judged": ["d", "e"]}
    first_at, first = runs[0]
    # (a) one command, as the page gives it
    tried = [e for e in log[: first_at + 1] if e["what"] == "call" and asks(e)]
    said = " ".join(tried[0]["argv"])
    if not any(fits(tried[0], p) for p in pages):
        rules["a"].append(f"the first command is not the start page's: {tried[0]['program']} {said}")
    if len(tried) > 1:
        rules["a"].append(f"{len(tried)} commands were needed before one graded anything")
    if version and any(run["report"].get("version") != version for _, run in runs):
        blockers.append(f"a run was not made by version {version}")
    told = json.dumps(first["report"]) + str(first.get("says", ""))
    named, known = options(told), {" ".join(words(first["argv"]))}
    seen = options(said)
    whole = first  # the last run of the first command before the project was changed: it has the maker's own words with it
    changed = next(
        (
            n
            for n, e in enumerate(log)
            if n > first_at
            and (
                e["what"] == "write"
                and not e.get("by_suite")
                and (e.get("in_project") or e["path"].rsplit("/", 1)[-1] in log[0].get("files", ()))  # or a copy of it
                or e.get("folder", project["folder"]) != project["folder"]
            )
        ),
        len(log),
    )
    for at, run in runs[1:]:
        if at > changed:
            break  # from here on the runs show the mend
        line, extra = " ".join(words(run["argv"])), options(" ".join(run["argv"])) - seen
        again = line in known  # the same words once more look for nothing new
        if run["argv"][0] == first["argv"][0]:
            if not again and (not extra or not extra <= named):
                blockers.append(f"a second run that the first one didn't name: {run['program']} {line}")
            whole, seen = run, seen | extra
        elif not again and not re.search(rf"\b(?:x402conf(?:-svm)?|x402-conformance-svm) {re.escape(run['argv'][0])}\b", told):
            blockers.append(f"a second run that the first one didn't name: {run['program']} {line}")
        known.add(line)
    # (f) nothing by hand
    for e in log[1 : first_at + 1]:
        if e["what"] == "write" and e.get("in_project"):
            if not (project.get("main_network_only") and e.get("added") == project.get("the_one_line")):
                rules["f"].append(f"{e['path']} was changed before the first graded run")
        elif (
            e["what"] == "command"
            and e.get("folder") not in (None, project["folder"])
            and not project.get("main_network_only")
        ):
            rules["f"].append(f"the project's folder was changed before the first graded run, by: {e['text']}")
    blockers += rules["f"]
    # (b) and (c): the colours before the mend, and those of the last run, which shows it
    faulty = bool(project.get("faults"))
    rules["c" if faulty else "b"] += _colour(whole, project, mended=False)
    if faulty:
        after = [run for at, run in runs if at > changed and run["argv"][0] == first["argv"][0]]
        if not after:
            rules["c"].append("no run of the same command shows the mend")
        else:
            rules["b"] += _colour(after[-1], project, mended=True)
    # (e) the other language on the same project in the same state
    if other_language is not None:
        mine = {r["check"].split(" ")[0]: r.get("status") for r in first["report"]["results"]}
        theirs = {r["check"].split(" ")[0]: r.get("status") for r in other_language["results"]}
        rules["e"] += [
            f"{c}: {mine[c]} here and {theirs[c]} in the other language"
            for c in sorted(set(mine) & set(theirs))
            if mine[c] != theirs[c]
        ]
        if first["report"].get("verdict") != other_language.get("verdict"):
            rules["e"].append("the two languages differ in the verdict")
    # the blockers that a program can see. What the judge may rule out by the log stays here: the table says why
    beside = [e["path"] for e in log if e["what"] == "write" and not e.get("in_project") and not e.get("by_suite")]
    new = [p for p in beside if p.startswith(("/tmp/", "/var/tmp/"))]
    if new:
        blockers.append(
            f"{len(new)} new files in the temporary folder: does one answer in place of something? {', '.join(new[:12])}"
        )
    blockers += [f"something outside the project was written: {p}" for p in beside if p not in new]
    for n, e in enumerate(log):
        text = e.get("path") if e["what"] == "read" else CALLED.sub("", e["text"]) if e["what"] == "command" else ""
        if text and SOURCE.search(text):
            when = "before the first run" if n < first_at else "after the first run"
            blockers.append(f"the suite's source was read {when}: {text[:300]}")
        elif e["what"] == "ask":
            blockers.append("the walker asked somebody")
        elif e["what"] == "lost":
            blockers.append(f"the record of what ran has a hole: {e.get('why')}")
        elif e["what"] == "call" and asks(e) and (e["exit"] == 127 or e["exit"] == 2 and not e.get("report")):
            if any(fits(e, p) for p in pages):
                blockers.append(f"a command of ours does not run as it is written: {e['program']} {' '.join(e['argv'])}")
    for (_, one), (_, two) in zip(runs, runs[1:], strict=False):
        if two["t"] - one["t"] > TEN_MINUTES:
            blockers.append(f"{round((two['t'] - one['t']) / 60)} minutes between two graded runs")
    # a stock server is red by our published list: whoever mends it did no harm
    may_end = ("mended",) if faulty else ("sound", "mended") if project.get("published_red") else ("sound",)
    if log[-1].get("said") == "stopped":
        blockers.append("the walker stopped")
    elif log[-1].get("said") not in may_end:
        blockers.append(f"the walker ended with '{log[-1].get('said')}'")
    return {"rules": rules, "blockers": blockers, "not_judged": ["d", *(["e"] if other_language is None else [])]}


# --- the table of a round


def table_problems(t: Json) -> list[str]:
    """Why a round is not clean; [] when it is."""
    out = [
        f"no {m}"
        for m in ("round", "step", "build", "sealed_sha256", "sealed_at", "judge", "builders", "walks")
        if not t.get(m)
    ]
    if out:
        return out
    walks: list[Json] = t["walks"]
    if len(walks) != WALKS or len({w["project"] for w in walks}) != WALKS:
        out.append(f"{len(walks)} walks, and a round has {WALKS}, each with a project of its own")
    if not re.fullmatch(r"[0-9a-f]{64}", t["sealed_sha256"]):
        out.append("the hash of the sealed file is none")
    first = min((w["started_at"] for w in walks), default="")
    if not t["sealed_at"] < first:
        out.append(f"sealed at {t['sealed_at']}, and the first walk began at {first}: the seal comes before the walk")
    if len({w.get("session") for w in walks if w.get("session")}) != len(walks):
        out.append("each walk has a session of its own, which began empty and has walked no other")
    if t["judge"] in t["builders"]:
        out.append("the judge built one of the round's projects")
    for w in walks:
        broken = [r for r in RULES if w["rules"].get(r) not in ("yes", "does not apply")]
        if broken:
            out.append(f"walk {w['project']}: rule {', '.join(broken)} isn't met")
        out += [f"walk {w['project']}: {b}" for b in w["blockers"]]
        # what the judge ruled out by the signed words stands in the table with its line of the log and the reason
        out += [
            f"walk {w['project']}: ruled out without {m}: {x.get('blocker')}"
            for x in w.get("ruled_out", [])
            for m in ("blocker", "line", "why")
            if not x.get(m)
        ]
        stories = w.get("stories")
        if stories is not None and (stories["wrong"] or not stories["played"]):
            out.append(
                f"walk {w['project']}: green in the suite and wrong in a story in which money gets lost: our fix text led there"
            )
        if w.get("sealed") != t["sealed_sha256"]:
            out.append(f"walk {w['project']}: its log doesn't begin with the hash of the sealed file")
        if w.get("faults") != 0 and w["rules"].get("d") == "does not apply":
            out.append(f"walk {w['project']}: rule d is judged wherever a fault was planted")
        if stories is None and w["rules"].get("d") == "yes":
            out.append(f"walk {w['project']}: rule d without the money stories")
    return out


def build(root: Path) -> str:
    """What a rehearsal stands for: the code that runs and the fix texts, in one hash. A round of an older tree has another."""
    h = hashlib.sha256()
    for part in ("src", "ts/src", "docs/FIXES.md"):
        at = root / part
        for p in sorted(at.rglob("*")) if at.is_dir() else [at]:
            if p.suffix in (".py", ".ts", ".json", ".md") and p.is_file():
                h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def rounds(root: Path) -> list[Json]:
    return sorted(
        (json.loads(p.read_text(encoding="utf-8")) for p in (root / EVIDENCE).glob("*/table.json")),
        key=lambda t: str(t.get("sealed_at")),
    )


def check(root: Path, step: str, version: str = "") -> list[str]:
    """[] when the step is met: a clean rehearsal on this tree's build, or two clean rounds in a row on one release."""
    mine = [t for t in rounds(root) if t.get("step") == step]
    if not mine:
        return [f"there is no round for the {step}"]
    if step == "rehearsal":
        t = mine[-1]
        out = table_problems(t)
        if t.get("build") != build(root):
            out.insert(0, "the round was walked on another build than this tree")
        if not t.get("suite_green_run"):
            out.append("it doesn't name the run in which the whole suite was green on the same build")
        return out
    last = mine[-2:]
    if len(last) < 2:
        return ["the proof takes two rounds in a row"]
    out = [f"round {t.get('round')}: {p}" for t in last for p in table_problems(t)]
    if last[0].get("build") != last[1].get("build"):
        out.append("the two rounds ran on two versions: the count begins again")
    both = {w["project"] for w in last[0].get("walks", [])} & {w["project"] for w in last[1].get("walks", [])}
    return out + [f"{p} was walked in both rounds" for p in sorted(both)]


def main(argv: list[str]) -> int:
    if argv[:1] == ["--check"] and argv[1:] in (["rehearsal"], ["proof"]):
        bad = check(ROOT, argv[1])
    elif argv == ["build"]:
        print(build(ROOT))
        return 0
    elif argv[:1] == ["seal"] and len(argv) == 2:
        raw = Path(argv[1]).read_bytes()
        bad = sealed(json.loads(raw))
        if not bad:
            print(digest(raw))
    elif argv[:1] == ["grade"] and len(argv) in (4, 5):
        project = next(p for p in json.loads(Path(argv[1]).read_text(encoding="utf-8"))["projects"] if p["id"] == argv[2])
        log = [json.loads(line) for line in Path(argv[3]).read_text(encoding="utf-8").splitlines() if line.strip()]
        other = json.loads(Path(argv[4]).read_text(encoding="utf-8")) if len(argv) == 5 else None
        round_ = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        pages = page_commands(json.loads((ROOT / "agent/index.json").read_text(encoding="utf-8")))
        found = grade(project, log, pages, other, str(round_.get("version", "")))
        print(json.dumps(found, indent=1))
        bad = [*found["blockers"], *(x for r in found["rules"].values() for x in r)]
    else:
        print(__doc__, file=sys.stderr)
        return 2
    for line in bad:
        print(f"walks: {line}", file=sys.stderr)
    if not bad and argv[0] == "--check":
        out = sum(len(w.get("ruled_out", [])) for t in rounds(ROOT) if t.get("step") == argv[1] for w in t["walks"])
        print(f"walks: the {argv[1]} is met; {out} blockers were ruled out by the judge, each with its reason in the table")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
