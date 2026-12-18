"""The README's top link line names one way to get listed (owner, 17 Dec 2026): 'Get listed' (the get-listed page) and
'Get your project listed' (docs/MATRIX.md#rerun-or-get-listed) stood side by side, two labels for one purpose."""
from __future__ import annotations

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ReadmeListingLink(unittest.TestCase):
    def test_the_top_link_line_has_one_listing_link(self) -> None:
        lines = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read().splitlines()
        nav = next(ln for ln in lines if "**[Conformance matrix](" in ln)
        labels = re.findall(r"\*\*\[([^\]]+)\]\(", nav)
        listed = [x for x in labels if "listed" in x.lower()]
        self.assertEqual(listed, ["Get listed"], labels)
        self.assertIn("(https://atsp-protocol.github.io/x402-conformance/get-listed/)", nav)


if __name__ == "__main__":
    unittest.main()
