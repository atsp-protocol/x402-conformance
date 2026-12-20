"""XC-294: first-run friction. A check that could not be graded is neutral by default and --fail-on-unsupported restores
exit 3; the result reads incomplete, never pass; a warning names each unsupported check; every flag of the 1.7.0
surface still works; every subcommand takes --json, --list-checks and --timeout; the Action has no build step; the
glossary defines every term the README front page uses."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from x402conf import cli as C  # noqa: E402

SUBCOMMANDS = ["demo", "live", "resource", "offline", "report", "pr-comment", "devnet", "parity"]
# The words the front page uses that a newcomer may not know; each has a heading in docs/GLOSSARY.md.
TERMS = ["x402", "402 answer", "paid route", "resource server", "facilitator", "facilitator double", "settlement",
         "fault injection", "probe", "check", "family", "unsupported", "incomplete", "devnet", "testnet",
         "matrix", "badge", "MCP"]


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = C.main(list(args))
        except SystemExit as e:
            code = int(e.code or 0)
    return code, out.getvalue(), err.getvalue()


def unsupported_results(d: str) -> None:
    """A results directory with one passing check and one the probe could not grade, nothing failed."""
    with open(os.path.join(d, "resource-server.json"), "w", encoding="utf-8") as f:
        json.dump({"resource": "http://127.0.0.1:4020/paid", "results": [
            {"check": "R1 an unpaid request gets 402", "pass": True, "status": "pass"},
            {"check": "R3 a payment whose /verify fails is not served", "pass": False, "status": "unsupported",
             "detail": {"reason": "the offer names no network the probe grades"}}]}, f)


def options(p: argparse.ArgumentParser) -> set[str]:
    return {s for a in p._actions for s in a.option_strings}


def subparsers(p: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            return dict(a.choices)
    return {}


class FirstRun(unittest.TestCase):
    def test_unsupported_is_neutral_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            unsupported_results(d)
            code, out, _ = run("report", "--dir", d, "--fail-on-error")
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["failed"], 0)

    def test_fail_on_unsupported_restores_the_old_exit(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            unsupported_results(d)
            self.assertEqual(run("report", "--dir", d, "--fail-on-error", "--fail-on-unsupported")[0], 3)
            # a failure still outranks it
            with open(os.path.join(d, "live.json"), "w", encoding="utf-8") as f:
                json.dump({"results": [{"target": "https://f.example.net", "checks": [
                    {"check": "S0 GET /supported answers", "pass": False, "severity": "error"}]}]}, f)
            self.assertEqual(run("report", "--dir", d, "--fail-on-error", "--fail-on-unsupported")[0], 1)

    def test_the_result_reads_incomplete_never_pass(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            unsupported_results(d)
            _, out, _ = run("report", "--dir", d)
            self.assertEqual(json.loads(out)["result"], "incomplete")
            gh = os.path.join(d, "out")
            env = {"X402C_DIR": d, "X402C_FAIL": "true", "X402C_WANT_PROBE": "true", "GITHUB_OUTPUT": gh}
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(C.action_summary(env), 0)
            self.assertEqual(open(gh, encoding="utf-8").read().strip(), "result=incomplete")
            badge = json.load(open(os.path.join(d, "badge.json"), encoding="utf-8"))
            self.assertNotIn("pass", badge["message"])
            self.assertEqual(badge["color"], "lightgrey")

    def test_a_warning_names_each_unsupported_check(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            unsupported_results(d)
            _, _, err = run("report", "--dir", d)
            self.assertIn("warning: unsupported, not graded: R3", err)
            env = {"X402C_DIR": d, "X402C_FAIL": "true", "X402C_WANT_PROBE": "true"}
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                C.action_summary(env)
            self.assertRegex(out.getvalue(), r"::warning title=x402 Conformance::[^\n]*R3 unsupported, not graded")

    def test_every_old_flag_still_works(self) -> None:
        """Every option of the 1.7.0 surface baseline is still accepted, by the parser or its subcommand's runner."""
        base = json.load(open(os.path.join(ROOT, "docs", "compat", "surface-1.7.0.json"), encoding="utf-8"))
        p = C.parser()
        subs = subparsers(p)
        have = options(p) | {o for s in subs.values() for o in options(s)}
        from x402conf.devnet import runner as devnet  # noqa: PLC0415
        src = open(devnet.__file__, encoding="utf-8").read()
        have |= set(re.findall(r'add_argument\("(--[a-z-]+)"', src))
        for section in ("python_cli", "devnet_cli"):
            want = base[section]["options"]
            names = [w if isinstance(w, str) else w.get("name", "") for w in want]
            missing = [n for n in names if n.startswith("-") and n not in have]
            self.assertEqual(missing, [], f"{section}: options of 1.7.0 no longer accepted")
            subs_want = base[section].get("subcommands", [])
            if section == "python_cli":
                self.assertEqual([s for s in subs_want if s not in subs], [], "a 1.7.0 subcommand is gone")

    def test_every_subcommand_takes_json_list_checks_and_timeout(self) -> None:
        for sub in SUBCOMMANDS:
            code, out, err = run(sub, "--list-checks")
            self.assertEqual(code, 0, f"{sub}: {err}")
            doc = json.loads(out)
            self.assertEqual(doc["command"], sub)
            self.assertIsInstance(doc["checks"], list)
        subs = subparsers(C.parser())
        for sub in ("demo", "live", "resource", "offline", "report", "pr-comment"):
            self.assertTrue({"--json", "--list-checks", "--timeout", "--fail-on-unsupported"} <= options(subs[sub]), sub)
        for mod in ("devnet", "parity"):
            src = open(os.path.join(ROOT, "src", "x402conf", mod, "runner.py"), encoding="utf-8").read()
            for flag in ("--json", "--list-checks", "--timeout", "--fail-on-unsupported"):
                self.assertIn(f'"{flag}"', src, f"{mod} lacks {flag}")
        self.assertEqual(run("live", "https://f.example.net", "--timeout", "0")[0], 2)

    def test_the_action_has_no_build_step(self) -> None:
        action = open(os.path.join(ROOT, "action.yml"), encoding="utf-8").read()
        for build in ("npm ci", "npm install", "npx tsc", "tsc -p", "yarn ", "pnpm "):
            self.assertNotIn(build, action, f"the Action builds on the user's runner: {build!r}")
        self.assertIn("action-dist/", action)
        self.assertTrue(os.path.exists(os.path.join(ROOT, "action-dist", "dist", "src", "probe.mjs")))
        self.assertTrue(os.path.exists(os.path.join(ROOT, "action-dist", "THIRD-PARTY-LICENSES")))

    def test_the_glossary_defines_every_front_page_term(self) -> None:
        readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
        glossary = open(os.path.join(ROOT, "docs", "GLOSSARY.md"), encoding="utf-8").read()
        self.assertIn("docs/GLOSSARY.md", readme)
        heads = {h.strip().lower() for h in re.findall(r"(?m)^## (.+)$", glossary)}
        for term in TERMS:
            self.assertIn(term.lower(), readme.lower(), f"{term!r} is not on the front page: drop it from TERMS")
            self.assertTrue(any(term.lower() == h or term.lower() in h.split(" and ") or h.endswith(" " + term.lower())
                                for h in heads),
                            f"docs/GLOSSARY.md has no entry for {term!r}")


if __name__ == "__main__":
    unittest.main()
