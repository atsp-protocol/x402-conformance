"""The comment that the Action writes on a pull request says 'x/y checks pass'. It counted every row that had not failed as
passed: a check that had nothing to look at too, while the job summary beside it said 'nothing to grade'."""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest

from x402conf import cli

P1 = "P1 an unpaid GET answers HTTP 402 (V2 HTTP transport)"
P9 = "P9 the bazaar discovery info in the 402 validates against the schema next to it"


def comment(checks: list[dict]) -> str:
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "resource-402.json"), "w", encoding="utf-8") as f:
            json.dump({"results": [{"target": "http://127.0.0.1/paid", "checks": checks}]}, f)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.action_summary({"X402C_DIR": d, "X402C_WANT_402": "true", "X402C_FAIL": "false"})
        with open(os.path.join(d, "pr-comment.md"), encoding="utf-8") as f:
            return f.read()


class Comment(unittest.TestCase):
    def test_a_check_with_nothing_to_grade_is_not_counted_as_passed(self) -> None:
        passed = {"check": P1, "pass": True, "severity": "error", "detail": {}}
        idle = {"check": P9, "pass": False, "severity": "warning", "status": "not_applicable",
                "detail": {"reason": "the 402 carries no bazaar extension"}}
        said = comment([passed, idle])
        self.assertIn("1/2 checks pass. 1 had nothing to grade.", said)
        self.assertNotIn("2/2 checks pass", said)
        # and where every check passed, the line is what it was
        self.assertIn("1/1 checks pass.", comment([passed]))
        self.assertNotIn("nothing to grade", comment([passed]))
        # a failed check is neither passed nor idle
        failed = {"check": P9, "pass": False, "severity": "error", "detail": {"error": "does not validate"}}
        self.assertIn("1/2 checks pass.", comment([passed, failed]))
        self.assertNotIn("had nothing to grade", comment([passed, failed]))


if __name__ == "__main__":
    unittest.main()
