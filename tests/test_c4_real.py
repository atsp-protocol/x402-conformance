"""XC-416: C4 grades a client. The command lists it and runs it, no text says any more that it grades none, and the page
says what it does not show. The check's own tests are ts/test/c4-resume.test.ts and ts/test/c4-resume-limits.test.ts."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_coverage as BC  # noqa: E402
import open_cells  # noqa: E402

TS = ROOT / "ts"
CLI, CLIENT = TS / "dist" / "src" / "cli.js", TS / "dist" / "test" / "command-client.js"
# What the texts said while C4 was a model (XC-415).
OLD = re.compile(r"grades no\s+client|no check of a client yet|no exported check for it yet|checks all but C4"
                 r"|no client can be given to it", re.I)
# The records of what was: the changelog, the contract, the notes of a release, the change note of the task that said it.
RECORDS = ("CHANGELOG.md", "proofline.json", "docs/VV.md", "docs/INTERDEPENDENCY.md", "docs/proposals/", "changes/", "tests/",
           "evidence/", "docs/site/matrix/")


def built() -> None:
    """The TypeScript package, built here when it is not: no other test has to have run before this one."""
    if CLI.is_file() and CLIENT.is_file():
        return
    for command in (["npm", "ci", "--no-audit", "--no-fund"], ["npm", "run", "build"]):
        subprocess.run(command, cwd=TS, check=True, capture_output=True, timeout=600)


def client(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["node", str(CLI), "client", *args], capture_output=True, text=True, timeout=240)


def c4(fault: str = "") -> dict[str, Any]:
    doc = json.loads(client("--start", f'node "{CLIENT}" {fault}'.strip()).stdout)
    return next(r for r in doc["results"] if r["check"].startswith("C4 "))


class C4(unittest.TestCase):
    def test_the_client_command_lists_and_runs_c4(self) -> None:
        built()
        listed = json.loads(client("--list-checks", "--json").stdout)
        self.assertIn("C4", [c["id"] for c in listed["checks"]])
        good, bad = c4(), c4("C4")
        self.assertEqual(good["status"], "pass", good)
        self.assertRegex(good["detail"]["outcome"], "^recovered: ")
        self.assertEqual(good["detail"]["second_order"], "a second, separate order was paid for")
        self.assertEqual(bad["status"], "fail", bad)
        self.assertEqual(bad["detail"]["settlements"], 2)
        self.assertRegex(bad["fix"], "#c4$")
        help_text = " ".join(client("--help").stdout.split())
        for name in ("X402_JOB", "X402_STATE_DIR"):
            self.assertIn(name, help_text)

    def test_no_text_says_any_more_that_c4_grades_no_client_and_the_list_of_models_is_empty(self) -> None:
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
        said = []
        for rel in tracked:
            if rel.startswith(RECORDS) or not rel.endswith((".md", ".json", ".js", ".py", ".ts", ".html", ".yml", ".txt")):
                continue
            text = (ROOT / rel).read_text(encoding="utf-8")
            said += [f"{rel}: {m[0]}" for m in OLD.finditer(text) if "C4" in text[max(0, m.start() - 400):m.end() + 200]]
        self.assertEqual(said, [])
        self.assertEqual([i for i, where in BC.RUNS.items() if BC.MODEL in where], [])
        self.assertNotIn("C4", open_cells.REASONS)
        self.assertIn("x402conf-svm client", BC.RUNS["C4"])
        self.assertIn("Today there is none.", (ROOT / "docs" / "CHECK-ADMISSION.md").read_text(encoding="utf-8"))
        # the matrix's client run does not change, and says why
        matrix = " ".join((ROOT / "docs" / "MATRIX.md").read_text(encoding="utf-8").split())
        self.assertIn("C4 and R20b are not run by a client run", matrix)
        self.assertIn("C4 needs a client that can be ended and started again as a program", matrix)

    def test_the_page_says_what_c4_does_not_show(self) -> None:
        text = (ROOT / "docs" / "FIXES.md").read_text(encoding="utf-8")
        page = " ".join(text[text.index("## C4\n"):].split("\n## ")[0].split())
        for said in ("A client that looks its payment up on the chain has no chain here: it passes only by refusing.",
                     "A client that signed and was ended before it sent is not tried.",
                     "with a seller that does not offer the extension a saved id does not help",
                     "Make the id for the ORDER",
                     "an id made from the address alone gets the first order's answer for a second, separate one"):
            self.assertIn(said, page)
        self.assertNotRegex(page, r"\bviolat|\bnon-?compliant|\bMUST\b", "no clause asks a client to keep a record")


if __name__ == "__main__":
    unittest.main()
