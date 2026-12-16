"""XC-211: matrix_freshness refreshes rows listed through the reusable workflow from x402-conformance-run."""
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
import matrix_freshness as F  # noqa: E402


def row_doc() -> dict:
    return {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay",
            "type": "merchant-paid-api", "repo": "https://github.com/example/example-pay", "languages": ["TypeScript"],
            "chains": ["EVM"], "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.0.0",
            "contact": "@example", "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
            "source_issue": "https://github.com/example/example-pay/issues/1", "evidence": None,
            "tier": "external-verified", "attestation": "matrix/attestations/example-pay.json"}


def run_json(passing: bool = True) -> dict:
    return {"row": "example-pay", "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
            "type": "server", "offer": {}, "version": "1.2.0",
            "results": {"P1": {"status": "pass" if passing else "fail"}}}


def tree() -> str:
    d = tempfile.mkdtemp(prefix="xc211f-")
    os.makedirs(os.path.join(d, "matrix", "rows"))
    os.makedirs(os.path.join(d, "matrix", "attestations"))
    Path(d, "matrix", "rows", "example-pay.json").write_text(json.dumps(row_doc(), indent=1) + "\n")
    return d


class ReusableWorkflow(unittest.TestCase):
    def test_newest_suite_run_is_the_newest_completed_default_branch_run_any_event(self):
        runs = [{"id": 1, "status": "completed", "head_branch": "main", "updated_at": "2026-12-01T00:00:00Z"},
                {"id": 2, "status": "completed", "head_branch": "main", "event": "push",
                 "updated_at": "2026-12-03T00:00:00Z"},
                {"id": 3, "status": "in_progress", "head_branch": "main", "updated_at": "2026-12-04T00:00:00Z"},
                {"id": 4, "status": "completed", "head_branch": "other", "updated_at": "2026-12-05T00:00:00Z"}]
        self.assertEqual(F.newest_suite_run(runs)["id"], 2)

    def test_a_passing_verified_suite_run_updates_the_row_and_attestation(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        row = row_doc()
        facts = {"suite_verified": {"signer": "suite-workflow", "run_json": run_json(True),
                                    "run": "https://github.com/example/example-pay/actions/runs/9001"}}
        note = F.ingest(row, facts, root, "2026-12-15")
        self.assertEqual(note, "attestation verified")
        self.assertEqual((row["version"], row["tier"]), ("1.2.0", "external-verified"))
        att = json.loads(Path(root, "matrix/attestations/example-pay.json").read_text())
        self.assertEqual((att["schema"], att["signer"]), ("x402-conformance.suite-run/1", "suite-workflow"))
        self.assertEqual(json.loads(att["run_json"])["row"], "example-pay")

    def test_a_non_passing_verified_suite_run_leaves_the_row_and_tree_byte_identical(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        row = row_doc()
        before = Path(root, "matrix/rows/example-pay.json").read_bytes()
        facts = {"suite_verified": {"signer": "suite-workflow", "run_json": run_json(False)}}
        note = F.ingest(row, facts, root, "2026-12-15")
        self.assertEqual(note, "")
        self.assertEqual(Path(root, "matrix/rows/example-pay.json").read_bytes(), before)
        self.assertEqual(os.listdir(os.path.join(root, "matrix", "attestations")), [])


if __name__ == "__main__":
    unittest.main()
