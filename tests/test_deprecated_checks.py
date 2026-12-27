"""XC-451: a deprecated check is shown and counted nowhere, in the Python reports too; and the fix texts of R14 and R18 give
one advice."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from x402conf import cli
from x402conf import spec as S
from x402conf import tiers as T

ROOT = Path(__file__).resolve().parent.parent


def row(cid: str, status: str) -> dict[str, Any]:
    return {"check": f"{cid} words", "pass": status == "pass", "status": status, "severity": "error", "detail": {"seen": 1}}


class Deprecated(unittest.TestCase):
    def test_it_is_shown_and_never_counted(self) -> None:
        old = {i: S.retired_for(i) for i in S.CATALOG if S.retired_for(i)}
        self.assertEqual(old, {"R15": "R36", "R28": "R35"})
        self.assertTrue(set(old.values()) <= set(S.CATALOG))
        for status in ("pass", "fail", "unsupported"):
            with self.subTest(status):
                r = cli.make_report("resource-server", "http://127.0.0.1/paid", [row("R0", "pass"), row("R28", status)])
                self.assertEqual((r["summary"]["checks"], r["summary"]["failed"], r["summary"]["unsupported"]), (1, 0, False))
                self.assertEqual(r["summary"]["deprecated"], ["R28"])
                self.assertNotIn("not_applicable", r["summary"])
                self.assertEqual((r["results"][1]["detail"]["found"], r["results"][1]["detail"]["deprecated"]), (status, "R35"))
                with tempfile.TemporaryDirectory() as d:   # the Action's results folder: a report of an older version, too
                    Path(d, "resource-server.json").write_text(json.dumps({"resource": "http://127.0.0.1/paid", "results": [
                        row("R0", "pass"), row("R28", status), row("R15", status)]}), encoding="utf-8")
                    rows = cli.collect(d)
                    self.assertEqual(len(rows), 3, "shown")
                    self.assertEqual([x["id"] for x in rows if x["severity"] == "error" and not x["pass"]], [])
                    self.assertEqual(cli.badge(rows)["message"], "pass 1/1")
                    self.assertEqual(cli.unsupported_ids(rows), [])
                    self.assertEqual(T.results_from_dir(d)["R28"]["status"], "not_applicable")
        counted = cli.make_report("resource-server", "x", [row("R35", "fail")])["summary"]
        self.assertEqual(counted["failed_ids"], ["R35"], "the check that took its place counts")
        full = {i: {"status": "fail" if i in old else "pass"} for i in S.CATALOG}
        self.assertEqual(T.denominator(full, T.TIER2)["failed"], 0, "no row counts it")

    def test_it_keeps_its_place_in_a_rows_counts(self) -> None:
        # the counts of a row add up to the pinned checks that decide a listing (XC-225), and no check of 1.8.0 lost its say
        # (XC-345): a deprecated check is among them, and is never a pass or a failure there
        ids = [i for i in T.pinned_checks() if T.decides_listing(i)]
        old = [i for i in ids if S.retired_for(i)]
        self.assertEqual(sorted(old), ["R15", "R28"])
        for found in ("pass", "warn", "fail", "not_applicable", "not_run"):
            with self.subTest(found):
                full = {i: {"status": found if i in old else "pass"} for i in ids}
                two, one = T.denominator(full, T.TIER2), T.denominator(full, T.TIER1)
                self.assertEqual(two["exercised"] + two["not_applicable"] + two["not_run"], len(ids))
                self.assertEqual(one["exercised"] + one["not_applicable"] + one["needs_self_hosted"], len(ids))
                self.assertEqual((two["failed"], two["passed"]), (0, len(ids) - len(old)), "never a pass or a failure")
                self.assertEqual(two["not_run" if found == "not_run" else "not_applicable"], len(old))
                self.assertEqual((two["catalogue"], one["catalogue"]), (len(ids), len(ids)))


class FixTexts(unittest.TestCase):
    def test_r14_and_r18_give_one_advice(self) -> None:
        text = (ROOT / "docs" / "FIXES.md").read_text(encoding="utf-8")
        part = {i: " ".join(text.split(f"\n## {i}\n", 1)[1].split("\n## ", 1)[0].split()) for i in ("R14", "R18")}
        for i, t in part.items():
            with self.subTest(i):
                self.assertRegex(t, r"ask `/settle` again with the same body")
                self.assertIn("`duplicate_settlement`", t)
                self.assertNotIn("never settle it again", t)
        self.assertIn("name the payment, and make no new offer", part["R14"])   # as XC-458 words it
        self.assertIn("Make no fresh offer beside it", part["R18"])


if __name__ == "__main__":
    os.chdir(ROOT)
    unittest.main()
