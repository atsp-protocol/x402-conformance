"""XC-398: what the texts say of a payment that is sent again and answered from the record of its one settlement."""
from __future__ import annotations

import json
import os
import re
import unittest

from x402conf import spec as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# R28 at 1.8.0 and 2.0.0
PUBLISHED = ("one signed payment is one grant: concurrent requests carrying the identical PAYMENT-SIGNATURE are served at "
             "most once and reach /settle at most once (the payment-identifier extension is not required)")

def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def fix(check: str) -> str:
    m = re.search(rf"^## {check}\n(.*?)(?=^## |\Z)", read("docs/FIXES.md"), re.S | re.M)
    assert m is not None
    return " ".join(m.group(1).replace("*", "").split())


class StoredAnswer(unittest.TestCase):
    def test_the_fixes_of_r2_and_r35_state_the_three_conditions_and_the_advice(self) -> None:
        for check in ("R2", "R35"):
            for part in ("Three things hold together then: no further `/settle` call was made for a copy",
                         "every served copy carries a `PAYMENT-RESPONSE` that names the one settlement",
                         "every served body is byte for byte the first one",
                         "Whoever holds the signed payment can get the answer again", "let the stored answer end after a time",
                         "bind the record to the request", "an answer that carries a time or a counter shows it"):
                self.assertIn(part, fix(check), check)
        self.assertIn("Deprecated. [R35](#r35) takes its place", fix("R28"))

    def test_the_register_has_a_row_for_r2_and_for_r28_that_names_its_test_and_no_project(self) -> None:
        lines = [x for x in read("docs/FALSE-POSITIVES.md").splitlines() if "XC-398" in x]
        rows = [[c.strip() for c in x.split("|")[1:-1]] for x in lines]
        self.assertEqual([r[1] for r in rows], ["R2", "R28"])
        test = "R2 and R35 pass a server that answers a resent payment from its record"
        self.assertIn(f'test("{test}"', read("ts/test/stored-answer.test.ts"))
        for issue, _check, outcome, holds in rows:
            self.assertIn(test, holds)
            self.assertIn("ts/test/stored-answer.test.ts", holds)
            self.assertTrue(outcome.startswith("fix, "))
            self.assertEqual(issue, "none filed: from a public discussion, 22 Dec 2026")
            self.assertNotRegex(issue + outcome, r"https?://|@|\.(com|io|dev|ai|xyz)\b")

    def test_r28_keeps_its_published_text_and_is_marked_deprecated_and_r35_holds_the_new_rule(self) -> None:
        checks = {c["id"]: c for c in json.loads(read("agent/catalog.json"))["checks"]}
        ids = {e["id"]: e for e in json.loads(read("docs/check-ids.json"))["ids"]}
        code = read("ts/src/same-payment.ts")
        self.assertEqual(S.CATALOG["R28"]["basis"], PUBLISHED)
        self.assertEqual(ids["R28"]["property"], PUBLISHED)
        self.assertIn("are served at most once and settled at most once", code)
        self.assertEqual(S.CATALOG["R28"]["deprecated"], "R35")
        self.assertEqual((ids["R28"]["status"], ids["R35"]["status"]), ("deprecated", "active"))
        self.assertIn("R35", json.dumps(checks["R28"]), "the catalogue names what follows it")
        self.assertRegex(read("CHANGELOG.md"), r"R28[^\n]*deprecated[^#]*R35 takes its place")
        self.assertIn("each served copy is the stored answer that names that settlement", str(S.CATALOG["R35"]["basis"]))
        self.assertEqual((S.CATALOG["R35"]["profile"], S.CATALOG["R35"]["listing"]), ("security-profile", False))
        self.assertTrue(os.path.exists(os.path.join(ROOT, "docs/proposals/checks/R35.md")))


if __name__ == "__main__":
    unittest.main()
