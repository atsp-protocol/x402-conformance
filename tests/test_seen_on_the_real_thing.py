"""XC-444: a check that comes from a finding is run once on the published version that has it, and the record says so."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_admission as A  # noqa: E402

RECORDS: dict[str, Any] = json.loads((ROOT / A.SEEN).read_text(encoding="utf-8"))["checks"]


class Records(unittest.TestCase):
    def test_the_first_three_checks_have_a_record(self) -> None:
        for cid in ("C7", "R35", "S1"):
            self.assertIn(cid, RECORDS)
            self.assertIsNone(A.unseen(str(ROOT), cid, RECORDS[cid]), cid)
        self.assertTrue(any("not_run" not in r for r in RECORDS.values()), "one at least was really run")

    def test_each_run_names_package_version_hash_case_reason_and_day(self) -> None:
        for cid, rec in RECORDS.items():
            for name in A.RUNS_ASKED if "not_run" not in rec else ():
                for key in ("package", "version", "integrity", "case", "reason", "day", "output"):
                    planted = copy.deepcopy(rec)
                    planted[name][key] = " "
                    self.assertIn(key, A.unseen(str(ROOT), cid, planted) or "", f"{cid} {name} without {key}")


class Refused(unittest.TestCase):
    def refused(self, change: Any) -> str:
        rec = copy.deepcopy(RECORDS["C7"])
        change(rec)
        return A.unseen(str(ROOT), "C7", rec) or ""

    def test_red_for_another_reason(self) -> None:
        # the colour is right, the reason isn't: the output fails, and not with these words
        self.assertIn("does not hold the reason", self.refused(lambda r: r["red"].update(reason="the client paid twice")))
        green, red = RECORDS["C7"]["green"]["output"], RECORDS["C7"]["red"]["output"]
        self.assertIn("did not fail", self.refused(lambda r: r["red"].update(output=green, reason='"status": "pass"')))
        self.assertIn("green run failed", self.refused(lambda r: r["green"].update(output=red, reason='"status"')))
        self.assertIn("is not there", self.refused(lambda r: r["red"].update(output="evidence/nowhere.json#C7.red")))
        self.assertIn("is not there", self.refused(lambda r: r["red"].update(output="../secret.json#C7.red")))

    def test_without_the_sound_case(self) -> None:
        self.assertIn("no sound run", self.refused(lambda r: r.pop("sound")))
        self.assertIn("same package and version", self.refused(lambda r: r["sound"].update(version="9.9.9")))

    def test_not_run_without_a_why(self) -> None:
        for why in ("", "  ", "not run", None, 5):
            self.assertIn("not why", A.unseen(str(ROOT), "S1", {"not_run": why}) or "", why)
        both = {"not_run": "a contract, it needs a chain of its own", "red": {}}
        self.assertIn("not why", A.unseen(str(ROOT), "S1", both) or "")
        self.assertIn("no record", A.unseen(str(ROOT), "S1", None) or "")


class Admission(unittest.TestCase):
    def lacks(self, proposal: str, records: dict[str, Any]) -> str:
        """What the gate says of the part 'real thing' for one new check whose proposal and records are planted."""
        real = A.read

        def read(root: str, rel: str) -> str | None:
            if rel == f"{A.PROPOSALS}/R35.md":
                return proposal
            return json.dumps({"checks": records}) if rel == A.SEEN else real(root, rel)
        _, new = A.new_checks(str(ROOT))
        one = new.get("R35") or A.check_ids.current_catalog(str(ROOT))["R35"]
        with mock.patch.object(A, "read", read), mock.patch.object(A, "new_checks", lambda root: ("v0", {"R35": one})):
            import datetime
            return A.run(str(ROOT), datetime.date(2027, 1, 1))[1]["R35"].get("real thing", "")

    def test_a_check_from_a_finding_needs_its_record(self) -> None:
        yes = "# R35\n\nComes from a finding: yes.\n"
        self.assertIn("no record of it", self.lacks(yes, {}))
        self.assertEqual(self.lacks(yes, {"R35": RECORDS["R35"]}), "")
        self.assertEqual(self.lacks("# R35\n\nComes from a finding: no.\n", {}), "")

    def test_the_proposal_has_to_say_it(self) -> None:
        for text in ("# R35\n", "Comes from a finding: maybe.\n", "Comes from a finding: yes.\nComes from a finding: no.\n"):
            self.assertIn("does not say", self.lacks(text, {"R35": RECORDS["R35"]}), text)


class Page(unittest.TestCase):
    def test_the_page_says_the_rule(self) -> None:
        page = " ".join((ROOT / "docs" / "CHECK-ADMISSION.md").read_text(encoding="utf-8").split())
        for part in ("right in its words and empty in its cases", "the reason is compared, not the colour", "a mended version",
                     "accepted by the untouched version", "red in N of M tries", "counts as no cover",
                     "The checks of the suite that aren't public are held to the same rule",
                     "names no fault that isn't public"):
            self.assertIn(part, page)


if __name__ == "__main__":
    unittest.main()
