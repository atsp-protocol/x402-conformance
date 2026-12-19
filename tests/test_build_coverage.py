"""XC-285: docs/COVERAGE.md's transport rows are written from the checks each family has released, so a transport whose
checks have shipped is never called planned."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_coverage as B  # noqa: E402


def committed_rows() -> dict[str, str]:
    page = open(os.path.join(ROOT, "docs", "COVERAGE.md"), encoding="utf-8").read()
    a, b = page.find(B.T_BEGIN), page.find(B.T_END)
    assert a >= 0 and b > a, "the transport rows have no markers"
    rows = {}
    for line in page[a:b].splitlines():
        if line.startswith("| ") and not line.startswith("| | covered"):
            label, text = line[2:].rsplit(" |", 1)[0].split(" | ", 1)
            rows[label] = text
    return rows


class TransportRows(unittest.TestCase):
    def test_the_mcp_transport_row_names_x1_and_x2(self) -> None:
        row = committed_rows()["MCP transport (paid MCP tools)"]
        self.assertIn("X1", row)
        self.assertIn("X2", row)
        self.assertNotIn("planned", row)
        self.assertIn("stdio is not graded", row, "the row says what the checks do not cover")

    def test_no_planned_row_for_a_family_with_released_checks(self) -> None:
        rows = committed_rows()
        for label, family, _ in B.TRANSPORTS:
            if family and B.released(ROOT, family):
                self.assertNotIn("planned", rows[label], label)
        # the rule, on a copy where the X family has released nothing: the row says planned, and only then
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs"))
            doc = json.load(open(os.path.join(ROOT, "docs", "check-ids.json"), encoding="utf-8"))
            doc["ids"] = [c for c in doc["ids"] if not str(c.get("id", "")).startswith("X")]
            json.dump(doc, open(os.path.join(d, "docs", "check-ids.json"), "w", encoding="utf-8"))
            self.assertEqual(B.transport_row(d, "MCP transport (paid MCP tools)", "X", "t"),
                             "| MCP transport (paid MCP tools) | no, planned |")
        self.assertEqual(B.main(["--check"]), 0, "docs/COVERAGE.md is current")


if __name__ == "__main__":
    unittest.main()
