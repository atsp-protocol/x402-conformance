"""The footer's badge line: only a completed run in which at least one check passed and none failed or was unsupported
earns 'All checks passed'. A run that checked nothing, or whose checks were all unsupported or not applicable, passed
nothing, and the footer says so. ts/test/badge-line.test.ts holds the TypeScript port to the same rule."""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest

from x402conf import cli as C

BADGE = "All checks passed"


def report(*checks: dict, error: str | None = None) -> dict:
    return C.make_report("resource-402", "http://127.0.0.1:1/paid", list(checks), via="cli-py", error=error)


PASS = {"check": "P1 x", "pass": True}
UNSUP = {"check": "P2 x", "pass": False, "status": "unsupported"}
NA = {"check": "P3 x", "pass": False, "status": "not_applicable"}
FAIL = {"check": "P5 x", "pass": False}


class BadgeLine(unittest.TestCase):
    def footer(self, r: dict) -> str:
        return C.funnel_footer(r)

    def test_zero_checks_earn_no_badge(self) -> None:
        f = self.footer(report())
        self.assertNotIn(BADGE, f)
        self.assertIn("No badge: no check ran.", f)

    def test_all_unsupported_earn_no_badge(self) -> None:
        f = self.footer(report(UNSUP, {**UNSUP, "check": "P4 x"}))
        self.assertNotIn(BADGE, f)
        self.assertIn("No badge: no check passed (2 unsupported, 0 not applicable).", f)

    def test_all_not_applicable_earn_no_badge(self) -> None:
        f = self.footer(report(NA))
        self.assertNotIn(BADGE, f)
        self.assertIn("No badge: no check passed (0 unsupported, 1 not applicable).", f)

    def test_one_pass_and_one_unsupported_earn_no_badge(self) -> None:
        f = self.footer(report(PASS, UNSUP))
        self.assertNotIn(BADGE, f)
        self.assertIn("No badge: 1 check(s) unsupported, so the run is not a full pass.", f)

    def test_a_run_that_did_not_complete_earns_no_badge(self) -> None:
        f = self.footer(report(PASS, error="the server never answered"))
        self.assertNotIn(BADGE, f)
        self.assertIn("No badge: the run did not complete (the server never answered).", f)

    def test_all_pass_earn_the_badge(self) -> None:
        self.assertIn(f"{BADGE}. Add the badge to your README", self.footer(report(PASS, {**PASS, "check": "P4 x"})))

    def test_passes_and_not_applicable_earn_the_badge(self) -> None:
        self.assertIn(BADGE, self.footer(report(PASS, NA)))

    def test_a_failure_still_asks_to_share_and_shows_no_badge(self) -> None:
        f = self.footer(report(PASS, FAIL))
        self.assertIn("--share", f)
        self.assertNotIn(BADGE, f)
        self.assertNotIn("No badge", f)


class ActionSummary(unittest.TestCase):
    """The Action's summary: a results file the caller asked for that holds no check is a failure, never a pass."""

    def summary(self, files: dict[str, object], want: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as d:
            for name, doc in files.items():
                with open(os.path.join(d, name), "w") as f:
                    json.dump(doc, f)
            env = {"X402C_DIR": d, "X402C_FAIL": "true", want: "true", "GITHUB_OUTPUT": os.path.join(d, "out"),
                   "GITHUB_STEP_SUMMARY": os.path.join(d, "summary.md")}
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = C.action_summary(env)
            with open(env["GITHUB_STEP_SUMMARY"]) as f:
                return code, out.getvalue() + f.read()  # the step log's ::error lines, then the job summary

    def test_a_live_file_with_no_results_fails(self) -> None:
        code, text = self.summary({"live.json": {"results": []}}, "X402C_WANT_LIVE")
        self.assertEqual(code, 1, text)
        self.assertIn("## x402 Conformance: fail", text)
        self.assertIn("live.json: no check ran, so nothing passed", text)

    def test_a_resource_402_file_with_no_results_fails(self) -> None:
        code, text = self.summary({"resource-402.json": {"results": []}}, "X402C_WANT_402")
        self.assertEqual(code, 1, text)
        self.assertIn("resource-402.json: no check ran, so nothing passed", text)

    def test_a_probe_file_with_no_resource_and_no_results_fails(self) -> None:
        code, text = self.summary({"resource-server.json": {"results": []}}, "X402C_WANT_PROBE")
        self.assertEqual(code, 1, text)
        self.assertIn("resource-server.json: no check ran, so nothing passed", text)

    def test_a_probe_file_with_a_resource_and_no_results_is_named_once(self) -> None:
        code, text = self.summary({"resource-server.json": {"resource": "http://127.0.0.1:1/p", "results": []}},
                                  "X402C_WANT_PROBE")
        self.assertEqual(code, 1, text)
        self.assertIn("the probe stopped after 0 checks", text)
        self.assertNotIn("no check ran", text)

    def test_a_broken_results_file_is_named_once_by_why_it_is_broken(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "live.json"), "w") as f:
                f.write('{"results": [')
            env = {"X402C_DIR": d, "X402C_FAIL": "true", "X402C_WANT_LIVE": "true", "GITHUB_OUTPUT": os.path.join(d, "out"),
                   "GITHUB_STEP_SUMMARY": os.path.join(d, "summary.md")}
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = C.action_summary(env)
            self.assertEqual(code, 1)
            self.assertNotIn("no check ran", out.getvalue())
            self.assertIn("live.json", out.getvalue())

    def test_a_live_file_with_a_passing_check_still_passes(self) -> None:
        doc = {"results": [{"target": "http://127.0.0.1:1", "checks": [{"check": "F1 x", "pass": True}]}]}
        code, text = self.summary({"live.json": doc}, "X402C_WANT_LIVE")
        self.assertEqual(code, 0, text)
        self.assertIn("## x402 Conformance: pass", text)


if __name__ == "__main__":
    unittest.main()
