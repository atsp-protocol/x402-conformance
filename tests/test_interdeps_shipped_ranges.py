"""tools/interdeps.py --docs: an F range in shipped text is the devnet F1-F6 or the offline run's own range.

The offline range ends at the last F check harness.check_safety runs, not at the last F id in the catalogue (F16 is in
the catalogue but no CLI mode runs it). The rule reads the shipped text outside the docs too: the Action, the CLI
help, the harness docstring, the MCP tools, the site and the bug form. Each plant goes into a copy of the tracked tree,
one file at a time, so a refusal is shown for that file and no other."""

from __future__ import annotations

import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "interdeps.py")

# (shipped file, a stale range to plant in it, the comment syntax that keeps the file readable)
PLANTS = [
    ("action.yml", "F1-F12", "\n# the offline self-test is {r} and S5\n"),
    ("src/x402conf/cli.py", "F1-F12", "\n# x402conf offline runs {r} and S5\n"),
    ("src/x402conf/harness.py", "F1-F16", "\n# Offline checks ({r} and F14a)\n"),
    ("ts/mcp/src/tools.ts", "F1-F11", "\n// explains a check ({r})\n"),
    ("docs/site/index.html", "F1-F14", "\n<p>The self-test is {r} and S5.</p>\n"),
    (".github/ISSUE_TEMPLATE/bug.yml", "F1 to F13", "\n# the offline self-test is {r}\n"),
]


def run(root: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, TOOL, "--root", root, "--docs"], capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


class ShippedRanges(unittest.TestCase):
    tmp: tempfile.TemporaryDirectory[str]
    src: str

    @classmethod
    def setUpClass(cls) -> None:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "tree")
        for f in files.splitlines():
            if os.path.isfile(os.path.join(ROOT, f)):
                os.makedirs(os.path.dirname(os.path.join(cls.src, f)), exist_ok=True)
                shutil.copy2(os.path.join(ROOT, f), os.path.join(cls.src, f))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_the_real_tree_passes(self) -> None:
        rc, out = run(ROOT)
        self.assertEqual(rc, 0, out)

    def test_the_offline_range_ends_at_the_last_check_offline_runs(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import interdeps
        self.assertEqual(interdeps.offline_fmax(ROOT), 24)  # F16 is in spec.CATALOG; check_safety does not run it
        # a line may name them one by one, without the gap, and then it has to name them all
        held = interdeps.offline_fs(ROOT)
        self.assertEqual(held, {*range(1, 16), *range(20, 25)})
        self.assertEqual(interdeps.named_fs("the self-test: F1-F15, F20 to F24, F3a, F14a, S5"), held)
        for short in ("F1-F15, S5", "F1-F15, F20-F23, S5", "F1-F16, F20-F24", "F2-F15, F20-F24"):
            self.assertNotEqual(interdeps.named_fs(short), held, short)

    def test_a_stale_range_in_each_shipped_text_is_refused(self) -> None:
        # Each plant goes into its own copy of the tree, and the --docs runs (about 17 s each, one per plant) run side by
        # side: the same six plants, runs and assertions as one after another, in a fraction of the time (XC-02's
        # discover run carries this file).
        trees = []
        for i, (path, rng, line) in enumerate(PLANTS):
            tree = os.path.join(self.tmp.name, f"plant{i}")
            shutil.copytree(self.src, tree, symlinks=True)
            with open(os.path.join(tree, path), "a", encoding="utf-8") as h:
                h.write(line.format(r=rng))
            trees.append(tree)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(PLANTS), os.cpu_count() or 1)) as pool:
            results = list(pool.map(run, trees))
        for (path, rng, _), tree, (rc, out) in zip(PLANTS, trees, results, strict=True):
            with self.subTest(path=path):
                self.assertEqual(rc, 1, out)
                self.assertIn(f"{path}:", out)
                self.assertIn(f"names {rng}", out)
            shutil.rmtree(tree, ignore_errors=True)

    def test_the_offline_range_and_devnet_range_pass_in_shipped_text(self) -> None:
        f = os.path.join(self.src, "action.yml")
        with open(f, encoding="utf-8") as h:
            before = h.read()
        try:
            with open(f, "a", encoding="utf-8") as h:
                h.write("\n# offline F1-F24, F14a and S5\n")
            rc, out = run(self.src)
        finally:
            with open(f, "w", encoding="utf-8") as h:
                h.write(before)
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
