#!/usr/bin/env python3
"""XC-388: one case in the corpus for every check, made from our own faulty builds, and the replay of every case.

    python3 tools/corpus_build.py --write [ID ...]   run each check against the faulty build the mutation matrix names for it
                                                     and write corpus/cases/own/<id>.json and the counts on the front pages;
                                                     needs the built suite (cd ts && npm ci && npm run build)
    python3 tools/corpus_build.py --check            exit 1 when a check has no case, a case has no check, or a case or a count
                                                     is not what this tool writes; runs nothing
    python3 tools/corpus_build.py --replay           run every case again, old and new: the check it names must still fail on
                                                     its faulty build and pass on its control
    python3 tools/corpus_build.py --words            write the words and the members' names that a shared case may hold into
                                                     both ports (XC-445); --check holds them too

A case says what was expected (the check's title), what was seen (the failing result, anonymised), where its fix stands and
that it comes from a faulty build of ours. What was seen, the tool's version and the stack are a record of one run: --check
holds every other member to this tree, and --replay shows that the failure is still there. Cases that somebody shared are
files of corpus/cases/ itself; tools/corpus_admit.py holds both kinds to one rule.
"""
from __future__ import annotations

import argparse
import ast
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for entry in (ROOT, ROOT / "src", ROOT / "tools"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))
OWN = "corpus/cases/own"
SOURCE = "own faulty build"
RECORDED = ("tool_version", "stack", "results")   # of one run; every other member is worked out from the tree
SIDE_BY_SIDE = 4   # test files of the replay at once
Json = dict[str, Any]
# The faulty build of a case, and its control, by the corpus's own names (corpus/TEMPLATE.md): fault:, guard:, py:, ts:
KINDS = {"P": "resource-402", "S": "facilitator-supported", "F": "self-test", "D": "discovery", "G": "agent", "C": "client"}
BEGIN, END = "<!-- corpus count, by tools/corpus_build.py -->", "<!-- /corpus count -->"


def catalogue() -> dict[str, Json]:
    return {c["id"]: c for c in json.loads((ROOT / "agent/catalog.json").read_text(encoding="utf-8"))["checks"]}


def faulty_builds() -> dict[str, str]:
    """For each check the first faulty build the mutation matrix proves it on."""
    checks = json.loads((ROOT / "docs/site/mutation-matrix.json").read_text(encoding="utf-8"))["checks"]
    return {cid: next(f["ref"] for f in c["faults"] if f["caught"]) for cid, c in checks.items() if c["caught"]}


def expected_members(cid: str, check: Json, ref: str) -> Json:
    """Every member of a case but the recorded ones."""
    return {
        "schema": "x402-conformance.case/1",
        "source": SOURCE,
        "via": "corpus-build",
        "kind": KINDS.get(cid[0], "resource-server"),
        "target": "loopback",
        "expected": check["title"],
        "fix": f"docs/FIXES.md#{cid.lower()}",
        "failed_ids": [cid],
        "regression": {"control": check["controls"][0], "faulty": ref, "expect_failed": [cid]},
    }


# ---------------- what a shared case may hold: the suite's own words and members (XC-445) ----------------

WORD_FILES = {"src/x402conf/cli.py": "#", "ts/src/corpus.ts": "//"}
TOKEN = re.compile(r"(?:/[A-Za-z0-9_'.%~-]+){2,}|[A-Za-z0-9_'-]+(?:[.@][A-Za-z0-9_'-]+)+|[A-Za-z0-9_'-]+")   # _WORD in cli.py
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}", re.A)
# Files whose texts are for a person at a terminal, or a table of something else: none of them reaches a result.
NOT_RESULTS = ("cli", "catalog", "ci-file", "index", "corpus", "report", "upstream", "monitor", "stamp")
TS_TEXT = re.compile(r'"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`')


def own_words() -> tuple[list[str], list[str]]:
    """Every word of the texts that the checks write into a result, and every name they give to a member of one."""
    texts: list[str] = [f"{i} {c['title']} {c['basis']}" for i, c in catalogue().items()]
    names: set[str] = set()
    for path in sorted((ROOT / "src/x402conf").glob("*.py")):
        if path.stem in ("cli", "__init__", "__main__", "catalogue_hash", "source_commit", "ci_file", "signed_report"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                texts.append(node.value)
            elif isinstance(node, ast.Dict):
                names |= {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            elif isinstance(node, ast.keyword) and node.arg:
                names.add(node.arg)
    for path in sorted((ROOT / "ts/src").glob("*.ts")):
        if path.stem in NOT_RESULTS:
            continue
        code = re.sub(r"(?m)^\s*(?://|\*|/\*).*$", "", path.read_text(encoding="utf-8"))
        texts += [re.sub(r"\$\{[^}]*\}", " ", a or b) for a, b in TS_TEXT.findall(code)]
        names |= set(re.findall(r"(?<=[{,(\s])([A-Za-z_]\w*)\??(?=:\s)", code))
        names |= set(re.findall(r'"([A-Za-z][\w-]*)":\s', code)) | set(re.findall(r"\.([a-z]\w*)\s*=\s", code))
        for group in re.findall(r"[{,]\s*((?:\w+\s*,\s*)*\w+)\s*(?=[,}])", code):
            names |= set(re.findall(r"[A-Za-z_]\w*", group))
    # a name with an underscore, such as settle_timeout, is a case or a member of ours, and never a word of a sentence
    snake = {t for text in texts for t in [text.strip()] if re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", t) and len(t) <= 32}
    names |= snake
    words = snake | {t.strip("'-") for text in texts if " " in text.strip() for t in TOKEN.findall(text)}
    words |= {"word", "quoted", "number", "url"}   # what the rule itself puts in place of a word
    return (sorted(w for w in words if w and w[0] != "_" and not w.isdigit() and len(w) <= 32
                    and not re.fullmatch(r"0x[0-9a-f]+|[0-9a-f]{12,}", w.lower())),
            sorted(n for n in names if NAME.fullmatch(n)))


def words_block(comment: str) -> str:
    words, names = own_words()
    out = [f"{comment} XC-445, written by tools/corpus_build.py --words: the words and members' names of the suite's results"]
    for name, values in (("_WORDS", words), ("_MEMBERS", names)):
        lines = textwrap.wrap(" ".join(values), 118, break_on_hyphens=False, break_long_words=False)
        if comment == "#":
            out += [f'{name} = frozenset("""', *(f"    {x}" for x in lines), '""".split())']
        else:
            out += [f"const {name[1:]} = new Set(`", *(f"  {x}" for x in lines), "`.trim().split(/\\s+/));"]
    return "\n".join([*out, f"{comment} XC-445 end"])


def words(write_them: bool) -> list[str]:
    problems = []
    for rel, comment in WORD_FILES.items():
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        last = f"{comment} XC-445 end"
        start, end = text.index(f"{comment} XC-445, written by"), text.index(last) + len(last)
        new = text[:start] + words_block(comment) + text[end:]
        if new != text:
            if write_them:
                path.write_text(new, encoding="utf-8")
            else:
                problems.append(f"corpus_build: the words in {rel} are not this tree's: python3 tools/corpus_build.py --words")
    return problems


# ---------------- running a build and looking at what the checks said ----------------

class _Recorded:
    """While it stands, every failing result that x402conf's checks make is kept."""

    def __enter__(self) -> list[Json]:
        self.found: list[Json] = []
        self.harness = importlib.import_module("x402conf.harness")
        modules = [importlib.import_module(f"x402conf.{m}") for m in ("harness", "unpaid_facilitator")]
        self.undo = [(m, "result", m.result) for m in modules]
        self.undo.append((self.harness, "f16_rejects_unregistered", self.harness.f16_rejects_unregistered))
        real, f16 = self.harness.result, self.harness.f16_rejects_unregistered

        def result(check: str, ok: bool, detail: Any, severity: str = "error") -> Any:
            r = real(check, ok, detail, severity)
            if not ok:
                self.found.append(r)
            return r

        def rejects(*a: Any, **k: Any) -> Any:   # F16's own function answers (held, what was got), not a result
            ok, got = f16(*a, **k)
            result("F16", ok, got)
            return ok, got

        for m in modules:
            m.result = result
        self.harness.f16_rejects_unregistered = rejects
        # a check that only a command of its own process makes (F43 to F49): its results are in the JSON that the command prints
        self.undo.append((subprocess, "run", subprocess.run))
        run = subprocess.run

        def ran(argv: Any, *a: Any, **k: Any) -> Any:
            r = run(argv, *a, **k)
            if isinstance(argv, list) and argv[1:4] == ["-m", "x402conf", "facilitator"] and isinstance(r.stdout, str):
                try:
                    said = json.loads(r.stdout)
                except ValueError:
                    return r
                self.found += [c for c in said.get("results", []) if c.get("status") == "fail"]
            return r

        subprocess.run = ran   # type: ignore[assignment]
        return self.found

    def __exit__(self, *exc: Any) -> None:
        for module, name, value in self.undo:
            setattr(module, name, value)


def run_python(ref: str) -> tuple[bool, list[Json]]:
    """One Python build: whether it ran as it should, and the results that did not pass."""
    kind, _, name = ref.partition(":")
    with _Recorded() as found:
        harness, mock = importlib.import_module("x402conf.harness"), importlib.import_module("x402conf.mock")
        if kind == "reference":
            harness.check_safety(mock.Reference(), mock.vectors())
        elif kind == "fault" and name in mock.FAULTS:
            harness.check_safety(mock.FAULTS[name](), mock.vectors())
        elif kind == "guard" and name in harness.GUARD_FAULTS:
            harness.check_safety(mock.Reference(), mock.vectors(), guard=harness.GUARD_FAULTS[name])
        elif kind == "py":
            outcome = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(
                unittest.TestLoader().loadTestsFromName(name))
            return outcome.testsRun == 1 and outcome.wasSuccessful() and not outcome.skipped, list(found)
        else:
            return False, []
        return True, list(found)


def ts_file(title: str) -> str | None:
    """The TypeScript test file that holds a test of this title, as tools/mutation_matrix.py finds it."""
    for path in sorted((ROOT / "ts/test").glob("*.test.ts")):
        if title in path.read_text(encoding="utf-8"):
            return path.name.removesuffix(".ts")
    return None


def pattern(title: str) -> str:
    """A title of a test as node's name pattern. The catalogue may name the first part of a title that ends in a network."""
    return "^" + re.sub(r"([\\^$.*+?()[\]{}|/])", r"\\\1", title)


def run_ts(file: str, titles: list[str]) -> tuple[set[str], list[Json], str]:
    """The named tests of one built file: the titles that ran and passed, the results that did not pass, and the output."""
    built = ROOT / "ts" / "dist" / "test" / f"{file}.js"
    if not built.is_file():
        raise SystemExit(f"corpus_build: {built.relative_to(ROOT)} is not built: cd ts && npm ci && npm run build")
    with tempfile.TemporaryDirectory(prefix="corpus-") as tmp:
        record = Path(tmp) / "results.jsonl"
        record.touch()
        env = {**os.environ, "X402C_RECORD": str(record)}
        r = subprocess.run(["node", "--import", (ROOT / "corpus/record/record.mjs").as_uri(), "--test", "--test-reporter=tap",
                            *[f"--test-name-pattern={pattern(t)}" for t in titles], str(built)],
                           cwd=ROOT / "ts", env=env, capture_output=True, text=True, timeout=600)
        found = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    named = re.findall(r"^\s*(not ok|ok) \d+ - (.*?)(?: # (SKIP|TODO).*)?$", r.stdout.replace("\\#", "#"), re.M)
    good = {name for state, name, aside in named if state == "ok" and not aside}
    bad = {name for state, name, _ in named if state == "not ok"}
    held = {t for t in titles if any(n.startswith(t) for n in good) and not any(n.startswith(t) for n in bad)}
    return held, found, r.stdout + r.stderr


def seen_by(title: str, found: list[Json]) -> list[Json]:
    """The results that came up in the test of this title, not in another one of the same file."""
    return [r for r in found if any(name.startswith(title) for name in r["tests"])]


def failing(cid: str, found: list[Json]) -> list[Json]:
    """The results of this check that did not pass: a failure first, then 'unsupported', which is what R11 answers for a server
    that never serves the paid route it is given. Neither is a pass, and a case says which it was."""
    mine = [r for r in found if r["check"].split(" ")[0] == cid and r.get("status", "fail") in ("fail", "unsupported")]
    return sorted(mine, key=lambda r: r.get("status", "fail") != "fail")


# ---------------- writing ----------------

def recorded(cid: str, seen: Json, language: str) -> Json:
    cli = importlib.import_module("x402conf.cli")
    stack = {"language": language}
    if language == "typescript":
        package = json.loads((ROOT / "ts/package.json").read_text(encoding="utf-8"))
        stack |= {"sdk": "@x402/core", "sdk_version": package["dependencies"]["@x402/core"]}
    detail = json.loads(json.dumps(cli.scrub(seen.get("detail")), default=str))
    return {"tool_version": importlib.import_module("x402conf").__version__, "stack": stack,
            "results": [{"id": cid, "check": catalogue()[cid]["title"], "status": seen.get("status", "fail"),
                         "severity": seen.get("severity", "error"), "detail": detail}]}


def write(only: list[str]) -> int:
    checks, builds = catalogue(), faulty_builds()
    wanted = {c: r for c, r in builds.items() if not only or c in only}
    seen: dict[str, tuple[Json, str]] = {}
    missing: list[str] = []
    for cid, ref in wanted.items():
        if ref.startswith("ts:"):
            title = ref[3:]
            file = ts_file(title)
            held, found, _ = run_ts(file, [title]) if file else (set(), [], "")
            mine = failing(cid, seen_by(title, found)) if held else []
        else:
            ran, found = run_python(ref)
            mine = failing(cid, found) if ran else []
        if mine:
            seen[cid] = (mine[0], "typescript" if ref.startswith("ts:") else "python")
        else:
            missing.append(f"{cid}: no failing result seen on {ref}")
    (ROOT / OWN).mkdir(parents=True, exist_ok=True)
    for cid, (result, language) in seen.items():
        case = {**expected_members(cid, checks[cid], wanted[cid]), **recorded(cid, result, language)}
        (ROOT / OWN / f"{cid}.json").write_text(json.dumps(case, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for path in (ROOT / OWN).glob("*.json"):
        if path.stem not in builds:
            path.unlink()
    write_counts()
    print("\n".join([*missing, f"corpus_build: wrote {len(seen)} of {len(wanted)} cases"]))
    return 1 if missing else 0


# ---------------- the counts: cases of our own builds and cases somebody shared are told apart ----------------

def counts(root: Path = ROOT) -> tuple[int, int]:
    """(cases from our own faulty builds, cases of any other source)."""
    sources = [json.loads(p.read_text(encoding="utf-8")).get("source") for p in (root / "corpus/cases").rglob("*.json")]
    return sum(s == SOURCE for s in sources), sum(s != SOURCE for s in sources)


def sentence(own: int, real: int) -> str:
    return (f"The corpus holds {own + real} recorded failures, each run again by CI: {own} from faulty builds of my own, "
            f"{real} from other people's stacks.")


def pages(root: Path = ROOT) -> dict[str, str]:
    """The two front pages with the sentence at its marked place."""
    said = sentence(*counts(root))
    out = {}
    for rel in ("README.md", "docs/site/index.html"):
        text = (root / rel).read_text(encoding="utf-8")
        if text.count(BEGIN) != 1 or text.count(END) != 1:
            raise SystemExit(f"corpus_build: {rel} has no one place for the corpus count")
        head, rest = text.split(BEGIN)
        out[rel] = f"{head}{BEGIN}{said}{END}{rest.split(END, 1)[1]}"
    return out


def write_counts(root: Path = ROOT) -> None:
    for rel, text in pages(root).items():
        (root / rel).write_text(text, encoding="utf-8")


def check() -> list[str]:
    checks, builds, problems = catalogue(), faulty_builds(), []
    here = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / OWN).glob("*.json")}
    problems += [f"{cid} has no case: python3 tools/corpus_build.py --write {cid}" for cid in sorted(set(builds) - set(here))]
    problems += [f"{OWN}/{cid}.json: the matrix proves no such check" for cid in sorted(set(here) - set(builds))]
    for cid in sorted(set(builds) & set(here)):
        want = expected_members(cid, checks[cid], builds[cid])
        have = {k: v for k, v in here[cid].items() if k not in RECORDED}
        wrong = sorted(k for k in set(want) | set(have) if want.get(k) != have.get(k))
        if wrong:
            problems.append(f"{OWN}/{cid}.json: {', '.join(wrong)} is not what this tool writes")
        if [r["id"] for r in here[cid].get("results", []) if r["status"] in ("fail", "unsupported")] != [cid]:
            problems.append(f"{OWN}/{cid}.json records no failure of {cid}")
    problems += [f"{rel}: the corpus count is stale" for rel, text in pages().items()
                 if (ROOT / rel).read_text(encoding="utf-8") != text]
    return problems


# ---------------- the replay ----------------

def all_cases(root: Path = ROOT) -> dict[str, Json]:
    return {p.relative_to(root / "corpus/cases").as_posix(): json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((root / "corpus/cases").rglob("*.json"))}


def replay(cases: dict[str, Json], part: str) -> list[str]:
    """part 'faulty': the checks each case names that no longer fail on its faulty build. part 'control': the cases whose
    control no longer passes them. Each by the case's name."""
    problems: list[str] = []
    by_file: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for name, case in cases.items():
        ref = case["regression"][part]
        if ref.startswith("ts:"):
            file = ts_file(ref[3:])
            if file is None:
                problems.append(f"{name}: there is no test titled {ref[3:]!r}")
            else:
                by_file[file][ref[3:]].append(name)
            continue
        ran, found = run_python(ref)
        if not ran:
            problems.append(f"{name}: {ref} did not run as it should")
            continue
        for cid in case["regression"]["expect_failed"]:
            # a Python test of a control passes when its check held, and may look at faulty answers on the way
            fails = bool(failing(cid, found)) and not (part == "control" and ref.startswith("py:"))
            if fails != (part == "faulty"):
                problems.append(f"{name}: {cid} {'no longer fails on' if part == 'faulty' else 'fails on'} {ref}")
    # Each file is a program of its own, with its own record and its own ports, as in the suite's own run: side by side, as
    # many as CI has cores. The Python builds are over by now: they change what this process's own checks and calls do.
    files = sorted(by_file.items())
    with ThreadPoolExecutor(max_workers=SIDE_BY_SIDE) as pool:
        ran = list(pool.map(lambda one: run_ts(one[0], sorted(one[1])), files))
    for (_, titles), (held, found, output) in zip(files, ran, strict=True):
        for title, names in titles.items():
            for name in names:
                if title not in held:
                    problems.append(f"{name}: the test {title!r} did not pass: {output[-300:]}")
                    continue
                if part == "faulty":
                    problems += [f"{name}: {cid} no longer fails on ts:{title}" for cid in
                                 cases[name]["regression"]["expect_failed"] if not failing(cid, seen_by(title, found))]
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--words", action="store_true")
    ap.add_argument("ids", nargs="*")
    a = ap.parse_args(argv)
    if a.words:
        words(True)
        return 0
    if a.write:
        return write(a.ids)
    if a.replay:
        cases = all_cases()
        problems = replay(cases, "faulty") + replay(cases, "control")
        print("\n".join(problems) or f"corpus_build: {len(cases)} cases replayed: each check still fails, each control passes")
        return 1 if problems else 0
    problems = check() + words(False)
    own, real = counts()
    print("\n".join(problems) or f"corpus_build: {own} own cases are current, {real} from other people's stacks")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
