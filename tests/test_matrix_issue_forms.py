"""Two forms that users sent and that the check answered wrongly: one filed through the API had no label, so nothing answered
it; one chose 'mainnet-only', gave a testnet endpoint and was called valid. The workflow's condition is read from its file."""
from __future__ import annotations

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix_rows as MR  # noqa: E402
import test_matrix_rows as TMR  # noqa: E402

PAID = "https://pay.example/ondemand/test"
RUN = "- [X] Optitransfer may run the suite against the endpoint or package named here, by arrangement"


def workflow() -> str:
    with open(os.path.join(ROOT, ".github", "workflows", "matrix-row.yml"), encoding="utf-8") as f:
        return f.read()


class Contradiction(unittest.TestCase):
    def bad(self, **over: str) -> list[str]:
        return MR.from_issue(TMR.body(**{"Environments you offer": "mainnet-only", **over}), TMR.ISSUE, "2026-12-25")[2]

    def test_mainnet_only_beside_a_testnet_endpoint_is_sent_back_with_both_ways_out(self) -> None:
        said = [b for b in self.bad(**{"Testnet endpoint URL (if any)": PAID}) if "mainnet-only" in b]
        self.assertEqual(len(said), 1, said)
        self.assertIn("choose 'testnet'", said[0])
        self.assertIn("leave 'Testnet endpoint URL (if any)' empty", said[0])

    def test_mainnet_only_beside_a_maintainer_run_is_sent_back(self) -> None:
        said = [b for b in self.bad(**{"Maintainer run": RUN}) if "mainnet-only" in b]
        self.assertEqual(len(said), 1, said)
        self.assertIn("untick 'Maintainer run'", said[0])

    def test_mainnet_only_alone_and_a_testnet_endpoint_alone_stay_as_they_were(self) -> None:
        self.assertEqual(self.bad(), [])
        self.assertEqual(MR.from_issue(TMR.body(**{"Testnet endpoint URL (if any)": PAID}), TMR.ISSUE, "2026-12-25")[2], [])


class WhatIsTested(unittest.TestCase):
    def test_an_mcp_tool_with_an_endpoint_is_told_what_the_row_is_about(self) -> None:
        row = MR.from_issue(TMR.body(**{"Type": "MCP tool", "Testnet endpoint URL (if any)": PAID}), TMR.ISSUE, "2026-12-25")[0]
        self.assertIn("merchant / paid API", MR.two_things(row))
        self.assertNotIn("pay.example", MR.two_things(row))   # the sender's own text stays out of our comment

    def test_the_sentence_reaches_the_comment(self) -> None:
        self.assertTrue(MR.two_things({"type": "mcp-tool", "testnet_endpoint": PAID}).startswith("One thing to look at:"))
        text = workflow()
        self.assertIn("""grep '^One thing to look at:' "$RUNNER_TEMP/result.md" || true""", text)
        self.assertIn("once it's merged.${note:+ $note}", text)

    def test_other_rows_are_told_nothing(self) -> None:
        for over in ({"Type": "MCP tool"}, {"Testnet endpoint URL (if any)": PAID},
                     {"Type": "merchant / paid API", "Testnet endpoint URL (if any)": PAID}):
            row = MR.from_issue(TMR.body(**over), TMR.ISSUE, "2026-12-25")[0]
            self.assertEqual(MR.two_things(row), "", over)


class NoLabel(unittest.TestCase):
    def test_a_form_without_its_label_is_checked_and_gets_the_label(self) -> None:
        text = workflow()
        cond = re.search(r"    if: >-\n((?:      .*\n)+)", text)
        assert cond
        said = " ".join(cond.group(1).split())
        self.assertIn("startsWith(github.event.issue.title, 'Matrix row')", said)
        self.assertIn("contains(github.event.issue.body, '### Networks (CAIP-2 ids)')", said)
        self.assertIn("github.event.issue.state == 'open'", said)
        self.assertIn('gh issue edit "$ISSUE" --add-label matrix-row', text)
        self.assertLess(text.index("--add-label matrix-row\n"), text.index("- name: Check the issue"))

    def test_the_words_the_condition_looks_for_are_the_forms_own(self) -> None:
        with open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "matrix-row.yml"), encoding="utf-8") as f:
            form = f.read()
        self.assertRegex(form, r'title: "?Matrix row')
        self.assertIn(f"label: {MR.LABELS['networks']}", form)
        self.assertEqual(MR.LABELS["networks"], "Networks (CAIP-2 ids)")


if __name__ == "__main__":
    unittest.main()
