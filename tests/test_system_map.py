"""XC-223: the system map gate fails on missing code, missing e2e, or an e2e that does not mention the tool."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import system_map  # noqa: E402

MAP = os.path.join(ROOT, "docs", "SYSTEM-MAP.md")


def read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


class Gate(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="xc223-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "docs"))
        os.makedirs(os.path.join(self.root, "tools"))
        os.makedirs(os.path.join(self.root, "tests"))
        shutil.copy2(MAP, os.path.join(self.root, "docs", "SYSTEM-MAP.md"))
        with open(os.path.join(self.root, "docs", "SYSTEM-MAP.md"), encoding="utf-8") as f:
            self.text = f.read()

    def write_tree(self) -> None:
        open(os.path.join(self.root, "tools", "matrix_rows.py"), "w").write("")
        open(os.path.join(self.root, "tests", "test_adoption_block.py"), "w").write("matrix_rows.py\n")
        open(os.path.join(self.root, "tests", "test_matrix_rows.py"), "w").write("")

    def test_check_passes_on_current_tree(self):
        self.assertEqual(system_map.check(ROOT), [])

    def test_gate_fails_on_missing_code_path(self):
        self.write_tree()
        old = "`tools/matrix_rows.py`, `matrix/schema/row.schema.json`"
        new = "`tools/matrix_rows.py`, `tools/nope.py`"
        self.assertIn(old, self.text)
        text = self.text.replace(old, new, 1)
        open(os.path.join(self.root, "docs", "SYSTEM-MAP.md"), "w").write(text)
        bad = system_map.check(self.root)
        self.assertTrue(any("missing code path tools/nope.py" in b for b in bad))

    def test_gate_fails_on_no_end_to_end_test(self):
        self.write_tree()
        old = "| `.github/workflows/matrix-row.yml` |"
        self.assertIn(old, self.text)
        text = self.text.replace(old, "| - |", 1)
        open(os.path.join(self.root, "docs", "SYSTEM-MAP.md"), "w").write(text)
        self.assertTrue(any("names no end-to-end test" in b for b in system_map.check(self.root)))

    def test_gate_fails_on_e2e_without_tool_name(self):
        self.write_tree()
        open(os.path.join(self.root, "tests", "test_adoption_block.py"), "w").write("")
        open(os.path.join(self.root, "tests", "test_matrix_rows.py"), "w").write("")
        open(os.path.join(self.root, "docs", "SYSTEM-MAP.md"), "w").write(read(MAP))
        bad = system_map.check(self.root)
        self.assertTrue(any("does not mention matrix_rows" in b for b in bad))


if __name__ == "__main__":
    unittest.main()
