"""XC-415: C4 is a model and every text says so; an entry of the catalogue whose tests use nothing of the suite is refused."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_coverage as BC  # noqa: E402
import check_admission as A  # noqa: E402
from x402conf import spec as S  # noqa: E402

SAYS = re.compile(r"grades no client|no check of a client yet|there is no exported check for it yet")
MEANING = ("a client that resumes after a crash between settle and its own record reuses the settled result and does not "
           "sign a second payment for the same job key")
TS, PY = A.tree(str(ROOT), "ts/test", ".ts"), A.tree(str(ROOT), "tests", ".py")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def judged(catalog: dict[str, Any] | None = None, runs: dict[str, str] | None = None,
           ts: dict[str, str] | None = None) -> dict[str, str]:
    return A.hollow(catalog or S.CATALOG, runs or BC.RUNS, ts or TS, PY)


class ModelChecks(unittest.TestCase):
    def test_every_text_that_names_c4_as_a_check_says_that_it_grades_no_client(self) -> None:
        for page, at in (("README.md", "| C | Client"), ("docs/COVERAGE.md", "- **C**: Client"), ("docs/SPEC.md", "| C4 |"),
                         ("docs/GUIDE.md", "- **C4**"), ("docs/FIXES.md", "## C4"), ("docs/MATRIX.md", "C4 grades"),
                         ("docs/ROADMAP.md", "and C4 (a client"), ("docs/RELEASES.md", "**C4**")):
            text = read(page)
            self.assertEqual(text.count(at), 1, (page, at))
            self.assertRegex(" ".join(text[text.index(at):][:420].split()), SAYS, page)
        entry = next(c for c in json.loads(read("agent/catalog.json"))["checks"] if c["id"] == "C4")
        self.assertRegex(entry["title"], SAYS)
        self.assertIn(BC.MODEL, entry["where_it_runs"])
        self.assertIn("grades no client", entry["route"]["needs"])
        self.assertIsNone(entry["route"]["keys"])

    def test_the_id_the_property_and_the_basis_of_c4_are_as_they_were(self) -> None:
        row = next(i for i in json.loads(read("docs/check-ids.json"))["ids"] if i["id"] == "C4")
        self.assertEqual((row["property"], row["basis"], row["profile"], row["status"], row["first_release"]),
                         (MEANING, MEANING, "security-profile", "active", "v1.7.0"))
        self.assertEqual(S.CATALOG["C4"]["basis"], MEANING)

    def test_the_gate_refuses_an_entry_whose_test_files_touch_nothing_of_the_suite(self) -> None:
        bare = {**BC.RUNS, "C4": "`node --test` on `ts/test/c4-resume.test.ts`"}   # as it stood until this task
        self.assertEqual(list(judged(runs=bare)), ["C4"])
        self.assertIn("ts/test/c4-resume.test.ts", judged(runs=bare)["C4"])
        # a name of the suite in a comment is no use of it
        named = {**TS, "ts/test/c4-resume.test.ts": '// see "../src/probe.js"\n' + TS["ts/test/c4-resume.test.ts"]}
        self.assertEqual(list(judged(runs=bare, ts=named)), ["C4"])
        self.assertEqual(A.main(["--check"]), 0)

    def test_the_gate_refuses_an_entry_whose_test_title_is_in_no_test_file(self) -> None:
        for ref in ("ts:C2 a test that nobody wrote", "py:tests.test_live.Live.test_that_nobody_wrote", "ts:"):
            planted = {**S.CATALOG, "C2": {**S.CATALOG["C2"], "controls": [ref]}}
            got = judged(planted)
            self.assertEqual(list(got), ["C2"], ref)
            self.assertIn("no test file holds the test it names", got["C2"])

    def test_a_model_stands_only_with_the_fixed_words_and_c4_is_the_only_one(self) -> None:
        self.assertEqual([i for i, label in BC.RUNS.items() if BC.MODEL in label], ["C4"])
        lazy = {**BC.RUNS, "C2": f"{BC.MODEL}: {BC.RUNS['C2']}"}   # the words are no way round the gate for a real check
        self.assertEqual(list(judged(runs=lazy)), ["C2"])

    def test_every_other_entry_of_the_catalogue_passes_the_gate(self) -> None:
        self.assertEqual(judged(), {})
        self.assertGreater(len(S.CATALOG), 100)

    def test_the_admission_page_says_what_the_gate_cannot_see(self) -> None:
        page = " ".join(read("docs/CHECK-ADMISSION.md").split())
        self.assertIn(f'"{BC.MODEL}"', page)
        self.assertIn("It sees that the code is used, not what for", page[page.index("**What the gate cannot judge:**"):])


if __name__ == "__main__":
    unittest.main()
