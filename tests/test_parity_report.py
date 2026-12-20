"""XC-257-AC02: the parity validator refuses a vector set with no positive control, and fails a run where a library
refuses a positive control or the libraries disagree on one. Each planted case exits 1; the committed run exits 0."""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("parity_report", ROOT / "tools" / "parity_report.py")
parity_report = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(parity_report)  # type: ignore[union-attr]

PIN = (ROOT / "docs" / "parity" / "pin").read_text(encoding="utf-8").strip()
COMMITTED = ROOT / "evidence" / "parity" / PIN / "run.json"


def exit_code(vectors: dict, run: dict) -> int:
    """Run the validator's own entry point on a temporary parity folder holding these vectors and this run."""
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(ROOT / "docs" / "parity", Path(tmp) / "docs" / "parity",
                        ignore=shutil.ignore_patterns("vectors.json"))
        shutil.copytree(ROOT / "evidence" / "parity", Path(tmp) / "evidence" / "parity")  # the recorded divergences
        (Path(tmp) / "docs" / "parity" / "vectors.json").write_text(json.dumps(vectors), encoding="utf-8")
        run_path = Path(tmp) / "run.json"
        run_path.write_text(json.dumps(run), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return parity_report.main(["--root", tmp, "--validate", str(run_path)])


class ParityReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vectors = json.loads((ROOT / "docs" / "parity" / "vectors.json").read_text(encoding="utf-8"))
        cls.committed = json.loads(COMMITTED.read_text(encoding="utf-8"))

    def control(self, vid: str, sdk: str) -> dict:
        return next(r for r in self.committed["results"] if r["vector"] == vid and r["sdk"] == sdk)

    def test_the_committed_run_exits_0(self) -> None:
        self.assertEqual(exit_code(self.vectors, self.committed), 0)

    def test_a_vector_set_with_no_positive_control_is_refused(self) -> None:
        vectors = copy.deepcopy(self.vectors)
        for v in vectors["vectors"]:
            v["tags"] = [t for t in v["tags"] if t != parity_report.POSITIVE]
        self.assertEqual(exit_code(vectors, self.committed), 1)
        self.assertTrue(parity_report.positive_control_problems(vectors))

    def test_a_library_that_refuses_a_positive_control_fails_the_run(self) -> None:
        run = copy.deepcopy(self.committed)
        next(r for r in run["results"] if r["vector"] == "route-positive-control" and r["sdk"] == "python")["status"] = 402
        self.assertEqual(exit_code(self.vectors, run), 1)
        self.assertTrue(any("python" in p and "refuses a positive control" in p
                            for p in parity_report.control_problems(run, self.vectors)))

    def test_a_new_unrecorded_divergence_on_a_non_control_vector_fails_the_run(self) -> None:
        run = copy.deepcopy(self.committed)
        # route-json-null: every library answers 400 or 402 now; ts answering 500 is a divergence nobody recorded
        next(r for r in run["results"] if r["vector"] == "route-json-null" and r["sdk"] == "ts")["status"] = 500
        self.assertEqual(exit_code(self.vectors, run), 1)
        problems = parity_report.divergence_problems(run, self.vectors,
                                                     parity_report.recorded_divergences(str(ROOT), PIN))
        self.assertTrue(any(p.startswith("unrecorded divergence") and "route-json-null" in p for p in problems), problems)

    def test_a_recorded_divergence_that_no_longer_appears_fails_the_run(self) -> None:
        run = copy.deepcopy(self.committed)
        # verify-unregistered-network: go's recorded refusal reason disappears when go gives the expected reason
        go = next(r for r in run["results"] if r["vector"] == "verify-unregistered-network" and r["sdk"] == "go")
        go["invalidReason"] = "invalid_network"
        self.assertEqual(exit_code(self.vectors, run), 1)
        problems = parity_report.divergence_problems(run, self.vectors,
                                                     parity_report.recorded_divergences(str(ROOT), PIN))
        self.assertTrue(any(p.startswith("recorded divergence no longer seen") for p in problems), problems)

    def test_libraries_that_disagree_on_a_positive_control_fail_the_run(self) -> None:
        run = copy.deepcopy(self.committed)
        next(r for r in run["results"] if r["vector"] == "verify-positive-control" and r["sdk"] == "go")["isValid"] = False
        self.assertEqual(exit_code(self.vectors, run), 1)
        problems = parity_report.control_problems(run, self.vectors)
        self.assertTrue(any("verify-positive-control" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
