"""A test that goes over the whole tree reads our files alone: what a neighbour has installed in there changes nothing."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

from tests import test_buyer_pages as B
from tests import test_model_server_pages as M
from tests.our_files import our_files

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import interdeps  # noqa: E402

# what the README of an installed package may say: each line is a fault where a page of ours has it
THEIRS = ("See the examples directory for complete examples.\n\n    node server.js --start \"python examples/nowhere.py\"\n\n"
          "Copy hardened-server.ts.\n")


class OurFiles(unittest.TestCase):
    def test_an_installed_package_in_the_tree_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for page in ("README.md", "examples/fastapi/README.md", "docs/a/b.md"):
                (root / page).parent.mkdir(parents=True, exist_ok=True)
                (root / page).write_text("a page of ours\n", encoding="utf-8")

            def seen() -> list[list[object]]:
                return [sorted(our_files(root)), B.pages(d), B.started(d), B.faults(d), M.pages(d), M.offers(d),
                        interdeps.tracked(d)]
            before = seen()
            self.assertEqual(len(before[0]), 3)
            # a Python environment by any name, the packages of npm, a build
            for at in ("examples/fastapi/.venv", "examples/flask/an-environment", "docs/a/node_modules", "examples/next/.next"):
                page = root / at / "lib/python3.12/site-packages/x402-2.32.0.dist-info/README.md"
                page.parent.mkdir(parents=True)
                page.write_text(THEIRS, encoding="utf-8")
                if "node_modules" not in at and ".next" not in at:
                    (root / at / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
            self.assertEqual(seen(), before)
            # the control: the same text in a page of ours is found
            (root / "docs/theirs.md").write_text(THEIRS, encoding="utf-8")
            self.assertEqual(len(seen()[0]), 4)
            self.assertNotEqual([B.faults(d), M.offers(d)], [before[3], before[5]])

    def test_no_test_walks_the_whole_tree_in_a_way_of_its_own(self) -> None:
        own = re.compile(r"os\.walk\((?:str\()?ROOT\)|\bROOT\.(?:rglob\(|glob\(\s*f?[\"']\*\*)"
                         r"|os\.walk\(root\):\n\s+dirs\[:\] = \[d for d in dirs if d not in")
        files = sorted((ROOT / "tests").glob("*.py"))
        self.assertGreater(len(files), 100)
        found = [f.name for f in files if own.search(f.read_text(encoding="utf-8"))]
        self.assertEqual(found, ["test_our_files.py"], "this file's own planted lines, and no other")
        for wrong in ("for a, b, c in os.walk(ROOT):", "for p in ROOT.glob('**/*.md'):", "sorted(ROOT.rglob('*'))"):
            self.assertRegex(wrong, own)


if __name__ == "__main__":
    unittest.main()
