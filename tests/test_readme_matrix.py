"""README's conformance matrix block (XC-165): it is generated from the committed rows by tools/matrix_rows.py, the
check fails when it is edited by hand, and with no listed project it says so."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import matrix_rows as M  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "matrix_rows.py")


def block_of(text: str) -> str:
    return text[text.index(M.RSTART):text.index(M.REND) + len(M.REND)]


class ReadmeBlock(unittest.TestCase):
    def test_the_committed_block_equals_the_generator(self) -> None:
        rows, problems = M.load_rows(ROOT)
        self.assertEqual(problems, [])
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count(M.RSTART), 1)
        self.assertEqual(block_of(text), M.readme_block(rows, ROOT))

    def test_a_listed_project_without_a_run_is_counted_and_named_as_waiting(self) -> None:
        """The categories count every listed row; the table holds the rows with a run. The block says the difference."""
        rows, _ = M.load_rows(ROOT)
        views = M.view(rows, ROOT)
        waiting = sum(1 for v in views if not v["tier"])
        block = M.readme_block(rows, ROOT)
        table = [ln for ln in block.splitlines() if ln.startswith("| [")]
        self.assertEqual(len(table) + waiting, len(views))
        said = {0: "first run", 1: "1 of them waits for its first run and is not in the table below."}
        text = said.get(waiting, f"{waiting} of them wait for their first run and are not in the table below.")
        (self.assertIn if waiting else self.assertNotIn)(text, block)

    def test_an_edited_block_fails_the_check(self) -> None:
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        # evidence/owner-add holds the evidence of an owner-added row (XC-217); without it such a row has no counts.
        for d in ("matrix", os.path.join("evidence", "impl-matrix"), os.path.join("evidence", "owner-add"), "docs"):
            if os.path.isdir(os.path.join(ROOT, d)):
                shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d))
        shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(root, "README.md"))
        r = subprocess.run([sys.executable, TOOL, "--check", "--root", root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        p = os.path.join(root, "README.md")
        with open(p, encoding="utf-8") as f:
            text = f.read()
        for edited in (text.replace(M.REND, "| Example Pay | sdk | 9/9 | | | | | |\n" + M.REND, 1),
                       text.replace(M.RSTART, "").replace(M.REND, "")):
            self.assertNotEqual(edited, text)
            with open(p, "w", encoding="utf-8") as f:
                f.write(edited)
            r = subprocess.run([sys.executable, TOOL, "--check", "--root", root], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("README.md", r.stdout)

    def test_with_no_rows_it_reads_no_project_listed_yet(self) -> None:
        block = M.readme_block([], ROOT)
        self.assertIn("| no project listed yet | | | | | | | |", block)
        self.assertIn("not a certification of x402 conformance", block)
        self.assertNotIn("failed", block.lower())


if __name__ == "__main__":
    unittest.main()
