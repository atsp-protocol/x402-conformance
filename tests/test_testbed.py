"""XC-489: testbed/, the test codebase: every project twice against testbed/expected.json, the ways the gate fails, the
source of every row, what the folder covers, and its jobs in CI. The projects are run by the built suite: cd ts && npm
ci && npm run build first."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
import testbed as T  # noqa: E402

DATA = T.load()
PROJECTS = {p["id"]: p for p in DATA["projects"]}
# A project of three lines for the gate's own tests: it prints the report that a command would have written.
SAYS = """import json, os, sys
sys.exit(3) if {starts} else None
status = {status}
result = {{"check": "R0 a check", "pass": status == "pass", "status": status}}
print(json.dumps({{"results": [result], "verdict": status, "complete": True}}))
sys.exit(0 if status == "pass" else 1)
"""


def planted(folder: Path, status: str = '"pass"', starts: str = "False") -> dict[str, Any]:
    """A folder with two projects: one that is as its row says, and one that says `status`."""
    (folder / "good.py").write_text(SAYS.format(status='"pass"', starts="False"), encoding="utf-8")
    (folder / "other.py").write_text(SAYS.format(status=status, starts=starts), encoding="utf-8")
    sound = {"checks": {"R0": "pass"}, "reasons": {}, "warnings": [], "verdict": "pass", "complete": True, "exit": 0}
    row = {
        "group": "sound",
        "kind": "k",
        "language": "Python",
        "shows": "one check",
        "expect": {},
        "since": "2.2.0",
        "source": {"from": ["the specification"], "says": "It prints a pass and nothing else.", "red": {}},
    }
    return {
        "schema": T.SCHEMA,
        "reasons": {},
        "kinds": {"k": {"command": ["python3", "FILE"], "sound": sound}},
        "projects": [{"id": "good", "file": "good.py", **row}, {"id": "other", "file": "other.py", **copy.deepcopy(row)}],
    }


def gate(data: dict[str, Any], folder: Path, runs: int = 2) -> tuple[list[str], str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        bad, _ = T.gate(data, data["projects"], T.Suite(), runs, 2, folder)
    return bad, out.getvalue()


def workflow(name: str) -> dict[str, Any]:
    d: dict[Any, Any] = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    return {("on" if k is True else k): v for k, v in d.items()}


class Gate(unittest.TestCase):
    def test_every_project_shows_what_is_expected_twice_and_both_runs_agree(self) -> None:
        self.assertTrue((ROOT / "ts" / "dist" / "src" / "cli.js").is_file(), "build it first: cd ts && npm ci && npm run build")
        self.assertEqual(T.problems(DATA), [])
        bad, rounds = T.gate(DATA, DATA["projects"], T.Suite(), runs=2)
        self.assertEqual(bad, [], "\n" + "\n".join(bad))
        self.assertEqual([len(r) for r in rounds], [len(PROJECTS)] * 2)

    def test_two_runs_that_differ_are_red_and_named_as_chance(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            folder, mark = Path(d), Path(d) / "ran-before"
            bad, _ = gate(
                planted(folder, f'"fail" if os.path.exists({str(mark)!r}) else (open({str(mark)!r}, "w").close() or "pass")'),
                folder,
            )
        chance = [b for b in bad if "CHANCE" in b]
        self.assertEqual(len(chance), 1, bad)
        self.assertTrue(
            chance[0].startswith("other: CHANCE: the runs differ from each other: checks: R0 is fail where pass belongs"),
            chance,
        )
        self.assertTrue(any(b.startswith("other, run 2: ") for b in bad) and not any("run 1" in b for b in bad), bad)

    def test_one_flipped_row_is_red(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            data = planted(folder)
            self.assertEqual(gate(data, folder)[0], [], "as it stands it is green")
            data["projects"][1]["expect"] = {"checks": {"R0": "fail"}}
            self.assertEqual(gate(data, folder, 1)[0], ["other, run 1: checks: R0 is pass where fail belongs"])
        # and in every row of the real file each single point counts
        for p in DATA["projects"]:
            want = T.expected(DATA, p)
            self.assertEqual(T.differences(want, copy.deepcopy(want)), [], p["id"])
            for i, status in want["checks"].items():
                got = copy.deepcopy(want)
                got["checks"][i] = "fail" if status != "fail" else "pass"
                self.assertEqual(len(T.differences(want, got)), 1, f"{p['id']} {i}")
            for k, v in (
                ("warnings", ["Z9"]),
                ("verdict", "other"),
                ("complete", "other"),
                ("exit", 9),
                ("book", {"a story": ["1"]}),
            ):
                self.assertTrue(T.differences(want, {**want, k: v}), f"{p['id']} {k}")

    def test_a_project_that_does_not_start_is_red_and_not_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            bad, said = gate(planted(Path(d), starts="True"), Path(d))
        self.assertTrue(any(b.startswith("other, run 1: NOT RUN: ") for b in bad), bad)
        self.assertIn("1 of 2 projects ran: one that doesn't start is red, and never left out", bad)
        self.assertIn("testbed: 1 of 2 projects ran", said)

    def test_the_number_that_ran_is_the_lists(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            bad, said = gate(planted(Path(d)), Path(d))
        self.assertEqual(bad, [])
        self.assertIn("testbed: 2 of 2 projects ran, 2 times each", said)
        # the shards of CI hold the whole list, each project once
        shards = workflow("testbed.yml")["jobs"]["gate"]["strategy"]["matrix"]["shard"]
        self.assertEqual(sorted(x for i in shards for x in list(PROJECTS)[i :: len(shards)]), sorted(PROJECTS))
        self.assertEqual(shards, list(range(len(shards))))

    def test_ci_runs_it_twice_inside_its_limit(self) -> None:
        w = workflow("testbed.yml")
        job = w["jobs"]["gate"]
        runs = [s.get("run", "") for s in job["steps"]]
        self.assertIn(
            f"python3 tools/testbed.py --runs 2 --shard ${{{{ matrix.shard }}}}/{len(job['strategy']['matrix']['shard'])}", runs
        )
        self.assertTrue(any("--check --since" in r for r in runs), "no check and its rows change together")
        self.assertLessEqual(job["timeout-minutes"], 20)
        self.assertNotIn("continue-on-error", json.dumps(job))
        self.assertEqual(job["if"], "github.event_name != 'schedule'")
        self.assertIn("release", w["on"])
        paths = w["on"]["pull_request"]["paths"]
        for touched in ("src/x402conf/**", "ts/src/**", "docs/FIXES.md", "testbed/**", "ts/example/**"):
            self.assertIn(touched, paths, "a check, a command, a fix text or a shop")
        for f in (
            "src/x402conf/harness.py",
            "ts/src/probe.ts",
            "ts/mcp/src/tools.ts",
        ):  # what counts as a check's code starts the gate
            self.assertRegex(f, T.CHECK_CODE)
            self.assertTrue([x for x in paths if x.endswith("/**") and f.startswith(x[:-2])], f)

    def test_the_run_with_the_newest_packages_gates_nothing(self) -> None:
        w = workflow("testbed.yml")
        job = w["jobs"]["newest-packages"]
        text = json.dumps(job)
        self.assertTrue(w["on"]["schedule"])
        self.assertIn("@x402/core@latest", text)
        self.assertIn("--gates-nothing", text)
        self.assertIs(job["continue-on-error"], True)
        self.assertNotIn("pull_request", job["if"])
        self.assertFalse([n for n, j in w["jobs"].items() if "newest-packages" in json.dumps(j.get("needs", ""))])
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            data = planted(Path(d), '"fail"')
            old = T.load, T.gate
            try:
                T.load = lambda *_: data  # type: ignore[assignment]
                T.gate = lambda *_a, **_k: (["other, run 1: a line"], [[{}, {}]])  # type: ignore[assignment]
                (T.FOLDER, folder) = (Path(d), T.FOLDER)
                with unittest.mock.patch.object(T, "problems", lambda *_: []):
                    codes = T.main(["--gates-nothing"]), T.main([])
            finally:
                T.load, T.gate = old
                T.FOLDER = folder
        self.assertEqual(codes, (0, 1))
        self.assertIn("other, run 1: a line", out.getvalue(), "what differs is told")


class Source(unittest.TestCase):
    def test_a_row_whose_only_source_is_the_suite_is_refused(self) -> None:
        self.assertEqual(T.problems(DATA), [])
        for source in ("a run of the suite", [], None):
            data = copy.deepcopy(DATA)
            data["projects"][0]["source"]["from"] = source
            self.assertTrue(any("its only source is a run of the suite" in p for p in T.problems(data)), source)
        for p in DATA["projects"]:  # every red line has its reason, and a reason without a red line is refused
            data = copy.deepcopy(DATA)
            row = next(x for x in data["projects"] if x["id"] == p["id"])
            row["source"]["red"] = {"R99": "a reason for nothing"}
            self.assertTrue(any("its source gives the reason for ['R99']" in x for x in T.problems(data)), p["id"])
            if p["group"] == "faulty":
                self.assertIn("the planted fault", p["source"]["from"])
            if p["group"] == "sound" and p["kind"] == "seller":
                self.assertTrue({"the stand-in's book", "the specification"} & set(p["source"]["from"]), p["id"])

    def test_a_check_and_its_rows_do_not_change_together_without_a_reason(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            old = planted(Path(d))
        new = copy.deepcopy(old)
        new["projects"][1]["expect"] = {"checks": {"R0": "fail"}}
        code, tasks = (
            ["ts/src/probe.ts"],
            {"XC-1": "Stricter: R0 fails such a shop.", "XC-2": "R0 is another check now.", "XC-3": "A page."},
        )
        self.assertEqual(T.together(old, old, code, tasks), [], "a check alone may change")
        self.assertEqual(T.together(old, new, ["testbed/expected.json"], tasks), [], "a row alone may change: review reads it")
        for file in ("ts/src/probe.ts", "src/x402conf/harness.py"):
            self.assertTrue(
                T.together(old, new, [file], tasks)[0].startswith("other: a check's code and this row changed together"), file
            )

        def said(**changed: str) -> list[str]:
            new["projects"][1]["changed"] = changed
            return T.together(old, new, code, tasks)

        self.assertEqual(said(why="it is stricter", task="XC-1"), [])
        self.assertEqual(said(why="it is another", task="XC-2"), [])
        self.assertEqual(said(why="it is another", task="XC-9"), ["other: XC-9 is no task of proofline.json"])
        self.assertEqual(said(why="it is another", task="XC-3"), ["other: the text of XC-3 doesn't say that R0 changes"])
        self.assertTrue(said(task="XC-1"), "a task without a word is no reason")
        # a word that was there before is no reason for today's change, and what a kind shows counts for each of its rows
        old["projects"][1]["changed"] = new["projects"][1]["changed"] = {"why": "it is stricter", "task": "XC-1"}
        self.assertEqual(len(T.together(old, new, code, tasks)), 1)
        # a row that is taken away, or has another name now, hides the change as well
        self.assertEqual(
            T.together(old, {**old, "projects": old["projects"][:1]}, code, tasks),
            ["other: a check's code changed and this row is gone: a row is taken away in a pull request of its own"],
        )
        kind = copy.deepcopy(old)
        kind["kinds"]["k"]["sound"]["checks"]["R0"] = "not_applicable"
        self.assertEqual(len(T.together(old, kind, code, tasks)), 2)


# What the task names one by one: each fault that a check of ours once missed or that a walk found, with its project.
ONCE_MISSED = {
    "serving on 'duplicate'": "serves-on-duplicate",
    "one transfer for two payments": "one-transfer-for-two",
    "one payment in another spelling": "another-spelling",
    "an old payment sent again late": "serves-an-old-payment",
    "a buyer who comes back late": "buyer-comes-back-late",
    "a new offer after a lost answer": "offers-anew-after-a-lost-answer",
    "a new offer after a restart": "forgets-at-a-restart",
    "POST alone answered 404": "post-alone-says-404",
    "POST alone answered 200": "post-alone-says-200",
    "the zero address": "paid-at-the-zero-address",
    "the race of copies": "race-of-copies",
    "a run with nothing to grade": "main-network-alone",
    "a buyer just over its limit": "buyer-a-little-over-its-limit",
    "a price a little too low": "payment-service-a-little-too-low",
    "a paid tool that never answers": "paid-tool-never-answers",
    "a payment service that ends on an empty payment": "payment-service-ends-on-an-empty-payment",
    **{f"the fix text of {i}": f"old-fix-text-{i.lower()}" for i in ("R3", "R9", "R12", "R20d", "R27", "X2")},
}


class Cover(unittest.TestCase):
    def test_each_false_alarm_and_known_fault_names_a_project(self) -> None:
        covers = {c for p in DATA["projects"] for c in p.get("covers", [])}
        held = T.lessons()
        entries = json.loads((ROOT / "docs" / "known-faults.json").read_text(encoding="utf-8"))["entries"]
        ids = {e["id"] for e in entries}
        without = held["known_faults_without_a_project"]
        self.assertEqual(ids - covers - set(without), set(), "an entry without a project")
        self.assertEqual({c for c in covers if c[0] == "K"} - ids, set(), "a project for an entry that is not there")
        self.assertEqual(set(without) & covers, set())
        self.assertLessEqual({*without, *held["known_faults_that_no_row_differs_by"]}, ids)
        self.assertTrue(all(len(why) > 40 for why in without.values()))
        alarms = [e for e in entries if e["kind"] == "false alarm"]
        self.assertFalse([e["id"] for e in alarms if e["id"] in without], "a false alarm always has a sound project")
        for e in alarms:
            groups = {p["group"] for p in DATA["projects"] if e["id"] in p.get("covers", [])}
            self.assertTrue(groups & {"sound", "nothing to grade"}, e["id"])
        # XC-485's own list has no ids: an entry is its task and its checks
        file = ROOT / "docs" / "false-alarms.json"
        self.assertTrue(file.is_file(), "docs/false-alarms.json is not there (XC-485)")
        named = {f"{e['task']}:{','.join(e['checks'])}" for e in json.loads(file.read_text(encoding="utf-8"))["entries"]}
        self.assertEqual({c for c in covers if c.startswith("XC-")}, named)
        sound = {c for p in DATA["projects"] if p["group"] in ("sound", "nothing to grade") for c in p.get("covers", [])}
        self.assertLessEqual(named, sound)

    def test_each_fault_we_once_missed_has_its_project_and_its_red_checks(self) -> None:
        for fault, name in ONCE_MISSED.items():
            p = PROJECTS[name]
            red = T.failed(DATA, p)
            if p["group"] == "faulty":
                self.assertTrue(red, fault)
                self.assertEqual(set(p["source"]["red"]), red, fault)
                self.assertRegex(
                    (T.FOLDER / p["file"]).read_text(encoding="utf-8").split("\n")[0], "ONE FAULT|THE FIX TEXT OF", fault
                )
            else:
                want = T.expected(DATA, p)
                self.assertTrue(p["group"] == "nothing to grade" and (want["verdict"] != "pass" or not want["complete"]), fault)
            self.assertRegex(p["since"], r"^\d+\.\d+\.\d+$")
        for i in ("r3", "r9", "r12", "r20d", "r27", "x2"):
            self.assertIn("book", T.failed(DATA, PROJECTS[f"old-fix-text-{i}"]), "the stories catch what failed then")
        self.assertGreaterEqual(sum(p["group"] == "two faults" for p in DATA["projects"]), 2)

    def test_each_lesson_has_a_project_or_a_reason(self) -> None:
        ids = [e["id"] for e in json.loads((ROOT / "docs" / "lessons.json").read_text(encoding="utf-8"))["entries"]]
        rows = T.lessons()["lessons"]
        self.assertEqual([r["lesson"] for r in rows], ids, "each lesson once, in their order")
        for r in rows:
            with self.subTest(r["lesson"]):
                self.assertNotEqual("projects" in r, "no_case" in r, "a project, or 'no case' and why")
                self.assertTrue(r.get("projects") or len(r["no_case"]) > 40)
                self.assertLessEqual(set(r.get("projects", [])), set(PROJECTS))

    def test_both_directions_methods_and_languages(self) -> None:
        sound = [p for p in DATA["projects"] if p["group"] == "sound"]
        for kind in ("seller", "client", "payment service"):
            self.assertEqual(
                {p["language"] for p in DATA["projects"] if p["kind"] == kind and p["group"] in ("sound", "stock")},
                {"JavaScript", "Python"},
                kind,
            )
        for language in ("JavaScript", "Python"):
            self.assertEqual(
                {p["method"] for p in sound if p["language"] == language and "method" in p}, {"GET", "POST"}, language
            )
        # our buyer against their seller, our seller against their buyer, our caller against their tool, our client against
        # their service
        self.assertEqual({k for k in DATA["kinds"]} - {p["kind"] for p in DATA["projects"]}, set())
        for kind in ("seller", "client", "tool", "payment service"):
            self.assertLessEqual({"sound", "faulty"}, {p["group"] for p in DATA["projects"] if p["kind"] == kind}, kind)
        for name, kind in DATA["kinds"].items():  # the one command of a kind stands on a page
            page = (ROOT / kind["page"]).read_text(encoding="utf-8")
            self.assertIn(kind["words"], page, name)
            self.assertIn(kind["words"].split(" ")[0], [*kind["command"], "check_safety"], name)

    def test_the_stock_shapes_are_pinned(self) -> None:
        lock = json.loads((ROOT / "ts" / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        asked = {**lock[""]["dependencies"], **lock[""]["devDependencies"]}
        stock = [p for p in DATA["projects"] if p["group"] == "stock"]
        self.assertGreaterEqual(len(stock), 3)
        for p in stock:
            text = (T.FOLDER / p["file"]).read_text(encoding="utf-8")
            self.assertIn("ts/package-lock.json", text, "it says which lock file it stands on")
            self.assertIn("ts/dist/example/", text)
        for name in ("@x402/core", "@x402/evm", "@x402/express", "@x402/svm", "@x402/hono", "express"):
            self.assertRegex(asked[name], r"^\d+\.\d+\.\d+$", f"{name} is an exact version")
            self.assertEqual(lock[f"node_modules/{name}"]["version"], asked[name])
            there = ROOT / "ts" / "node_modules" / name / "package.json"
            if there.is_file():
                self.assertEqual(
                    json.loads(there.read_text(encoding="utf-8"))["version"], asked[name], "what is installed is what is locked"
                )

        # the guide tells a user of the stock server what is red there and why: the same list, the same version
        guide = (ROOT / "docs" / "GUIDE.md").read_text(encoding="utf-8")
        said = guide.split("### A shop on the stock packages")[1].split("## ")[0]
        row = T.expected(DATA, PROJECTS["stock-express-asked-everything"])
        red, warns = re.search(r"red there at (.*?), and warns\s+at (.*?)\. That", said, re.S).groups()  # type: ignore[union-attr]
        self.assertEqual(set(re.findall(r"R\d+[a-z]?", warns)), set(row["warnings"]))
        self.assertEqual(
            set(re.findall(r"R\d+[a-z]?", red)), {i for i, s in row["checks"].items() if s == "fail" and i != "R32"}
        )
        self.assertIn(f"`@x402/express` {asked['@x402/express']} ", said)

    def test_nothing_in_it_is_anybodys_real_code_or_address(self) -> None:
        # the test token of Base Sepolia, the suite's own test key's addresses, the zero address, and two topics of a token's
        # log
        ours = {
            "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
            *(a.lower() for a in T.PAY_TO.values()),
            "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5",
            "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef",
            "0x4020074e9df2ce1dee5a9c1b5c3f541d02a10003",  # the batch-settlement contract, by the scheme's text
            "0x000000000022d473030f116ddee9f6b43ac78ba3",  # Permit2, and the proxy of upto, by the same
            "0x4020a4f3b7b90cca423b9fabcc0ce57c6c240002",
        }
        solana = {T.PAY_TO["PAY_TO_SOLANA"], "4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z"}  # the second one names the Solana testnet
        hosts = {"127.0.0.1", "json-schema.org"}
        for f in sorted(T.FOLDER.rglob("*")):
            if not f.is_file() or "__pycache__" in f.parts:
                continue
            with self.subTest(str(f.relative_to(ROOT))):
                text = f.read_text(encoding="utf-8")
                self.assertEqual({a.lower() for a in re.findall(r"0x[0-9a-fA-F]{40,64}", text)} - ours, set())
                self.assertEqual(
                    {
                        w
                        for w in re.findall(r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b", text)
                        if re.search(r"\d", w) and re.search("[A-Z]", w) and not re.fullmatch("[0-9a-fA-F]+", w)
                    }
                    - solana,
                    set(),
                )
                self.assertEqual({h for h in re.findall(r"https?://([A-Za-z0-9.\[\]:-]+\.[A-Za-z0-9-]+)", text)} - hosts, set())
                self.assertNotRegex(text, r"[\w.+-]+@[\w-]+\.[a-z]{2,}", "an address of a person")
                self.assertNotRegex(text, r"\bGHSA-|\bCVE-\d", "an advisory")


class Known(unittest.TestCase):
    def test_the_rows_that_differ_on_the_published_release_are_its_known_faults(self) -> None:
        def entry(k: str, release: str = "1.0.0") -> dict[str, Any]:
            return {"id": k, "releases": [release], "where": ["R0"], "beside": ["pass"]}

        faults = {"entries": [entry("K1"), entry("K2"), entry("K3", "0.9.0")]}
        with tempfile.TemporaryDirectory() as d:
            data = planted(Path(d))
        good, other = data["projects"][:2]
        good["covers"], other["covers"] = ["K3"], ["K1"]
        other["expect"] = {"checks": {"R0": "fail"}, "verdict": "fail", "exit": 1}
        # a release before 2.2.0: no verdict in its report
        old = {"verdict": None, "complete": None, "exit": 0, "warnings": [], "reasons": {}}
        right = {p["id"]: {**old, "checks": T.expected(data, p)["checks"]} for p in (good, other)}
        passed = {**old, "checks": {"R0": "pass"}}

        def held(of: dict[str, Any], none: dict[str, str] | None = None, same: dict[str, str] | None = None) -> list[str]:
            no = {"K2": "why"} if none is None else none
            return T.against_known(data, "1.0.0", faults, {**right, **of}, no, same or {})

        shows_none = ["K1 is an entry of 1.0.0, and other shows no difference there"]
        self.assertEqual(held({"other": passed}), [], "no more and no fewer")
        self.assertEqual(held({}), shows_none)
        self.assertEqual(held({}, same={"K1": "the fault was not in a check"}), [])
        self.assertEqual(
            held({"other": passed}, none={}),
            ["K2 is an entry of 1.0.0, and has neither a project nor a reason why it can't have one"],
        )
        nobody = "and no entry of docs/known-faults.json for that release names it"
        for said, line in (
            ({"checks": {"R0": "fail"}}, "fail of R0"),
            ({"checks": {"R0": "pass", "R9": "fail"}}, "fail of R9"),
            ({"warnings": ["R9"], "checks": {"R0": "pass"}}, "warning of R9"),
        ):
            self.assertEqual(held({"other": passed, "good": {**old, **said}}), [f"good: 1.0.0 says {line}, {nobody}"])
        self.assertEqual(
            held({"other": passed, "good": {"error": "it fell over"}}), [f"good: 1.0.0 says error of the run, {nobody}"]
        )
        # what isn't there yet is no fault by itself, and an entry can be about it
        self.assertEqual(held({"other": {**old, "checks": {}}}), [], "that release let it pass")
        self.assertEqual(held({"other": {"not_there": ["facilitator"]}}), [], "it had no such command")
        blind = {**old, "checks": {"R0": "fail"}, "not_there": ["--facilitator-env ..."]}
        self.assertEqual(held({"other": passed, "good": blind}), [], "it could not be told what this project needs")
        # two words without a verdict, and a check that was retired, are no contradiction
        good["expect"] = {"checks": {"R0": "not_applicable"}, "reasons": {"R0": "its own answer"}}
        self.assertEqual(held({"other": passed, "good": {**old, "checks": {"R0": "unsupported"}}}), [])
        self.assertTrue(held({"other": passed, "good": {**old, "checks": {"R0": "fail"}}}))
        good["expect"]["reasons"]["R0"] = "deprecated"
        self.assertEqual(held({"other": passed, "good": {**old, "checks": {"R0": "fail"}}}), [])
        argv = ["x", "probe", "--one-route", "--facilitator-env", "PAY", "--out", "O"]
        self.assertEqual(
            T.not_there("x402conf-svm: unknown or incomplete option --one-route", argv), ("--one-route", [*argv[:2], *argv[3:]])
        )
        got = T.not_there("unknown or incomplete option --facilitator-env", argv)
        self.assertEqual(got, ("--facilitator-env ...", [*argv[:3], *argv[5:]]))
        post = ["x", "probe", "--method", "POST", "--body", "B", "--out", "O"]
        got = T.not_there("--method and --body go with resource", post)
        self.assertEqual(got, ("--body ...", ["x", "probe", "--out", "O"]))
        self.assertEqual(T.not_there("error: argument: invalid choice: 'facilitator' (choose", argv), ("facilitator", []))
        self.assertEqual(T.not_there("it fell over", argv), ("", argv), "any other end stays an error")
        # the run itself takes a download: CI's own job makes it, for the last release that is out, and it gates its schedule
        job = workflow("testbed.yml")["jobs"]["published"]
        self.assertIn("python3 tools/testbed.py --published last --report published.json", [s.get("run") for s in job["steps"]])
        self.assertNotIn("continue-on-error", job)
        releases = {
            r
            for e in json.loads((ROOT / "docs" / "known-faults.json").read_text(encoding="utf-8"))["entries"]
            for r in e["releases"]
        }
        self.assertIn(T.last_release(), releases)
        where = os.environ.get("TESTBED_PUBLISHED")  # a folder in which that release is installed already
        if where:
            bad, _ = T.published(DATA, T.last_release(), Path(where))
            self.assertEqual(bad, [], "\n" + "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
