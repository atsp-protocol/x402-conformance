"""XC-224-AC04 as signed: the README's counts line names no unsigned addendum, also while a proposal is pending (17 Dec
2026: the XC-254 proposal on main made the line say 'proposed in unsigned addenda (XC-254)' and the signed check failed).
The pending proposals are named in docs/VV.md's 'At a glance' line instead."""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import interdeps  # noqa: E402


class CountsLine(unittest.TestCase):
    """With a real proposal pending the tree itself is checked; with none pending (right after a fold) a temporary copy
    of the tree gets one fixture proposal, so the test neither fails for lack of a proposal nor passes on nothing."""

    @classmethod
    def setUpClass(cls):
        root = ROOT
        if not interdeps.contract_state(ROOT)["proposed"]:
            cls._tmp = tempfile.mkdtemp()
            root = os.path.join(cls._tmp, "repo")
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "node_modules", "dist", ".venv*", "__pycache__"))
            shutil.copy(os.path.join(ROOT, "tests", "fixtures", "proposal-xc990-fixture.json"),
                        os.path.join(root, "docs", "proposals", "contract-addendum-xc990-fixture.json"))
        cls.blocks = interdeps.render_blocks(root)
        cls.proposed = interdeps.contract_state(root)["proposed"]

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "_tmp", None):
            shutil.rmtree(cls._tmp, ignore_errors=True)

    def test_there_is_a_pending_proposal_to_test_with(self):
        self.assertTrue(self.proposed, "no unsigned addendum under docs/proposals: this test would not test anything")

    def test_the_readme_counts_line_names_no_unsigned_addendum(self):
        line = self.blocks[("README.md", "counts")]
        self.assertNotIn("unsigned addend", line)
        for x in self.proposed:
            self.assertNotIn(x, line)

    def test_the_pending_proposals_are_named_in_vv_at_a_glance(self):
        vv = [v for k, v in self.blocks.items() if k[0] == "docs/VV.md"]
        self.assertTrue(any(all(x in v for x in self.proposed) and "unsigned addend" in v for v in vv), vv)


if __name__ == "__main__":
    unittest.main()
