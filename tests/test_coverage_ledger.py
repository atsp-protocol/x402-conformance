"""XC-54: the coverage ledger checker catches missing evidence or reason, bad hashes, unknown tasks and hosted coverage."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import coverage_ledger as CL  # noqa: E402


def load() -> dict:
    return json.loads(Path(ROOT, "docs", "coverage-ledger.json").read_text(encoding="utf-8"))


class Ledger(unittest.TestCase):
    def test_real_ledger_passes_and_has_the_required_rows(self):
        ok, msg = CL.check(ROOT)
        self.assertTrue(ok, msg)
        doc = load()
        self.assertGreaterEqual(len(doc["facilitators"]), 80)
        self.assertGreaterEqual(len(doc["chains"]), 17)
        self.assertGreaterEqual(len(doc["languages"]), 7)

    def test_a_row_with_neither_evidence_nor_reason_is_detected(self):
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("kind") == "self-hosted" and r.get("task"))
        row.pop("task")
        bad = CL.problems(doc, ROOT)
        self.assertTrue(any("neither evidence nor task nor out-of-reach reason" in b for b in bad), bad)

    def test_an_evidence_link_whose_hash_does_not_verify_is_detected(self):
        d = tempfile.mkdtemp(prefix="xc54-")
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copy2(os.path.join(ROOT, "proofline.json"), os.path.join(d, "proofline.json"))
        shutil.copytree(os.path.join(ROOT, "evidence", "devnet"), os.path.join(d, "evidence", "devnet"))
        p = Path(d, "evidence", "devnet", "run.json")
        p.write_text(p.read_text() + " ", encoding="utf-8")
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("evidence") == "evidence/devnet")
        self.assertIsNotNone(row)
        bad = CL.problems(doc, d)
        self.assertTrue(any("hash does not verify for run.json" in b for b in bad), bad)

    def test_a_task_id_not_in_proofline_is_detected(self):
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("task"))
        row["task"] = "XC-999999"
        bad = CL.problems(doc, ROOT)
        self.assertTrue(any("is not in proofline.json" in b for b in bad), bad)

    def test_a_hosted_row_marked_covered_by_verify_or_settle_is_detected(self):
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("kind") == "hosted")
        row.pop("reason", None)
        row["evidence"] = "evidence/devnet"
        bad = CL.problems(doc, ROOT)
        self.assertTrue(any("hosted facilitator cannot be marked covered by a /verify or /settle run" in b for b in bad), bad)


if __name__ == "__main__":
    unittest.main()
