"""XC-221: matrix_rows.py --write generates docs/ADOPTION.md's listed-row block and --check fails on edits."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "matrix_rows.py")

def copy_root():
    root = tempfile.mkdtemp()
    for rel in ("docs", "matrix", "evidence", "README.md"):
        src = os.path.join(ROOT, rel)
        dst = os.path.join(root, rel)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    return root

class AdoptionBlock(unittest.TestCase):
    def setUp(self):
        self.root = copy_root()
        self.addCleanup(shutil.rmtree, self.root, True)

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL, *args, "--root", self.root], capture_output=True, text=True)

    def test_write_puts_listed_rows_and_check_passes(self):
        r = self.run_tool("--write")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = open(os.path.join(self.root, "docs", "ADOPTION.md")).read()
        self.assertIn("<!-- adoption-rows:start -->", text)
        self.assertIn("<!-- adoption-rows:end -->", text)
        block = text.split("<!-- adoption-rows:start -->", 1)[1].split("<!-- adoption-rows:end -->", 1)[0]
        self.assertIn("sipiteno", block)
        self.assertIn("a2a-live-node", block)
        self.assertEqual(self.run_tool("--check").returncode, 0)
        hand = "| hand-entry | private report | 1 Dec 2026 |\n"
        text = text.replace("<!-- adoption-rows:start -->", hand + "<!-- adoption-rows:start -->")
        open(os.path.join(self.root, "docs", "ADOPTION.md"), "w").write(text)
        self.assertEqual(self.run_tool("--write").returncode, 0)
        text = open(os.path.join(self.root, "docs", "ADOPTION.md")).read()
        self.assertIn(hand, text)

    def test_check_fails_on_hand_edited_block(self):
        self.assertEqual(self.run_tool("--write").returncode, 0)
        p = os.path.join(self.root, "docs", "ADOPTION.md")
        evil = "| evil | [run](x) | 2099-01-01 |"
        text = open(p).read().replace("| project | CI run | date listed |",
                                      "| project | CI run | date listed |\n" + evil, 1)
        open(p, "w").write(text)
        r = self.run_tool("--check")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("adoption block", r.stdout)

    def test_removed_row_drops_line(self):
        self.assertEqual(self.run_tool("--write").returncode, 0)
        os.remove(os.path.join(self.root, "matrix", "rows", "sipiteno.json"))
        self.assertEqual(self.run_tool("--write").returncode, 0)
        text = open(os.path.join(self.root, "docs", "ADOPTION.md")).read()
        block = text.split("<!-- adoption-rows:start -->", 1)[1].split("<!-- adoption-rows:end -->", 1)[0]
        self.assertNotIn("sipiteno", block)
        self.assertIn("a2a-live-node", block)
        self.assertEqual(self.run_tool("--check").returncode, 0)


    def test_hand_entries_outside_block_are_kept_and_write_is_idempotent(self):
        p = os.path.join(self.root, "docs", "ADOPTION.md")
        hand = "| hand-entry | public statement | 1 Dec 2026 |"
        open(p, "a").write("\n" + hand + "\n")
        self.assertEqual(self.run_tool("--write").returncode, 0)
        first = open(p).read()
        self.assertIn(hand, first)
        self.assertEqual(self.run_tool("--write").returncode, 0)
        self.assertEqual(open(p).read(), first)

if __name__ == "__main__":
    unittest.main()
