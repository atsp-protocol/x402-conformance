"""XC-485: the reference facilitator, run once with everything that fits it: no red line, no warning of ours, and each check
that does not apply says why. The shops, the client and the tool stand in ts/test/sound-projects.test.ts."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import unittest
from typing import Any

from tests.test_facilitator_command import DOUBLE, ENV, ROOT, free_port

SVM_DOUBLE = os.path.join(ROOT, "tests", "facilitator_svm_double.py")


def run(*args: str) -> tuple[int, dict[str, Any], str]:
    p = subprocess.run([sys.executable, "-m", "x402conf", *args], env=ENV, cwd=ROOT, capture_output=True,
                       text=True, timeout=240)
    if not p.stdout.startswith("{"):
        raise AssertionError(p.stderr[-2000:])
    return p.returncode, json.loads(p.stdout), p.stderr


class Facilitator(unittest.TestCase):
    def green(self, doc: dict[str, Any], rc: int, err: str, passed: set[str]) -> None:
        # the offline run writes a status where a check is neither passed nor failed
        rows = [{"status": "pass" if r["pass"] else "fail", **r} for r in doc["results"]]
        self.assertEqual([(r["check"], r.get("detail")) for r in rows if r["status"] in ("fail", "unsupported")], [])
        self.assertEqual(doc.get("warnings", []), [])
        for r in rows:
            if r["status"] in ("not_applicable", "not_run"):
                detail = r.get("detail")
                self.assertGreater(len(str(detail.get("reason", "") if isinstance(detail, dict) else detail)), 20, r["check"])
        self.assertEqual(passed - {r["check"].split()[0] for r in rows if r["status"] == "pass"}, set())
        self.assertEqual(rc, 0, err[-800:])

    def test_the_reference_is_green_in_everything_that_fits_it(self) -> None:
        with self.subTest("in one process: every offline check of the suite"):
            rc, doc, err = run("demo", "--json")
            self.green(doc, rc, err, {"S3", "F1", "F2", "F3", "F7", "F8", "F9", "F14a", "F20"})
        for chain, double, more in (("Base Sepolia", DOUBLE, {"F4", "F14a", "F20"}),
                                    ("Solana devnet", SVM_DOUBLE, {"F21", "F22"})):
            with self.subTest(f"over HTTP on {chain}, started by the command, with a chain of its own to ask"):
                port = free_port()
                start = f"PORT={port} exec {shlex.quote(sys.executable)} {shlex.quote(double)}"
                rc, doc, err = run("facilitator", "--start", start, "--url", f"http://127.0.0.1:{port}")
                self.green(doc, rc, err, more | {"S3", "F1", "F2", "F3", "F5", "F7", "F8", "F12", "F14", "F15", "F16", "F24"})
                self.assertTrue(doc["complete"])


if __name__ == "__main__":
    unittest.main()
