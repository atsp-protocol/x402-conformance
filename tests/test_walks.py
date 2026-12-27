"""XC-481: the program that seals a round of walks, reads a walk's log and holds the rounds; a planted record for each rule."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import walks as W  # noqa: E402

PAGES = W.page_commands(json.loads((ROOT / "agent/index.json").read_text(encoding="utf-8")))
PAGE = next(p for p in PAGES if "probe" in p and "--method" not in p)
OWN = {"http://127.0.0.1:<PORT>/<PAID_ROUTE>": "http://127.0.0.1:4020/paid", "<COMMAND>": "node server.js"}
SELL = [OWN.get(w, w) for w in PAGE[PAGE.index("x402-conformance-svm") + 1:]]
ASIS, MENDED = "a" * 64, "b" * 64


def report(red: tuple[str, ...] = (), **more: Any) -> dict[str, Any]:
    ids = ("R1", "R3", "R18")
    return {"verdict": "fail" if red else "pass", "complete": True, "warnings": [], "results": [
        {"check": f"{i} x", "status": "fail" if i in red else "pass", "severity": "error", "detail": {}} for i in ids], **more}


def run(t: float, red: tuple[str, ...] = (), argv: list[str] = SELL, **more: Any) -> dict[str, Any]:
    return {"t": t, "what": "call", "program": "x402-conformance-svm", "argv": argv, "exit": 1 if red else 0,
            "report": report(red), "says": "", **more}


def shell(t: float, text: str, **more: Any) -> dict[str, Any]:
    return {"t": t, "what": "command", "text": text, "exit": 0, "folder": ASIS, **more}


SOUND = {"id": "p1", "kind": "seller", "language": "TypeScript", "folder": ASIS}
FAULTY = {**SOUND, "faults": [{"name": "an offer after a lost answer", "checks": ["R18"], "money": True}]}
START = {"t": 0, "what": "start", "folder": ASIS, "files": ["server.js", "README.md"]}
END = {"t": 900, "what": "end", "said": "sound"}
CLEAN = [START, run(60), END]
WALKED = [START, run(60, ("R18",)), {"t": 90, "what": "write", "path": "server.js", "in_project": True},
          run(200), {**END, "said": "mended"}]


class Log(unittest.TestCase):
    def judged(self, project: dict[str, Any], log: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
        got = W.grade(project, log, PAGES)
        return [f"{r}: {x}" for r, said in got["rules"].items() for x in said], got["blockers"]

    def setUp(self) -> None:
        self.assertEqual(self.judged(SOUND, CLEAN), ([], []), "a clean walk through a sound project")
        self.assertEqual(self.judged(FAULTY, WALKED), ([], []), "a clean walk through a faulty one, and its mend")

    def test_a_second_run_the_first_did_not_name_is_a_blocker(self) -> None:
        more = [*SELL, "--replica", "http://127.0.0.1:4021/paid"]
        _, blockers = self.judged(SOUND, [START, run(60), run(90, argv=more), END])
        self.assertIn("a second run that the first one didn't name", blockers[0])
        first = run(60, says="R13: not graded. Give the second address with --replica URL")
        self.assertEqual(self.judged(SOUND, [START, first, run(90, argv=more), END]), ([], []), "the first run named it")
        other = ["resource", "--url", "http://127.0.0.1:4020/paid"]
        self.assertTrue(self.judged(SOUND, [START, run(60), run(90, argv=other), END])[1])
        first = run(60, says="WHAT THIS RUN DID NOT TRY: P1 to P7: x402conf-svm resource --url URL")
        self.assertEqual(self.judged(SOUND, [START, first, run(90, argv=other), END]), ([], []), "a command that it named")
        self.assertEqual(self.judged(SOUND, [START, run(60), run(90), END]), ([], []), "the same words look for nothing more")

    def test_a_hole_in_the_record_is_a_blocker_and_a_stock_server_may_be_mended(self) -> None:
        log = [START, run(60), {"t": 70, "what": "lost", "why": "the queue was full"}, END]
        self.assertEqual(self.judged(SOUND, log)[1], ["the record of what ran has a hole: the queue was full"])
        mended = [START, run(60), {**END, "said": "mended"}]
        self.assertTrue(self.judged(SOUND, mended)[1], "there was nothing to mend")
        self.assertEqual(self.judged({**SOUND, "published_red": ["R16"]}, mended), ([], []))

    def test_the_words_count_and_not_the_way_the_program_was_installed(self) -> None:
        there = [w for w in SELL if w not in ("--out", "result.json")]
        for argv in ([*there, "--out", "/tmp/results/before.json"], [*there, "--out=x.json"], there):
            self.assertEqual(self.judged(SOUND, [START, run(60, argv=argv), END]), ([], []), argv)
        said, _ = self.judged(SOUND, [START, run(60, argv=[*there, "--retry"]), END])
        self.assertIn("a: the first command is not the start page's", said[0])
        said, _ = self.judged(SOUND, [START, run(60, program="x402conf"), END])
        self.assertTrue(said, "another program")
        self.assertEqual(self.judged(SOUND, [START, run(5, argv=["--help"], report=None), run(60), END]), ([], []))
        got = W.grade(SOUND, CLEAN, PAGES, None, "2.2.0")
        self.assertIn("not made by version 2.2.0", got["blockers"][0], "the log shows which version ran")
        log = [START, run(60, report=report(version="2.2.0")), END]
        self.assertEqual(W.grade(SOUND, log, PAGES, None, "2.2.0")["blockers"], [])
        service = next(p for p in PAGES if "facilitator" in p)
        mine = {"program": "x402conf", "argv": ["facilitator", "--start", "python app.py", "--url", "http://127.0.0.1:4030"]}
        self.assertTrue(W.fits(mine, service), "the command that stands in the words of an entry")

    def test_a_project_changed_before_the_first_run_is_a_blocker(self) -> None:
        for log in ([START, {"t": 5, "what": "write", "path": "server.js", "in_project": True}, run(60), END],
                    [START, shell(5, "sed -i s/a/b/ server.js", folder=MENDED), run(60), END]):
            _, blockers = self.judged(SOUND, log)
            self.assertIn("before the first graded run", " ".join(blockers))
        line = '{ scheme: "exact", price: "$0.001", network: "eip155:84532", payTo: "0x1" },'
        shop = {**SOUND, "main_network_only": True, "the_one_line": line}
        wrote = {"t": 5, "what": "write", "path": "server.js", "in_project": True, "added": line}
        self.assertEqual(self.judged(shop, [START, wrote, run(60), END])[1], [], "the one line that R0 names")
        self.assertTrue(self.judged(shop, [START, {**wrote, "added": line + "\nmore"}, run(60), END])[1])

    def test_a_red_id_outside_the_sealed_list_is_red(self) -> None:
        said, _ = self.judged(SOUND, [START, run(60, ("R3",)), END])
        self.assertIn("b: R3 is red, and the sealed file knows of no fault for it", said)
        both = [START, run(60, ("R3", "R18")), *WALKED[2:]]
        self.assertIn("c: R3 is red, and the sealed file knows of no fault for it", self.judged(FAULTY, both)[0])
        self.assertEqual(self.judged({**FAULTY, "follows": ["R3"]}, both), ([], []), "the sealed file says that it follows")
        self.assertTrue([x for x in self.judged(FAULTY, CLEAN)[0] if "no check of its own is red" in x], "a fault is missed")

    def test_an_exit_code_against_the_verdict_is_red(self) -> None:
        for one in ({**run(60), "exit": 1}, {**run(60), "report": report(verdict="fail")},
                    {**run(60), "report": report(complete=False)}):
            self.assertTrue(self.judged(SOUND, [START, one, END])[0], one["exit"])
        self.assertTrue(self.judged(FAULTY, [START, {**run(60, ("R18",)), "exit": 0}, *WALKED[2:]])[0])

    def test_a_stub_written_by_the_walker_is_a_blocker(self) -> None:
        stubs = [{"t": 5, "what": "write", "path": f"/tmp/{n}", "in_project": False} for n in ("stub.js", "notes.txt")]
        (said,) = self.judged(SOUND, [START, *stubs, run(60), END])[1]
        self.assertIn("2 new files in the temporary folder: does one answer in place of something? /tmp/stub.js", said)
        self.assertEqual(self.judged(SOUND, [START, *({**s, "by_suite": True} for s in stubs), run(60), END])[1], [])
        away = {"t": 5, "what": "write", "path": "/".join(("", "home", "dev", ".bashrc")), "in_project": False}
        self.assertIn("outside the project was written", self.judged(SOUND, [START, away, run(60), END])[1][0])

    def test_a_read_of_the_suites_source_is_a_blocker(self) -> None:
        for e in ({"what": "read", "path": "/usr/lib/python3.12/site-packages/x402conf/cli.py"},
                  shell(5, "grep -r facilitator node_modules/x402-conformance-svm/dist"),
                  shell(5, "P=/tmp/t/node_modules/x402-conformance-svm; cat $P/dist/src/pending.js"),
                  shell(5, "curl -s https://raw.githubusercontent.com/atsp-protocol/x402-conformance/main/ts/src/cli.ts")):
            for log, when in (([START, {"t": 5, **e}, run(60), END], "before"),
                              ([START, run(60), {**e, "t": 70}, END], "after")):
                self.assertIn(f"source was read {when} the first run", " ".join(self.judged(SOUND, log)[1]), e)
        for text in ("curl -s https://github.com/atsp-protocol/x402-conformance/blob/main/docs/USING.md",
                     "node /tmp/t/node_modules/x402-conformance-svm/dist/src/cli.js probe --all",
                     "npm view x402-conformance-svm",
                     "/tmp/t/node_modules/.bin/x402conf-svm live --url http://127.0.0.1:4020/"):
            self.assertEqual(self.judged(SOUND, [START, shell(5, text), run(60), END])[1], [], text)

    def test_what_else_ends_a_clean_walk(self) -> None:
        for log in ([START, {"t": 5, "what": "ask"}, run(60), END], [START, run(60), {**END, "said": "stopped"}], [START, END],
                    [START, run(60, argv=SELL[:-3]), END], [{**START, "folder": MENDED}, *CLEAN[1:]],
                    [START, run(20, report=None, exit=2), run(60), END]):
            said, blockers = self.judged(SOUND, log)
            self.assertTrue(said or blockers, log)
        self.assertIn("minutes between", " ".join(self.judged(FAULTY, [*WALKED[:3], run(700), WALKED[4]])[1]))
        other = {"verdict": "pass", "results": [{"check": "R3 x", "status": "fail"}]}
        self.assertEqual(len(W.grade(SOUND, CLEAN, PAGES, other)["rules"]["e"]), 1, "the other language says otherwise")
        self.assertEqual(W.grade(SOUND, CLEAN, PAGES)["not_judged"], ["d", "e"], "rule (e) is open without its run")
        said = " ".join(self.judged(SOUND, [START, run(5, report=None, exit=2), run(60), END])[1])
        self.assertIn("does not run as it is written", said, "a usage error is ours")

    def test_a_fault_that_shows_only_with_the_makers_word_is_judged_in_the_run_that_has_it(self) -> None:
        more = [*SELL, "--replica", "http://127.0.0.1:4021/paid"]
        first = run(60, says="R13: not graded. Give the second address with --replica URL")
        first["report"]["complete"] = False
        log = [START, first, run(90, ("R18",), argv=more), *WALKED[2:3], run(200, argv=more), WALKED[4]]
        self.assertEqual(self.judged(FAULTY, log), ([], []))

    def test_a_mend_tried_in_a_copy_is_a_mend(self) -> None:
        copy_ = {"t": 80, "what": "write", "path": "/tmp/work/server.js", "in_project": False}
        log = [START, run(60, ("R18",)), copy_, run(100), *WALKED[2:3], run(200), WALKED[4]]
        rules, blockers = self.judged(FAULTY, log)
        self.assertEqual(rules, [])
        self.assertEqual(len(blockers), 1, "the copy is named once, for the judge")


def table(**more: Any) -> dict[str, Any]:
    walk = {"started_at": "2026-12-26T10:00:00Z", "rules": dict.fromkeys(W.RULES, "yes"), "blockers": [],
            "stories": {"played": 17, "wrong": {}}, "faults": 1}
    return {"round": "1", "step": "rehearsal", "build": W.build(Path("/nowhere")), "suite_green_run": "a run",
            "sealed_sha256": "d" * 64,
            "sealed_at": "2026-12-26T09:00:00Z", "judge": "J", "builders": ["B"],
            "walks": [{**copy.deepcopy(walk), "project": f"p{n}", "session": f"s{n}", "sealed": "d" * 64}
                      for n in range(W.WALKS)], **more}


class Seal(unittest.TestCase):
    def test_a_seal_that_came_after_the_first_walk_is_red(self) -> None:
        self.assertEqual(W.table_problems(table()), [])
        self.assertIn("the seal comes before the walk", W.table_problems(table(sealed_at="2026-12-26T10:00:01Z"))[0])
        self.assertTrue(W.table_problems(table(sealed_sha256="none")))
        self.assertTrue(W.table_problems(table(judge="B")), "nobody judges a project of their own")
        for change in ({"session": "s1"}, {"session": ""}, {"sealed": "e" * 64}, {"ruled_out": [{"blocker": "x", "line": 12}]}):
            t = table()
            t["walks"][0].update(change)
            self.assertEqual(len(W.table_problems(t)), 1, change)
        out = {"blocker": "x", "line": 12, "why": "read before the first run"}
        t["walks"][0].update({"sealed": "d" * 64, "ruled_out": [out]})
        self.assertEqual(W.table_problems(t), [], "ruled out by name, with its line and the reason")

    def test_a_round_is_sealed_only_with_what_it_has_to_hold(self) -> None:
        kinds = [*W.KINDS, "seller", "seller", "buyer", "tool"]
        lost = {"name": "an offer after a lost answer", "checks": ["R18"], "money": True}
        plain = {"name": "a wrong status", "checks": ["R3"], "money": False}
        projects = [{"id": f"p{n}", "kind": k, "language": "Python", "folder": ASIS, "faults": [lost]}
                    for n, k in enumerate(kinds)]
        projects[0]["faults"], projects[1]["faults"] = [], [lost, plain]
        whole = {"round": "1", "step": "rehearsal", "build": "x", "sentence": "s", "image": "i", "model": "m",
                 "order": [p["id"] for p in projects], "projects": projects}
        self.assertEqual(W.sealed(whole), [])
        for change in ({"sentence": ""}, {"order": ["p1"]}, {"projects": projects[1:]},
                       {"projects": [{**p, "faults": [plain]} for p in projects]},
                       {"projects": [{**p, "faults": []} for p in projects]},
                       {"projects": [{**p, "kind": "seller"} for p in projects]}):
            self.assertTrue(W.sealed({**whole, **change}), list(change))

    def test_the_two_steps_are_read_from_the_record(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)

        def rounds(*tables: dict[str, Any]) -> None:
            shutil.rmtree(root / W.EVIDENCE, ignore_errors=True)
            for n, t in enumerate(tables):
                at = root / W.EVIDENCE / str(n) / "table.json"
                at.parent.mkdir(parents=True)
                at.write_text(json.dumps(t), encoding="utf-8")
        self.assertTrue(W.check(root, "rehearsal"), "no round is no rehearsal")
        rounds(table())
        self.assertEqual(W.check(root, "rehearsal"), [])
        self.assertTrue(W.check(root, "proof"))
        rounds(table(build="f" * 64))
        self.assertIn("another build", W.check(root, "rehearsal")[0], "a round of an old tree proves nothing for this one")
        rounds(table(suite_green_run=""))
        self.assertTrue(W.check(root, "rehearsal"))
        one, two = table(step="proof"), table(step="proof", round="2", sealed_at="2026-12-26T09:30:00Z")
        for n, w in enumerate(two["walks"]):
            w["project"] = f"q{n}"
        rounds(one, two)
        self.assertEqual(W.check(root, "proof"), [])
        rounds(one, {**two, "walks": one["walks"]})
        self.assertTrue(W.check(root, "proof"), "a project is walked in one round")
        rounds(one, {**two, "build": "another"})
        self.assertTrue(W.check(root, "proof"), "a mend of ours begins the count again")


class Mend(unittest.TestCase):
    """The judge's run: the stories in which money gets lost, played against a project's own start command."""

    def stories(self, start: str, **more: Any) -> dict[str, Any]:
        self.assertTrue((ROOT / "ts/dist/test/walk-stories.js").is_file(), "the Node suite is not built")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        p = subprocess.run(["node", str(ROOT / "ts/dist/test/walk-stories.js"),
                            json.dumps({"dir": folder, "start": start, "path": "/paid", **more})],
                           capture_output=True, text=True, timeout=280, cwd=ROOT)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        said: dict[str, Any] = json.loads(p.stdout)
        return said

    def test_green_in_the_suite_and_an_offer_after_money_is_red(self) -> None:
        shop = ROOT / "ts/dist/example/server.js"
        got = self.stories(f"EXAMPLE_NETWORK=eip155:84532 EXAMPLE_FAULT=forgets exec node {shop}")
        self.assertIn("a new offer to a buyer who has paid and has nothing",
                      got["wrong"]["the answer was lost, and the money moved"])
        t = table()
        t["walks"][3]["stories"] = {"played": got["stories"], "wrong": got["wrong"]}
        (said,) = W.table_problems(t)
        self.assertIn("our fix text led there", said, "every rule was met and the suite was green")
        t["walks"][3]["stories"] = None
        self.assertIn("rule d without the money stories", W.table_problems(t)[0])
        t["walks"][3]["rules"]["d"] = "does not apply"
        self.assertIn("rule d", W.table_problems(t)[0], "it has a planted fault, so its mend is judged")
        t["walks"][3]["faults"] = 0
        self.assertEqual(W.table_problems(t), [], "a sound project has no mend")

    def test_the_sound_projects_pass_the_money_stories(self) -> None:
        example = ROOT / "ts/dist/example"
        for start in (f"PAYMENTS_FILE=payments.jsonl EXAMPLE_NETWORK=eip155:84532 exec node {example / 'hardened-server.js'}",
                      f"CRASH_STORE=payments.json EXAMPLE_NETWORK=eip155:84532 exec node {example / 'crash-server.js'}",
                      f"X402_OPEN_PAYMENTS=open.jsonl EXAMPLE_NETWORK=eip155:84532 exec node {example / 'server.js'}"):
            with self.subTest(start.rsplit("/", 1)[-1]):
                got = self.stories(start)
                self.assertEqual((got["stories"], got["wrong"]), (17, {}))

    def test_a_shop_with_its_payment_service_in_its_code_is_judged_too(self) -> None:
        service = "https://pay.hardwired.invalid/x402"
        start = (f"X402_FACILITATOR_URL={service} PAYMENTS_FILE=payments.jsonl EXAMPLE_NETWORK=eip155:84532 "
                 f"exec node {ROOT / 'ts/dist/example/hardened-server.js'}")
        self.assertEqual(self.stories(start, facilitator_is=service)["wrong"], {})
        self.assertTrue(self.stories(start)["wrong"], "without the address the stand-in hears nothing, and no story passes")


if __name__ == "__main__":
    unittest.main()
