"""XC-282: the Safety Index grades only the caller's run, links every grade to its evidence, never grades a check that
did not run, and writes nothing to matrix/ or docs/site/."""
from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from x402conf import safety_index as SI
from x402conf import tiers as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write_run(d: str) -> None:
    """A small run as the suite writes it: two targets in live.json, one probe file with a not-applicable check."""
    live = {"results": [
        {"target": "https://fac.example", "checks": [
            {"check": "S1 /supported lists kinds", "pass": True, "severity": "error"},
            {"check": "S2 every V2 kind names its network in CAIP-2", "pass": False, "severity": "error"}]},
        {"target": "https://other.example", "checks": [
            {"check": "S1 /supported lists kinds", "pass": True, "severity": "error"}]}]}
    rsv = {"resource": "http://127.0.0.1:4020/paid", "results": [
        {"check": "P1 an unpaid request gets 402", "pass": True},
        {"check": "P7 an upto offer names its payment flow", "pass": True, "status": "not_applicable"}]}
    with open(os.path.join(d, "live.json"), "w") as f:
        json.dump(live, f)
    with open(os.path.join(d, "resource-server.json"), "w") as f:
        json.dump(rsv, f)


def tree_digest(top: str) -> str:
    h = hashlib.sha256()
    for base, dirs, files in os.walk(top):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(base, n)
            h.update(os.path.relpath(p, top).encode())
            with open(p, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


class SafetyIndex(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.run = self.tmp.name
        write_run(self.run)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_grades_only_the_callers_run(self) -> None:
        doc = SI.index(self.run, "https://fac.example")
        self.assertEqual(doc["targets"], ["https://fac.example"])
        self.assertEqual({c["target"] for c in doc["checks"]}, {"https://fac.example"})
        # a target this run does not contain, a project name, or no run at all: refused, never looked up
        for t in ("https://not-in-this-run.example", "some-project"):
            with self.assertRaises(SI.NotTheCallersRun):
                SI.index(self.run, t)
        with self.assertRaises(SI.NotTheCallersRun):
            SI.index(os.path.join(self.run, "missing"))
        # it reads files of the given run and the pinned check list only
        seen = []
        real_open = builtins.open

        def spy(file, *a, **k):
            seen.append(os.path.abspath(str(file)))
            return real_open(file, *a, **k)
        with mock.patch("builtins.open", spy):
            SI.index(self.run)
        allowed = (os.path.abspath(self.run) + os.sep, os.path.join(ROOT, "matrix", "queue", "suite.json"))
        self.assertTrue(seen)
        for p in seen:
            self.assertTrue(p.startswith(allowed[0]) or p == allowed[1], p)

    def test_every_grade_links_to_its_evidence(self) -> None:
        doc = SI.index(self.run)
        self.assertTrue(doc["checks"])
        for c in doc["checks"]:
            ev = c["evidence"]
            self.assertTrue(os.path.isfile(os.path.join(self.run, ev["file"])), ev)
            self.assertEqual(ev["check"], c["id"])
            with open(os.path.join(self.run, ev["file"])) as f:
                self.assertIn(c["check"], f.read())
        for f in doc["failed"]:
            self.assertIn(f["evidence"]["file"], {"live.json", "resource-server.json"})
        self.assertEqual(doc["grade"], "C")  # S2 failed at error severity
        self.assertFalse(doc["published"])

    def test_not_run_is_never_a_grade(self) -> None:
        doc = SI.index(self.run)
        graded = {c["id"] for c in doc["checks"]}
        self.assertNotIn("P7", graded)  # not applicable: listed, never graded
        self.assertIn("P7", {n["id"] for n in doc["not_applicable"]})
        for i in doc["not_run"]:
            self.assertNotIn(i, graded)
        self.assertEqual(set(doc["not_run"]), set(T.pinned_checks()) - graded - {"P7"})
        self.assertEqual(doc["graded"], len(doc["checks"]))
        # an empty run grades nothing at all
        with tempfile.TemporaryDirectory() as empty:
            e = SI.index(empty)
        self.assertEqual((e["grade"], e["graded"]), ("none", 0))

    def test_writes_nothing_under_matrix_or_site(self) -> None:
        watched = [os.path.join(ROOT, "matrix"), os.path.join(ROOT, "docs", "site")]
        before = [tree_digest(w) for w in watched]
        before_run = tree_digest(self.run)
        real_open = builtins.open

        def no_write(file, mode="r", *a, **k):
            if any(m in mode for m in "wax+"):
                raise AssertionError(f"the index opened {file} for writing ({mode})")
            return real_open(file, mode, *a, **k)
        with mock.patch("builtins.open", no_write), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(SI.main([self.run]), 0)
        self.assertEqual(json.loads(out.getvalue())["schema"], SI.SCHEMA)
        self.assertEqual([tree_digest(w) for w in watched], before)
        self.assertEqual(tree_digest(self.run), before_run)

    def test_an_unsupported_check_is_never_graded_down(self) -> None:
        # the probe's own report shape: R3 could not be graded on this network; nothing else failed
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://127.0.0.1:4020/paid", "results": [
                    {"check": "R1 a valid payment is accepted", "pass": True},
                    {"check": "R3 a replayed payment is refused", "pass": False, "status": "unsupported"}]}, f)
            doc = SI.index(d)
        self.assertEqual(doc["grade"], "A")
        self.assertEqual(doc["failed"], [])
        self.assertEqual([u["id"] for u in doc["unsupported"]], ["R3"])
        self.assertNotIn("R3", {c["id"] for c in doc["checks"]})
        self.assertNotIn("R3", doc["not_run"])
        # only unsupported: nothing could be graded
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://127.0.0.1:4020/paid", "results": [
                    {"check": "R3 a replayed payment is refused", "pass": False, "status": "unsupported"}]}, f)
            self.assertEqual(SI.index(d)["grade"], "none")


class Completeness(unittest.TestCase):
    """XC-302: the index says when the run was partial."""

    def _run(self, results: list[dict]) -> dict:
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "resource-server.json"), "w") as f:
                json.dump({"resource": "http://127.0.0.1:4020/paid", "results": results}, f)
            return SI.index(d)

    def test_a_run_with_an_unsupported_check_is_incomplete_and_its_grade_covers_only_what_was_graded(self) -> None:
        doc = self._run([{"check": "R1 a valid payment is accepted", "pass": True},
                         {"check": "R3 a replayed payment is refused", "pass": False, "status": "unsupported"}])
        self.assertIs(doc["complete"], False)
        self.assertEqual(doc["grade"], "A")
        self.assertIn("only the 1 graded checks", doc["grade_covers"])
        self.assertIn("1 could not be graded", doc["grade_covers"])

    def test_a_run_with_every_check_graded_is_complete(self) -> None:
        doc = self._run([{"check": "R1 a valid payment is accepted", "pass": True},
                         {"check": "R3 a replayed payment is refused", "pass": False}])
        self.assertIs(doc["complete"], True)
        self.assertEqual(doc["grade_covers"], "every check that ran")


if __name__ == "__main__":
    unittest.main()
