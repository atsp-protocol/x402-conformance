"""XC-403: R33 is registered as a warning that decides no listing, its proposal says how the specification was read, and no
text of the check names a service."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from x402conf import spec as S

ROOT = Path(__file__).resolve().parent.parent


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def fix_text() -> str:
    m = re.search(r"(?ms)^## R33\n(.*?)^## ", read("docs/FIXES.md"))
    assert m is not None
    return m[1]


class RefusedOrder(unittest.TestCase):
    def test_the_catalogue_the_register_and_the_fixes_hold_r33_as_a_warning(self) -> None:
        entry = S.CATALOG["R33"]
        self.assertEqual((entry["profile"], entry["listing"]), ("resilience", False))
        self.assertEqual((len(entry["controls"]), len(entry["faulty"])), (2, 2))
        ids = {i["id"]: i for i in json.loads(read("docs/check-ids.json"))["ids"]}
        self.assertEqual([ids["R33"][k] for k in ("profile", "listing", "status")], ["resilience", False, "active"])
        self.assertNotEqual(ids["R33"]["basis"], ids["R15"]["basis"])
        for part in ("**What failed.**", "**Why it matters.**", "**How to fix it.**", "It is a warning"):
            self.assertIn(part, fix_text())

    def test_the_proposal_says_how_the_specification_was_read_and_where_to_object(self) -> None:
        text = " ".join(read("docs/proposals/checks/R33.md").split())
        self.assertIn("It does not say whether a refusal with a 4xx is a completion", text)
        self.assertIn("breaks no rule that I can point to", text)
        self.assertIn("reported as a warning", text)
        self.assertIn("## Where to object https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml",
                      text)

    def test_no_text_of_the_check_names_a_service(self) -> None:
        rows = [line for page in ("docs/SPEC.md", "ts/README.md", "docs/COVERAGE.md", "docs/ARCHITECTURE.md")
                for line in read(page).splitlines() if "R33" in line]
        texts = [read("docs/proposals/checks/R33.md"), read("ts/src/refused-order.ts"), fix_text(), *rows,
                 json.dumps(S.CATALOG["R33"])]
        note = ROOT / "changes" / "xc-403.md"   # its text moves into CHANGELOG.md at the release
        if note.is_file():
            texts.append(note.read_text(encoding="utf-8"))
        for text in texts:
            hosts = set(re.findall(r"https?://([^/\s)\"']+)", text))
            self.assertLessEqual(hosts, {"github.com"})
            self.assertNotRegex(text, r"(?i)\bcolony\b|\bmoltbook\b|\b(two|19|nineteen) services\b")


if __name__ == "__main__":
    unittest.main()
