"""XC-285: the release gate's ticked items link existing evidence; items 5 and 6 say what evidence they still need."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import release_gate as G  # noqa: E402


class ReleaseGate(unittest.TestCase):
    def test_a_ticked_item_links_existing_evidence(self) -> None:
        its = G.items()
        self.assertEqual(G.problems(), [])
        for it in its:
            if it["ticked"]:
                self.assertTrue(it["evidence"], it["name"])
                for p in it["evidence"]:
                    self.assertTrue(os.path.exists(os.path.join(ROOT, p)), p)
        # a tick that links a file that does not exist is a problem
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs"))
            page = open(os.path.join(ROOT, "docs", "ROADMAP.md"), encoding="utf-8").read()
            page = page.replace("`ts/test/binding.test.ts`", "`ts/test/no-such.test.ts`")
            open(os.path.join(d, "docs", "ROADMAP.md"), "w", encoding="utf-8").write(page)
            self.assertTrue(any("no-such" in p for p in G.problems(d)))

    def test_items_5_and_6_list_their_missing_evidence(self) -> None:
        its = G.items()
        self.assertEqual(len(its), 6)
        for it in its[4:6]:
            self.assertFalse(it["ticked"], it["name"])
            self.assertTrue(len(it["needed"]) > 20, it["name"])


if __name__ == "__main__":
    unittest.main()
