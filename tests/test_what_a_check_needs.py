"""agent/catalog.json says for each check that needs more than one route WHAT it needs, and by which option of the command:
a program that reads it can ask its user for the thing. Each option is one that the command's own help names with the check."""
from __future__ import annotations

import importlib
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
coverage = importlib.import_module("build_coverage")
HELP = (ROOT / "ts" / "src" / "cli.ts").read_text(encoding="utf-8")
# checks of an option that needs nothing beside the route: --browser, --retry
SAME_ROUTE = {"R32", "R20"}
PLAIN = "your paid route on loopback, using the double as its facilitator"


class Needs(unittest.TestCase):
    def test_a_check_that_needs_more_than_the_route_says_what_and_by_which_option(self) -> None:
        for check, (what, options) in coverage.BESIDE.items():
            needs = coverage.ROUTES[check]["needs"]
            self.assertIn(what, needs, check)
            self.assertNotEqual(needs, PLAIN, check)
            for option in options:
                self.assertIn(option, needs, check)
                self.assertRegex(HELP, rf"(?m)^\s+(?:--[a-z-]+, )*{option}\b", f"{check}: the help has no {option}")

    def test_no_check_that_the_help_runs_by_an_option_of_its_own_is_left_out(self) -> None:
        """A line of the help that starts with an option and says `also run Rnn` names a check with a need of its own."""
        lines = re.findall(r"(?m)^\s+--[a-z-]+.*?also run (R\d+[a-z]?(?:, R\d+[a-z]?| and R\d+[a-z]?)*)", HELP)
        named = {c for line in lines for c in re.findall(r"R\d+[a-z]?", line)}
        self.assertGreaterEqual(len(named), 8)
        self.assertEqual(named - set(coverage.BESIDE) - SAME_ROUTE, set())


class Pages(unittest.TestCase):
    def test_the_page_an_agent_reads_first_names_the_watch(self) -> None:
        self.assertIn("x402conf watch --url", (ROOT / "tools" / "agent_surface.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
