"""XC-408: R20d is registered as a warning that decides no listing, and its proposal says what it does not claim."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from x402conf import spec as S

ROOT = Path(__file__).resolve().parent.parent


def words(path: str) -> str:
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class FirstCharge(unittest.TestCase):
    def test_the_catalogue_the_register_and_the_fixes_hold_r20d_as_a_warning(self) -> None:
        entry = S.CATALOG["R20d"]
        self.assertEqual((entry["profile"], entry["listing"]), ("resilience", False))
        self.assertEqual((len(entry["controls"]), len(entry["faulty"])), (2, 2))
        ids = {i["id"]: i for i in json.loads((ROOT / "docs/check-ids.json").read_text(encoding="utf-8"))["ids"]}
        got = [ids["R20d"][k] for k in ("profile", "listing", "status")]
        self.assertEqual(got, ["resilience", False, "active"])
        self.assertNotEqual(ids["R20d"]["basis"], ids["R20b"]["basis"])
        fix = re.search(r"(?ms)^## R20d\n(.*?)^## ", (ROOT / "docs/FIXES.md").read_text(encoding="utf-8"))
        assert fix is not None
        for part in ("**What failed.**", "**Why it matters.**", "**How to fix it.**", "It is a warning"):
            self.assertIn(part, fix[1])

    def test_the_proposal_says_that_the_specification_has_no_rule_and_where_to_object(self) -> None:
        text = words("docs/proposals/checks/R20d.md")
        self.assertIn("I found no rule on a payment that is sent again after a verification without an answer", text)
        self.assertIn("breaks no rule of the specification", text)
        self.assertIn("## Where to object https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml",
                      text)
        self.assertIn("reported as a warning", text)


if __name__ == "__main__":
    unittest.main()
