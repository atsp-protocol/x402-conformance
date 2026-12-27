"""XC-456: a fresh run of a stock server is compared with its kept run by check id, not by the number of checks."""
import copy
import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import impl_matrix_agree as A  # noqa: E402

WORKFLOW = (ROOT / ".github/workflows/impl-matrix.yml").read_text(encoding="utf-8")


def run(**verdicts: str) -> dict[str, Any]:
    return {"results": [{"check": f"{k} words", "pass": v == "pass", "status": v} for k, v in verdicts.items()]}


KEPT = run(R0="pass", R1="pass", R2="fail")


class Agree(unittest.TestCase):
    def test_a_new_passing_check_is_green_and_named(self) -> None:
        newer = run(R0="pass", R1="pass", R2="fail", R37="pass")
        self.assertEqual(A.compare(newer, KEPT), ([], ["R37 is not in the kept run: pass"]))
        self.assertEqual(A.compare(copy.deepcopy(KEPT), KEPT), ([], []))

    def test_each_planted_difference_is_red(self) -> None:
        planted = ((run(R0="pass", R1="fail", R2="fail"), "R1 says fail"),
                   (run(R0="pass", R1="pass", R2="pass"), "R2 says pass"),
                   (run(R0="pass", R2="fail"), "R1 is gone"), (run(R0="pass", R1="pass", R2="fail", R37="fail"), "R37 is new"),
                   ({"results": []}, "the fresh run has no results"), ({"error": "it did not start"}, "no results"))
        for fresh, word in planted:
            with self.subTest(word):
                wrong = A.compare(fresh, KEPT)[0]
                self.assertEqual(len(wrong), 1, wrong)
                self.assertIn(word, wrong[0])
        twice = run(R0="pass", R1="pass", R2="fail")
        twice["results"].append({"check": "R0 words", "pass": False, "status": "fail"})
        self.assertIn("R0 says fail", A.compare(twice, KEPT)[0][0])


class Workflow(unittest.TestCase):
    def test_it_calls_the_tool_and_compares_nothing_itself(self) -> None:
        self.assertIn("run: python3 tools/impl_matrix_agree.py ", WORKFLOW)
        self.assertNotIn('["checks"]', WORKFLOW)
        self.assertNotIn("failed_ids", WORKFLOW)

    def test_every_kept_run_agrees_with_itself(self) -> None:
        m = re.search(r"row: \[([^\]]+)\]", WORKFLOW)
        assert m
        rows = [r.strip() for r in m[1].split(",")]
        self.assertEqual(len(rows), 9)   # the seven, and the two that a newer release of the stock packages added
        self.assertEqual(len(set(rows)), len(rows))
        for r in rows:
            path = str(ROOT / "evidence/impl-matrix" / r / "run.json")
            self.assertEqual(A.main([path, path]), 0, r)
            self.assertGreaterEqual(len(A.verdicts(json.loads(Path(path).read_text(encoding="utf-8")))), 11, r)


if __name__ == "__main__":
    unittest.main()
