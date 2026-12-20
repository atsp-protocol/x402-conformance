"""XC-220: README and the site home point at the matrix and the run-it-yourself guide where the hosted table was."""
from __future__ import annotations

import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class ResultsPointer(unittest.TestCase):
    def test_readme_results_section_links_matrix_and_run_it_yourself(self):
        # The Results section moved, unchanged, from README.md to the full guide it links (XC-292); README links it.
        self.assertIn("docs/GUIDE.md#results", read("README.md"))
        text = read("docs/GUIDE.md")
        start = text.index("\n## Results\n")
        end = text.index("\n## ", start + 1)
        sec = text[start:end]
        self.assertIn("https://atsp-protocol.github.io/x402-conformance/matrix/", sec)
        self.assertIn("docs/RUN-IT-YOURSELF.md", sec)
        self.assertNotIn("Live, 2026-10-20", sec)
        self.assertNotIn("self-hosted columns", sec.lower())
        self.assertNotIn("| facilitator | HTTP | S0 |", sec)
        # the suite's own devnet reference instance may stay
        self.assertIn("self-hosted reference", sec)

    def test_site_home_results_section_links_matrix_and_run_it_yourself(self):
        text = read("docs/site/index.html")
        start = text.index('<h2 id="results">Results</h2>')
        end = text.index('<h3>Devnet, 2026-10-20', start)
        sec = text[start:end]
        self.assertIn('href="matrix/"', sec)
        self.assertIn("docs/RUN-IT-YOURSELF.md", sec)
        self.assertNotIn("Live, 2026-10-20", sec)
        self.assertNotIn("self-hosted columns", sec.lower())
        self.assertNotIn("<table", sec)
        self.assertIn("Devnet, 2026-10-20", text[end:])


if __name__ == "__main__":
    unittest.main()
