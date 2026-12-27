"""tools/mutation_matrix.py: the committed matrix is current and every check catches a faulty build, and the checker
fails on a check that catches nothing, on a stale file and on a missing file."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import mutation_matrix as MM  # noqa: E402
from x402conf import spec as S  # noqa: E402

TOOL = str(ROOT / "tools" / "mutation_matrix.py")
# What the checker says of a planted fault, of a stale file and of a missing one hangs on no other check: a few stand for all of
# them there, and the whole catalogue is built twice, where it is the question.
FEW = ("F1", "F2", "R0", "S0")


def few() -> dict[str, dict[str, Any]]:
    return copy.deepcopy({cid: dict(S.CATALOG[cid]) for cid in FEW})


def run(*args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, cwd=ROOT)
    return p.returncode, p.stdout + p.stderr


class MutationMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.matrix = MM.build(S.CATALOG, str(ROOT), MM.spec_sha256(str(ROOT)))

    # ---------------- the real tree ----------------
    def test_committed_matrix_is_current(self) -> None:
        rc, out = run("--check")
        self.assertEqual(rc, 0, out)

    def test_every_check_catches_a_faulty_build(self) -> None:
        for cid, c in self.matrix["checks"].items():
            with self.subTest(check=cid):
                self.assertGreater(c["caught"], 0, c["faults"])

    def test_every_catalogue_check_is_in_the_matrix(self) -> None:
        self.assertEqual(set(self.matrix["checks"]), set(S.CATALOG))

    def test_the_build_is_deterministic(self) -> None:
        # two builds in two processes: this one, and the one that --check holds against the same file, byte for byte
        self.assertEqual(MM.dump(self.matrix), (ROOT / MM.OUT).read_text(encoding="utf-8"))
        self.assertNotIn("generated_at", MM.dump(self.matrix))

    def test_a_fault_reference_is_proven_by_running_it(self) -> None:
        row = MM.resolve("F1", "fault:open_on_malformed", str(ROOT), "")
        self.assertTrue(row["caught"], row)
        row = MM.resolve("F2", "fault:open_on_malformed", str(ROOT), "")
        self.assertFalse(row["caught"], "F2 is not what open_on_malformed breaks")

    def test_a_ts_reference_is_proven_by_the_test_title(self) -> None:
        ts = MM.ts_titles(str(ROOT))
        self.assertTrue(MM.resolve("R0", "ts:a server that serves without payment is caught", str(ROOT), ts)["caught"])
        self.assertFalse(MM.resolve("R0", "ts:no such test anywhere", str(ROOT), MM.ts_titles(str(ROOT)))["caught"])

    # ---------------- the checker can fail ----------------
    def test_a_check_with_no_caught_fault_fails_the_matrix_check(self) -> None:
        cat = few()
        cat["F1"] = dict(cat["F1"], faulty=[])
        m = MM.build(cat, str(ROOT), MM.spec_sha256(str(ROOT)))
        found = MM.problems(m, m)
        self.assertEqual(len(found), 1, found)
        self.assertIn("F1 catches no faulty build", found[0])

    def test_a_fault_that_does_not_catch_counts_as_nothing(self) -> None:
        cat = few()
        cat["F2"] = dict(cat["F2"], faulty=["fault:open_on_malformed"])
        m = MM.build(cat, str(ROOT), MM.spec_sha256(str(ROOT)))
        self.assertEqual(m["checks"]["F2"]["caught"], 0)
        self.assertTrue(any(p.startswith("F2 catches no faulty build") for p in MM.problems(m, m)))

    def test_a_stale_file_fails_the_matrix_check(self) -> None:
        stale = copy.deepcopy(self.matrix)
        stale["generated_from"] = "0" * 64
        self.assertTrue(any("stale" in p for p in MM.problems(self.matrix, stale)))
        self.assertTrue(any("missing" in p for p in MM.problems(self.matrix, None)))

    def test_the_cli_fails_on_a_stale_file_in_a_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for d in ("src", "tests", "tools", "ts/test", "docs/site", "corpus"):
                shutil.copytree(ROOT / d, Path(tmp) / d, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
            with open(Path(tmp) / "src/x402conf/spec.py", "a", encoding="utf-8") as f:
                f.write(f"\nCATALOG = {{cid: CATALOG[cid] for cid in {FEW}}}\n")
            path = Path(tmp) / MM.OUT
            rc, out = run("--write", "--root", tmp)
            self.assertEqual((rc, out), (0, f"wrote {MM.OUT}: {len(FEW)} checks\n"))
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            doc["checks"]["F1"]["caught"] = 99
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            rc, out = run("--check", "--root", tmp)
            self.assertEqual(rc, 1, out)
            self.assertIn("stale", out)
            os.remove(path)
            rc, out = run("--check", "--root", tmp)
            self.assertEqual(rc, 1, out)
            self.assertIn("missing", out)
            rc, out = run("--write", "--root", tmp)
            self.assertEqual(rc, 0, out)
            rc, out = run("--check", "--root", tmp)
            self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
