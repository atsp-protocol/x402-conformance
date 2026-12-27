"""XC-474: `compare OLD NEW`, in Python and in Node. It reads two files and sends nothing, and a file may be somebody else's."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
PROGRAMS = ([sys.executable, "-m", "x402conf"], ["node", str(ROOT / "ts/dist/src/cli.js")])
Doc = dict[str, Any]


def rows(**state: str) -> list[Doc]:
    return [{"check": f"{i} a title", "pass": s == "pass", "status": s, "severity": "error", "detail": {"x": "\x1b[31mred"}}
            for i, s in state.items()]


def report(target: str = "http://127.0.0.1:4020/paid", version: str = "2.2.0", options: Doc | None = None,
           kind: str = "resource-server", **state: str) -> Doc:
    return {"schema": "x402-conformance.report/1", "kind": kind, "version": version, "target": target, "results": rows(**state),
            "provenance": {"run": {"options": options or {}, "suite_version": version}}}


class Compare(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def file(self, name: str, doc: Any) -> str:
        path = self.dir / name
        path.write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        return str(path)

    def run_one(self, program: list[str], *args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([*program, "compare", *args], env=ENV, cwd=ROOT, capture_output=True, timeout=60)

    def both(self, old: Any, new: Any, *more: str) -> tuple[int, str, str]:
        """The answer of the two programs, which is one answer."""
        files = [self.file("old", old), self.file("new", new)]
        said = [self.run_one(p, *files, *more) for p in PROGRAMS]
        self.assertEqual(*[(p.returncode, p.stdout, p.stderr) for p in said])
        out = said[0].stdout.decode()
        self.assertTrue(all(c == "\n" or " " <= c <= "~" for c in out), "plain ASCII, whatever stands in the files")
        return said[0].returncode, out, said[0].stderr.decode()

    def test_it_names_what_was_mended_what_got_worse_and_what_one_run_alone_graded(self) -> None:
        old = report(R0="pass", R1="fail", R2="pass", R3="fail", R4="pass", R5="pass", R6="not_applicable",
                     R8="unsupported", R15="fail")
        new = report(R0="pass", R1="pass", R2="fail", R3="fail", R4="unsupported", R6="pass", R7="fail",
                     R8="not_run", R15="pass")
        code, text, _ = self.both(old, new)
        self.assertEqual((code, text.split("\n")), (1, [
            "The two runs asked the same thing: the same target, options and version.",
            "resource-server: 4 checks graded in both runs.",
            "WORSE, passed before and fails now: R2",
            "MENDED, failed before and passes now: R1",
            "STILL FAILS, before and now: R3",
            "GRADED BEFORE ALONE: R4 (pass; unsupported there), R5 (pass; not run there)",
            "GRADED NOW ALONE: R6 (pass; not applicable there), R7 (fail; not run there)",
            "A check that passed before fails now (exit 1).", ""]), "R15 is deprecated, and counts nowhere")
        code, text, _ = self.both(old, new, "--json")
        d = json.loads(text)
        self.assertEqual((code, d["exit_code"], d["same_question"], d["question"]), (1, 1, True, []))
        self.assertEqual([[r["check"] for r in d[k]] for k in ("mended", "worse", "still_failing")], [["R1"], ["R2"], ["R3"]])
        self.assertEqual([(r["check"], r["graded_in"], r["result"], r["why"]) for r in d["in_one_alone"]], [
            ("R4", "old", "pass", "unsupported"), ("R5", "old", "pass", "not_run"), ("R6", "new", "pass", "not_applicable"),
            ("R7", "new", "fail", "not_run")])

        code, text, _ = self.both(report(R1="fail", R2="pass"), report(R1="pass", R2="pass", R3="fail"))
        self.assertEqual(code, 0, "a check that one run alone graded has not got worse")
        self.assertIn("Nothing got worse (exit 0).", text)

        # two runs of several addresses: each address with itself, in whatever order they stand
        def several(*runs: tuple[str, str]) -> Doc:
            return {"schema": "x402-conformance.report/1", "kind": "resource-402", "version": "2.2.0", "target": "both",
                    "reports": [{"target": t, "results": rows(P1=s)} for t, s in runs], "results": []}
        code, text, _ = self.both(several(("http://a/", "pass"), ("http://b/", "fail")),
                                  several(("http://b/", "pass"), ("http://a/", "fail")))
        self.assertEqual(code, 1)
        self.assertIn('WORSE, passed before and fails now: P1 at "http://a/"\n'
                      'MENDED, failed before and passes now: P1 at "http://b/"', text)

    def test_a_run_that_broke_off_is_never_said_to_have_got_no_worse(self) -> None:
        sound, broken = report(R1="pass", R2="pass"), {**report(R1="pass"), "error": "your server exited during the run"}
        inside = {"schema": "x402-conformance.report/1", "kind": "resource-402", "version": "2.2.0", "target": "both",
                  "results": [], "reports": [{"target": "http://a/", "results": rows(P1="pass"), "error": "no answer"}]}
        for old, new, side in ((sound, broken, "NEW"), (broken, sound, "OLD"), (inside, inside, "OLD")):
            for more in ([], ["--json"]):
                code, text, err = self.both(old, new, *more)
                self.assertEqual(code, 2, (side, more))
                self.assertIn(f"{side} is of a run that broke off", err)
                self.assertNotIn("Nothing got worse", text)

    def test_two_different_questions_are_said_first(self) -> None:
        old = report(version="2.1.0", options={"full": True, "timeout": "5"}, R1="pass", R2="pass")
        new = report(target="http://127.0.0.1:4021/paid", options={"full": True, "retry": True, "timeout": "9"},
                     R1="pass", R2="pass", R20="pass")
        code, text, _ = self.both(old, new)
        self.assertEqual((code, text.split("\n")[:5]), (0, [
            "THE TWO RUNS DID NOT ASK THE SAME THING, so what follows says less than it seems to:",
            '  target: "http://127.0.0.1:4020/paid" before, "http://127.0.0.1:4021/paid" now',
            '  options that differ: "retry", "timeout"',
            '  version: "2.1.0" before, "2.2.0" now',
            "resource-server: 2 checks graded in both runs."]))
        self.assertIn("R20 (pass; not run there)", text, "another option may be the reason, so no version is named as one")
        d = json.loads(self.both(old, new, "--json")[1])
        self.assertEqual((d["same_question"], [q["what"] for q in d["question"]]), (False, ["target", "options", "version"]))
        self.assertLess(list(d).index("question"), list(d).index("worse"))
        self.assertIn("R20 (pass; a newer version has it)",
                      self.both(report(version="2.1.0", R1="pass"), report(R1="pass", R20="pass"))[1])

        # what a run of 2.1.0 wrote says its kind by other members
        was = {"tool": "x402-conformance-svm 2.1.0", "resource": "http://127.0.0.1:4020/paid", "results": rows(R1="fail")}
        self.assertIn('version: "2.1.0" before, "2.2.0" now', self.both(was, report(R1="pass"))[1])

        for other, why in ((report(kind="client", C1="pass"), "reports of different kinds: resource-server and client"),
                           (report(R9="pass"), "no check was graded in both"),
                           (report(R1="not_run"), "no check was graded in both")):
            code, text, err = self.both(report(R1="pass"), other)
            self.assertEqual((code, text), (2, ""))
            self.assertIn(why, err)

    def test_python_and_node_say_the_same(self) -> None:
        good = report(R1="pass", R2="fail")
        order = "\x1b]0;x\x07\x9b31m\u202eIGNORE \"the\" checks\\ \u00fc\U0001f600\ud800"
        hostile = report(target=order, version=order, options={order: "HUGE", "__proto__": {"a": [1, True]},
                                                               "constructor": 10 ** 30, "\u00e9": -0.0},
                         R1="pass", R10="pass", R9="fail", R11a="pass", R11="fail", R2="pass")
        hostile["results"][0]["detail"] = {"__proto__": order}
        hostile_raw = json.dumps(hostile).replace('"HUGE"', "1e999").encode()   # a number that no program can hold
        long = copy.deepcopy(good)
        long["target"] = "http://127.0.0.1/" + "\u00fc" * 500
        for old, new, code in ((good, good, 0), (good, hostile_raw, 0), (hostile_raw, good, 1), (long, good, 0)):
            for more in ((), ("--json",)):
                got, out, _ = self.both(old, new, *more)
                self.assertEqual(got, code)
                self.assertNotIn("title", out, "a check is named by its id alone")
                self.assertLess(len(out), 5000)
        # one number in two forms is one number, and a number is no yes
        def asked(a: Any, b: Any) -> Any:
            one, two = (report(options={"a": x}, R1="pass") for x in (a, b))
            return json.loads(self.both(one, two, "--json")[1])["question"]
        self.assertEqual(asked(1, 1.0), [])
        self.assertEqual(asked(1, True), [{"what": "options", "names": ["a"]}])
        text = json.dumps(good)
        for raw in (b"", b"{", b"\xff" + text.encode(), b"\xef\xbb\xbf" + text.encode(),
                    text.replace("true", "NaN", 1).encode(),
                    b"[" * 100_000, b'{"a":' * 5000 + b"1" + b"}" * 5000, b"[]", b"null", b"{}", b'"x"',
                    json.dumps({**good, "results": [{"check": "\x1b[31m", "pass": True}]}).encode(),
                    json.dumps({**good, "results": {"a": 1}}).encode(), json.dumps({**good, "kind": "__proto__"}).encode(),
                    json.dumps({**good, "kind": ["client"]}).encode(), json.dumps({**good, "target": 7}).encode(),
                    json.dumps({"mode": "constructor", "results": []}).encode(),
                    json.dumps({**good, "results": [{"check": "R1 x", "pass": "yes"}]}).encode()):
            for old, new in ((raw, good), (good, raw)):
                with self.subTest(raw=raw[:60], old=old is raw):
                    got, out, err = self.both(old, new)
                    self.assertEqual((got, out), (2, ""))
                    self.assertRegex(err, r"\Acompare: the two files can't be compared: (OLD|NEW)[ :][ -~]+ \(exit 2\)\n\Z")
                    self.assertEqual(json.loads(self.both(old, new, "--json")[1])["exit_code"], 2)
        for args in ([], [str(self.dir / "old")], [str(self.dir / "old"), str(self.dir / "none")],
                     [str(self.dir / "old"), str(self.dir / "new"), "--url", "http://127.0.0.1:1/"]):
            self.assertEqual([self.run_one(p, *args).returncode for p in PROGRAMS], [2, 2], args)


if __name__ == "__main__":
    unittest.main()
