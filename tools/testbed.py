#!/usr/bin/env python3
"""XC-489: the test codebase. testbed/ holds small projects, each with the one thing it shows, and testbed/expected.json
says what a run of each has to show. This tool runs them and holds them to it.

    python3 tools/testbed.py                      every project, TWICE; both runs equal the file and each other
    python3 tools/testbed.py --shard I/N          the same for one part of the list, as CI does it
    python3 tools/testbed.py --only ID ...        some projects, by name
    python3 tools/testbed.py --check [--since REF]   runs nothing: the form of the file and the source of every row; with REF
                                                  also that no check and its rows changed together without a reason
    python3 tools/testbed.py --against DIR        with the commands of a published release that is installed in DIR
    python3 tools/testbed.py --published X.Y.Z    (or: last) installs that release into a folder of its own first, in CI alone,
                                                  and holds the rows that differ against docs/known-faults.json
    It needs the built suite: cd ts && npm ci && npm run build
    --report FILE   what each run showed, as JSON        --keep DIR   each command's own JSON, of the last run
    --gates-nothing   for the scheduled run: it tells what differs and ends with 0

A row is written by hand, from the fault that was planted or from the stand-in's own book of what moved, BEFORE its
project is run for the first time. A row whose only source is a run of the suite is refused: such a file agrees with
the suite by construction."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from ports import free_port  # noqa: E402  (one counter for this tool and the tests beside it)

FOLDER = ROOT / "testbed"
SCHEMA = "x402-conformance.testbed/1"
SOURCES = ("the planted fault", "the stand-in's book", "the published list", "its own answer", "the specification")
GROUPS = ("sound", "stock", "faulty", "two faults", "nothing to grade")
# The addresses the shops are paid at: the suite's own test key's (ts/test/test-pay-to.ts). Nobody should be paid there.
PAY_TO = {
    "PAY_TO_EVM": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
    "PAY_TO_SOLANA": "2tTRG2oR3k7qkSNHqb7WjJAuFrKuL74ZAnodD6wtoz5N",
}
STATUSES = ("pass", "fail", "unsupported", "not_applicable", "not_run")
MEMBERS = ("id", "group", "kind", "language", "file", "shows", "source", "expect", "since")
OPTIONAL = ("flags", "without", "covers", "book_rows", "looks_up", "method", "at", "path", "changed")
SEEN = ("checks", "reasons", "warnings", "verdict", "complete", "exit", "book")
RUN_S = 150


# ---------------- the file ----------------
def load(folder: Path = FOLDER) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    return data


def expected(data: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    """What a run has to show: what its kind shows of a sound project, and in `expect` what is otherwise here."""
    out = copy.deepcopy(data["kinds"][project["kind"]]["sound"])
    mine = project["expect"]
    if mine.get("only"):  # the run ends early, or asks for less than its kind's command does: these checks and no other
        out["checks"], out["reasons"] = {}, {}
    out["checks"].update(mine.get("checks", {}))
    out["reasons"].update(mine.get("reasons", {}))
    out["reasons"] = {i: why for i, why in out["reasons"].items() if out["checks"].get(i) in ("not_applicable", "unsupported")}
    out.update({k: v for k, v in mine.items() if k in SEEN and k not in ("checks", "reasons")})
    return out


def failed(data: dict[str, Any], project: dict[str, Any]) -> set[str]:
    """What is red or warned of in a row: ids of checks, and `book` for the stories of the money."""
    want = expected(data, project)
    return (
        {i for i, s in want["checks"].items() if s == "fail"}
        | set(want["warnings"])
        | ({"book"} if any((want.get("book") or {}).values()) else set())
    )


def source_problems(data: dict[str, Any], project: dict[str, Any]) -> list[str]:
    source, group = project.get("source") or {}, project["group"]
    kinds = source.get("from")
    kinds = [kinds] if isinstance(kinds, str) else kinds or []
    out = [f"{k!r} is no source: one of {', '.join(SOURCES)}" for k in kinds if k not in SOURCES]
    if not [k for k in kinds if k in SOURCES]:
        return [*out, "its only source is a run of the suite, or none: say what was planted, or what the stand-in's book shows"]
    if len(str(source.get("says", ""))) < 20:
        out.append("its source says nothing")
    red, why = failed(data, project), source.get("red") or {}
    if set(why) != red:
        out.append(
            f"its source gives the reason for {sorted(why) or 'nothing'}, and the row has red: {sorted(red) or 'nothing'}"
        )
    if group == "sound":
        if red:
            out.append("a sound project has nothing red")
        if "the stand-in's book" in kinds and expected(data, project).get("book") != {}:
            out.append("it names the stand-in's book, and no story of the book is held")
    if group in ("faulty", "two faults") and (not red or "the planted fault" not in kinds):
        out.append("a faulty project has something red, and its source is the planted fault")
    return out


def problems(data: Any, folder: Path = FOLDER) -> list[str]:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return [f"expected.json is no {SCHEMA} file"]
    out: list[str] = []
    ids = [p.get("id") for p in data["projects"]]
    out += [f"{i}: more than one project has this name" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for name, kind in data["kinds"].items():
        if (
            set(kind["sound"]) - {"book"} != set(SEEN) - {"book"}
            or kind["sound"]["warnings"]
            or "fail" in kind["sound"]["checks"].values()
        ):
            out.append(f"kind {name}: `sound` holds {', '.join(SEEN)}, with nothing red")
    for p in data["projects"]:
        at = str(p.get("id"))
        gone = [m for m in MEMBERS if not p.get(m) and not (m == "expect" and p.get(m) == {})]
        more = [m for m in p if m not in (*MEMBERS, *OPTIONAL)]
        if gone or more:
            out += [f"{at}: no {m}" for m in gone] + [f"{at}: an unknown member {m}" for m in more]
            continue
        if p["group"] not in GROUPS or p["kind"] not in data["kinds"]:
            out.append(f"{at}: its group is one of {', '.join(GROUPS)}, and its kind one of {', '.join(data['kinds'])}")
            continue
        if not (folder / p["file"]).is_file():
            out.append(f"{at}: there is no file {p['file']}")
        want = expected(data, p)
        bad = {s for s in want["checks"].values() if s not in STATUSES}
        if bad or [k for k in p["expect"] if k not in (*SEEN, "only")]:
            out.append(f"{at}: `expect` holds {', '.join(SEEN)}, and a status is one of {', '.join(STATUSES)}")
        silent = [
            i
            for i, s in want["checks"].items()
            if s in ("not_applicable", "unsupported") and want["reasons"].get(i) not in data["reasons"]
        ]
        if silent:
            out.append(f"{at}: no reason, or one that `reasons` doesn't have, for {', '.join(silent)}")
        out += [f"{at}: {s}" for s in source_problems(data, p)]
    used = {p.get("file") for p in data["projects"]}
    there = {
        str(f.relative_to(folder))
        for f in folder.rglob("*")
        if f.suffix in (".mjs", ".py") and f.parent.name not in ("lib", "__pycache__")
    }
    out += [f"{f}: a project that expected.json doesn't name" for f in sorted(there - used)]
    return out


# ---------------- a check and its rows ----------------
CHECK_CODE = re.compile(r"^(?:src/x402conf/(?!fixtures/).*\.py|ts/src/.*\.ts|ts/mcp/src/.*\.ts)$")


def rows_changed(old: dict[str, Any], new: dict[str, Any]) -> dict[str, set[str]]:
    """The projects that both files have and whose expectation is not the same, each with the checks that moved."""
    before = {p["id"]: expected(old, p) for p in old["projects"] if p["kind"] in old["kinds"]}
    out: dict[str, set[str]] = {}
    for p in new["projects"]:
        if p["id"] not in before:
            continue
        was, now = before[p["id"]], expected(new, p)
        if was != now:
            ids = {
                i
                for i in {*was["checks"], *now["checks"]}
                if was["checks"].get(i) != now["checks"].get(i) or was["reasons"].get(i) != now["reasons"].get(i)
            }
            out[p["id"]] = ids | (set(was["warnings"]) ^ set(now["warnings"]))
    return out


def together(old: dict[str, Any], new: dict[str, Any], files: list[str], tasks: dict[str, str]) -> list[str]:
    """A pull request that changes the code of the checks and what a project has to show: each such row says why, with
    the task whose text says the change (its line that begins with 'Stricter:', or the check by its name)."""
    if not any(CHECK_CODE.match(f) for f in files):
        return []
    was, out = {p["id"]: p for p in old["projects"]}, []
    rows = {p["id"]: p for p in new["projects"]}
    out += [
        f"{i}: a check's code changed and this row is gone: a row is taken away in a pull request of its own"
        for i in was
        if i not in rows
    ]
    for name, ids in rows_changed(old, new).items():
        said = rows[name].get("changed") or {}
        if not said.get("why") or not said.get("task") or said == was[name].get("changed"):
            out.append(
                f"{name}: a check's code and this row changed together, and the row has no new `changed` with why and task"
            )
        elif said["task"] not in tasks:
            out.append(f"{name}: {said['task']} is no task of proofline.json")
        elif "Stricter:" not in tasks[said["task"]] and not all(re.search(rf"\b{i}\b", tasks[said["task"]]) for i in ids):
            out.append(f"{name}: the text of {said['task']} doesn't say that {', '.join(sorted(ids)) or 'this row'} changes")
    return out


def since(ref: str) -> list[str]:
    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout

    base = git("merge-base", ref, "HEAD").strip()
    files = git("diff", "--name-only", base).split()
    if not git("ls-tree", base, "testbed/expected.json").strip():
        return []  # the folder is new
    doc = json.loads((ROOT / "proofline.json").read_text(encoding="utf-8"))
    tasks = {t["id"]: f"{t['title']} {t['description']}" for t in doc["tasks"]}
    return together(json.loads(git("show", f"{base}:testbed/expected.json")), load(), files, tasks)


# ---------------- a run ----------------
def reason_class(table: dict[str, list[str]], result: dict[str, Any]) -> str:
    """The class of a result without a verdict, by the table in expected.json. XC-486 gives the suite a table of its own;
    then this reads that one, here and nowhere else."""
    detail = result.get("detail")
    said = json.dumps(detail if isinstance(detail, dict) else {"detail": detail}, ensure_ascii=False)
    return next((name for name, words in table.items() if any(re.search(w, said) for w in words)), "NOT IN THE TABLE")


def _dicts(v: Any) -> list[dict[str, Any]]:
    if isinstance(v, dict):
        return [v, *(d for x in v.values() for d in _dicts(x))]
    return [d for x in v for d in _dicts(x)] if isinstance(v, list) else []


def shown(doc: dict[str, Any], code: int, table: dict[str, list[str]]) -> dict[str, Any]:
    """What a command's JSON says, in the few words that are compared: never a time, a port or a free text."""
    part = doc.get("results") or doc.get("checks") or []
    results = [r for r in _dicts(part) if isinstance(r.get("check"), str) and isinstance(r.get("pass"), bool)]
    checks: dict[str, str] = {}
    reasons: dict[str, str] = {}
    for r in results:
        cid, status = r["check"].split(" ")[0].rstrip(":"), r.get("status") or ("pass" if r["pass"] else "fail")
        if isinstance(r.get("detail"), dict) and r["detail"].get("deprecated"):
            status = "not_applicable"  # a deprecated check: shown, and counted nowhere
        checks[cid] = status if checks.get(cid, status) == status else ",".join(sorted({*checks[cid].split(","), status}))
        if status in ("not_applicable", "unsupported"):
            reasons[cid] = reason_class(table, r)
    said = [d for d in [doc, *_dicts(doc.get("reports"))] if "verdict" in d and "complete" in d]
    verdicts = [d["verdict"] for d in said]
    return {
        "checks": checks,
        "reasons": reasons,
        "exit": code,
        "warnings": sorted(
            {
                w["check"].split(" ")[0]
                for d in _dicts({k: v for k, v in doc.items() if k in ("warnings", "reports")})
                for w in [d]
                if "warning" in w and isinstance(w.get("check"), str)
            }
        ),
        "verdict": next((v for v in ("fail", "not_graded", "pass") if v in verdicts), None),
        "complete": all(d["complete"] for d in said) if said else None,
    }


class Suite:
    """The commands that are run: this tree's, or those of a published release that is installed in `where`."""

    def __init__(self, where: Path | None = None, keep: Path | None = None) -> None:
        self.where, self.keep = where, keep

    def argv(self, program: str) -> list[str]:
        if program == "x402conf-svm":
            at = self.where / "node_modules" / "x402-conformance-svm" if self.where else ROOT / "ts"
            return ["node", str(at / "dist" / "src" / "cli.js")]
        if program == "x402conf":
            return [str(self.where / "venv" / "bin" / "python") if self.where else sys.executable, "-m", "x402conf"]
        return [str(self.where / "venv" / "bin" / "python") if self.where else sys.executable]

    def env(self) -> dict[str, str]:
        clean = {
            k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "X402_FACILITATOR_URL", "RPC_URL", "X402_RPC_URL")
        }
        return {**clean, "PYTHONDONTWRITEBYTECODE": "1", **({} if self.where else {"PYTHONPATH": str(ROOT / "src")})}


def not_there(said: str, argv: list[str]) -> tuple[str, list[str]]:
    """What a published release says it doesn't have, and the command without it: an option (with its value), or [] for a
    whole command."""
    one = r"unknown or incomplete option (--[a-z-]+)|unrecognized arguments: (--[a-z-]+)|(--[a-z-]+) and (--[a-z-]+) go with"
    found = re.search(one, said)
    gone, rest = "", list(argv)
    for word in [w for w in (found.groups() if found else ()) if w in rest]:
        at = rest.index(word)
        value = at + 1 < len(rest) and not rest[at + 1].startswith("--")
        gone, rest = f"{word} ..." if value else gone or word, rest[:at] + rest[at + 1 + value :]
    command = None if gone else re.search(r"invalid choice: '([a-z-]+)'", said)
    return (command[1], []) if command else (gone, rest)


def end(p: subprocess.Popen[Any]) -> None:
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    p.wait()


def answers(port: int, host: str, p: subprocess.Popen[Any] | None) -> bool:
    for _ in range(200):
        with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as s:
            s.settimeout(1)
            if s.connect_ex((host, port)) == 0:
                return True
        if p is not None and p.poll() is not None:
            return False
        time.sleep(0.05)
    return False


def run_project(data: dict[str, Any], project: dict[str, Any], suite: Suite, folder: Path = FOLDER) -> dict[str, Any]:
    """One run by the project's one command: what it showed, or {"error": ...}, which equals no row."""
    kind = data["kinds"][project["kind"]]
    with tempfile.TemporaryDirectory(prefix="testbed-") as tmp:
        port, host = free_port(), project.get("at", "127.0.0.1")
        file, out = folder / project["file"], Path(tmp) / "out.json"
        env = {"PORT": str(port), "STORE": f"{tmp}/store.json", **PAY_TO, "PYTHONPATH": f"{ROOT / 'src'}:{folder / 'lib'}"}
        program = [sys.executable, "-W", "ignore"] if file.suffix == ".py" else ["node"]
        start = "exec env " + " ".join(shlex.quote(x) for x in (*(f"{k}={v}" for k, v in env.items()), *program, str(file)))
        body = Path(tmp) / "body.json"
        body.write_text("{}", encoding="utf-8")
        words = {
            "BASE": f"http://{f'[{host}]' if ':' in host else host}:{port}",
            "START": start,
            "OUT": str(out),
            "BODY": str(body),
            "FILE": str(file),
        }
        args = [
            a.replace("BASE/paid", f"BASE{project['path']}") if "path" in project else a
            for a in kind["command"][1:]
            if a not in project.get("without", [])
        ] + project.get("flags", [])
        argv = suite.argv(kind["command"][0]) + [re.sub("|".join(words), lambda m: words[m.group()], a) for a in args]
        # the library kind is one process with the suite: a published release brings its own x402conf
        library = {"PYTHONPATH": str(folder / "lib") if suite.where else env["PYTHONPATH"]}
        server = None
        try:
            if kind.get("served"):  # a command that asks a server that runs already
                server = subprocess.Popen(
                    ["sh", "-c", start], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
                )
                if not answers(port, host, server):
                    return {"error": "the project did not start"}
            missing: list[str] = []
            while True:
                r = subprocess.run(
                    argv,
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    timeout=RUN_S,
                    env={**suite.env(), **(library if kind["command"][0] == "python3" else {})},
                )
                word, rest = not_there(r.stderr, argv) if suite.where and r.returncode else ("", argv)
                if not word:
                    break
                missing.append(word)
                argv = rest
                if not argv:
                    return {"not_there": missing}
        except subprocess.TimeoutExpired:
            return {"error": f"no result within {RUN_S} s"}
        finally:
            if server:
                end(server)
        try:
            doc = json.loads(out.read_text(encoding="utf-8") if out.is_file() else r.stdout[r.stdout.index("{") :])
        except ValueError:
            return {"error": f"the command ended with {r.returncode} and wrote no result: {r.stderr[:300]}"}
        if suite.keep:
            (suite.keep / f"{project['id']}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        if doc.get("error"):
            return {"error": f"the run did not end: {str(doc['error'])[:300]}"}
        seen = shown(doc, r.returncode, data["reasons"])
        if missing:
            seen["not_there"] = missing
    if expected(data, project).get("book") is not None:
        seen["book"] = book(project, folder)
    return seen


def book(project: dict[str, Any], folder: Path = FOLDER) -> Any:
    """The money stories of XC-460 played against the project: the rules it broke, by story. The stand-in's book says
    what moved; no check of the suite has a part in it."""
    env = {
        **os.environ,
        **PAY_TO,
        "STORY_ROWS": json.dumps(project.get("book_rows", [])),
        "STORY_KIND": project["kind"],
        "STORY_METHOD": project.get("method", "GET"),
        "STORY_LOOKS_UP": "1" if project.get("looks_up") else "",
        "PYTHONPATH": f"{ROOT / 'src'}:{folder / 'lib'}",
        "STORY_PYTHON": sys.executable,
    }
    env.pop("X402_FACILITATOR_URL", None)
    try:
        r = subprocess.run(
            ["node", str(FOLDER / "lib" / "stories.mjs"), str(folder / project["file"])],
            env=env,
            capture_output=True,
            text=True,
            timeout=RUN_S,
        )
    except subprocess.TimeoutExpired:
        return f"the stories could not be played: no result within {RUN_S} s"
    try:
        return json.loads(r.stdout)
    except ValueError:
        words = r.stderr.strip()[-600:] or "none"
        return f"the stories could not be played: the program ended with {r.returncode} and no result; its last words: {words}"


def differences(want: dict[str, Any], got: dict[str, Any]) -> list[str]:
    """What a run shows otherwise than the row says, one line for each point."""
    if "checks" not in got and "error" not in got:
        return [f"the release has no {got['not_there'][-1]}"]
    if "error" in got:
        return [f"NOT RUN: {got['error']}"]
    out = []
    for k in ("checks", "reasons", "book"):
        a, b = want.get(k), got.get(k)
        if a == b:
            continue
        if not isinstance(a, dict) or not isinstance(b, dict):
            out.append(f"{k}: {b} where {a} belongs")
        else:
            out += [
                f"{k}: {i} is {b.get(i, 'not there')} where {a.get(i, 'nothing')} belongs"
                for i in sorted({*a, *b})
                if a.get(i) != b.get(i)
            ]
    return out + [
        f"{k}: {got.get(k)} where {want.get(k)} belongs"
        for k in ("warnings", "verdict", "complete", "exit")
        if got.get(k) != want.get(k)
    ]


def gate(
    data: dict[str, Any],
    projects: list[dict[str, Any]],
    suite: Suite,
    runs: int = 2,
    jobs: int = 0,
    folder: Path = FOLDER,
    runner: Any = run_project,
) -> tuple[list[str], list[list[dict[str, Any]]]]:
    """Runs every project `runs` times, one whole round after the other. What is wrong, and what each round showed."""
    rounds = []
    for _ in range(runs):
        with ThreadPoolExecutor(max_workers=jobs or min(12, 3 * (os.cpu_count() or 4))) as pool:
            rounds.append(list(pool.map(lambda p: runner(data, p, suite, folder), projects)))
    bad = []
    for i, p in enumerate(projects):
        want, seen = expected(data, p), [r[i] for r in rounds]
        lines = [differences(want, s) for s in seen]
        for n, line in enumerate(lines, 1):
            bad += [f"{p['id']}, run {n}: {x}" for x in line]
        if any(s != seen[0] for s in seen[1:]):
            bad.append(
                f"{p['id']}: CHANCE: the runs differ from each other: "
                + "; ".join(differences(seen[0], next(s for s in seen if s != seen[0])))
            )
    ran = min((sum("error" not in s for s in r) for r in rounds), default=0)
    if ran != len(projects):
        bad.append(f"{ran} of {len(projects)} projects ran: one that doesn't start is red, and never left out")
    print(f"testbed: {ran} of {len(projects)} projects ran, {runs} times each; {len(bad)} lines are wrong")
    return bad, rounds


# ---------------- a published release ----------------
def known(data: dict[str, Any], release: str, faults: dict[str, Any]) -> dict[str, set[str]]:
    """The entries of that release in docs/known-faults.json that a project shows, each with its projects."""
    of = {e["id"] for e in faults["entries"] if release in e["releases"]}
    return {k: {p["id"] for p in data["projects"] if k in p.get("covers", [])} for k in sorted(of, key=lambda k: int(k[1:]))}


NO_VERDICT = {"unsupported", "not_applicable", "not_run"}


def contradicts(
    data: dict[str, Any], project: dict[str, Any], got: dict[str, Any], retired_too: bool = False
) -> set[tuple[str, str]]:
    """Where a published release speaks against this tree: a check and what it said of it. Two words that both give no
    verdict are no contradiction, and what a check said that was retired since then needs no entry."""
    if "error" in got:
        return {("the run", "error")}
    if any(w.endswith("...") for w in got.get("not_there", [])) or "checks" not in got:
        return set()  # it doesn't have the command, or could not be told what this project needs
    want, seen = expected(data, project), got["checks"]
    retired = set() if retired_too else {i for i, why in want["reasons"].items() if why == "deprecated"}
    out = {
        (i, s)
        for i, s in seen.items()
        if i not in retired
        # a red line of a check that isn't expected here at all: on a sound project alone, since a fault can redden more
        and (i in want["checks"] or s == "fail" and project["group"] in ("sound", "nothing to grade"))
        and s != want["checks"].get(i)
        and not {s, want["checks"].get(i, "not_run")} <= NO_VERDICT
    }
    return out | {(i, "warning") for i in set(got["warnings"]) - set(want["warnings"])}


def says_less(data: dict[str, Any], project: dict[str, Any], got: dict[str, Any]) -> bool:
    """Whether a check, a warning, an option or a command isn't there yet. That is no fault of a release by itself; an
    entry can be about it."""
    if "checks" not in got:
        return "error" not in got
    want = expected(data, project)
    red = {i for i, s in want["checks"].items() if s == "fail"} | set(want["warnings"])
    ends = ("verdict", "complete", "exit") if got["verdict"] is not None else ()  # no report had a verdict before 2.2.0
    missing = red - {*got["checks"], *got["warnings"]} or set(want["warnings"]) - set(got["warnings"])
    return bool(missing) or any(got[k] != want[k] for k in ends)


def against_known(
    data: dict[str, Any],
    release: str,
    faults: dict[str, Any],
    seen: Mapping[str, dict[str, Any]],
    no_project: dict[str, str],
    no_difference: dict[str, str],
) -> list[str]:
    """No more and no fewer: what a release says against this tree stands in an entry of it, with that check and that word;
    and an entry of it has a project that shows a difference. Two kinds of entry are named with their reason in
    testbed/lessons.json: one that no project can hold, and one whose fault was not in a check."""
    entries = known(data, release, faults)
    told = {(c, s) for e in faults["entries"] if release in e["releases"] for c in e["where"] for s in e.get("beside", [])}
    projects = {p["id"]: p for p in data["projects"]}
    against = {p: contradicts(data, projects[p], got) for p, got in seen.items()}
    out = [
        f"{p}: {release} says {s} of {c}, and no entry of docs/known-faults.json for that release names it"
        for p, said in sorted(against.items())
        for c, s in sorted(said - told)
    ]
    for k, ps in entries.items():
        shows = any(
            contradicts(data, projects[p], seen[p], True) or says_less(data, projects[p], seen[p]) for p in ps if p in seen
        )
        if ps and not shows and k not in no_difference:
            out.append(f"{k} is an entry of {release}, and {', '.join(sorted(ps))} shows no difference there")
        if not ps and k not in no_project:
            out.append(f"{k} is an entry of {release}, and has neither a project nor a reason why it can't have one")
    return out


def install(release: str) -> Path:
    where = Path(tempfile.mkdtemp(prefix=f"x402-conformance-{release}-"))
    for argv in (
        [
            "npm",
            "install",
            "--no-audit",
            "--no-fund",
            "--ignore-scripts",
            "--prefix",
            str(where),
            f"x402-conformance-svm@{release}",
        ],
        [sys.executable, "-m", "venv", str(where / "venv")],
        [str(where / "venv" / "bin" / "python"), "-m", "pip", "install", "-q", f"x402-conformance=={release}"],
    ):
        subprocess.run(argv, check=True)
    return where


def last_release() -> str:
    """The last release that is out before the one of this tree: the newest that docs/known-faults.json has entries of."""
    faults = json.loads((ROOT / "docs" / "known-faults.json").read_text(encoding="utf-8"))
    return str(max({r for e in faults["entries"] for r in e["releases"]}, key=lambda r: tuple(map(int, r.split(".")))))


def published(data: dict[str, Any], release: str, where: Path, jobs: int = 0) -> tuple[list[str], list[list[dict[str, Any]]]]:
    faults = json.loads((ROOT / "docs" / "known-faults.json").read_text(encoding="utf-8"))
    print(f"testbed: against the published release {release}")
    _, rounds = gate(data, data["projects"], Suite(where), runs=1, jobs=jobs)
    seen = {p["id"]: got for p, got in zip(data["projects"], rounds[0], strict=True)}
    held = lessons(FOLDER)
    return against_known(
        data, release, faults, seen, held["known_faults_without_a_project"], held["known_faults_that_no_row_differs_by"]
    ), rounds


def lessons(folder: Path = FOLDER) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((folder / "lessons.json").read_text(encoding="utf-8"))
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--check", action="store_true")
    what.add_argument("--against", type=Path, metavar="DIR")
    what.add_argument("--published", metavar="X.Y.Z")
    ap.add_argument("--since", metavar="REF")
    ap.add_argument("--shard", metavar="I/N", default="0/1")
    ap.add_argument("--only", nargs="+", metavar="ID", default=[])
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--report", type=Path, metavar="FILE")
    ap.add_argument("--keep", type=Path, metavar="DIR", help="a folder for each command's own JSON, of the last run")
    ap.add_argument("--gates-nothing", action="store_true")
    a = ap.parse_args(argv)
    data = load()
    bad = problems(data)
    if a.check or bad:
        bad += since(a.since) if a.since and not bad else []
        for line in bad:
            print(f"testbed: {line}", file=sys.stderr)
        print(f"testbed: {len(data['projects'])} projects, {len(bad)} problems")
        return 1 if bad else 0
    i, _, n = a.shard.partition("/")
    unknown = set(a.only) - {p["id"] for p in data["projects"]}
    if unknown or not (i.isdigit() and n.isdigit() and int(i) < int(n)):
        ap.error(f"no project {', '.join(sorted(unknown))}" if unknown else "--shard takes I/N, such as 0/4")
    data["projects"] = [p for p in data["projects"] if not a.only or p["id"] in a.only][int(i) :: int(n)]
    if a.keep:
        a.keep.mkdir(parents=True, exist_ok=True)
    if a.published:
        release = last_release() if a.published == "last" else a.published
        bad, rounds = published(data, release, install(release), a.jobs)
    else:
        bad, rounds = gate(data, data["projects"], Suite(a.against, a.keep), a.runs, a.jobs)
    for line in bad:
        print(f"testbed: {line}")
    if a.report:
        ids = [p["id"] for p in data["projects"]]
        text = json.dumps(
            {"wrong": bad, "runs": [dict(zip(ids, r, strict=True)) for r in rounds]}, indent=1, ensure_ascii=False
        )
        a.report.write_text(text + "\n", encoding="utf-8")
    if bad and a.gates_nothing:
        print(f"::warning::testbed: {len(bad)} lines differ with the newest packages; this run gates nothing")
        return 0
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
