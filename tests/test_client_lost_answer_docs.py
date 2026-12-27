"""XC-438: C13 on the command line, and what its texts say and don't."""
from __future__ import annotations

import unittest
from pathlib import Path

from tests.test_client_terms_docs import CLIENT, client, read

ROOT = Path(__file__).resolve().parent.parent


class C13(unittest.TestCase):
    def test_the_client_command_lists_and_runs_c13(self) -> None:
        self.assertIn("C13", [c["id"] for c in client("--list-checks", "--json")["checks"]])
        rows = {}
        for fault, want in (("", "pass"), (" C13", "fail")):
            said = client("--start", f'node "{CLIENT}"{fault}')["results"]
            rows[want] = next(r for r in said if r["check"].startswith("C13 "))
            self.assertEqual(rows[want].get("status"), want, rows[want])
        self.assertEqual([o["settlements"] for o in rows["fail"]["detail"]["occasions"]], [2, 2])

    def test_the_pages_say_what_it_asks_and_what_it_does_not_show(self) -> None:
        fix = " ".join(read("docs/FIXES.md").split("## C13\n", 1)[1].split("\n## ", 1)[0].split())
        note = "changes/xc-438.md" if (ROOT / "changes/xc-438.md").exists() else "CHANGELOG.md"   # the release moves it
        files = ("docs/USING.md", "docs/proposals/checks/C13.md", note)
        page, proposal, change = (" ".join(read(f).split()) for f in files)
        for text, part in ((fix, "C13 is hardening"), (fix, "send the same one again"),
                           (fix, "looks its payment up on the chain"),
                           (page, "So the stock client passes."), (page, "a payment that was signed and never sent"),
                           (proposal, "which is no fault"), (change, "can turn red with it"), (change, "C4 is unchanged")):
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
