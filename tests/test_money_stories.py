"""XC-460: examples/payment-record for FastAPI meets the stories in which money gets lost, from the same file as every other
shop: ts/test/money-stories.test.ts, which needs an interpreter with the packages of that example."""
from __future__ import annotations

import os
import subprocess
import unittest

from tests.test_payment_record import TS, python_with_x402

FILE = os.path.join(TS, "dist", "test", "money-stories.test.js")


class Record(unittest.TestCase):
    def test_the_fastapi_record_meets_the_stories(self) -> None:
        self.assertTrue(os.path.exists(FILE), "build ts/ first: cd ts && npm ci && npm run build")
        env = {**os.environ, "X402_EXAMPLE_PYTHON": python_with_x402(), "STORIES_ONLY": "payment record, FastAPI"}
        p = subprocess.run(["node", "--test", "--test-force-exit", "--test-reporter", "tap", FILE], env=env, cwd=TS,
                           capture_output=True, text=True, timeout=800)
        self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-4000:])
        self.assertIn("ok 1 - every shop is right in every story, or fails the rows it declares and no other", p.stdout)
        self.assertRegex(p.stdout, r"(?m)^# pass (?:[4-9]|\d\d)$")


if __name__ == "__main__":
    unittest.main()
