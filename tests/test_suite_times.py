"""tools/suite_times.py: seconds per test module from a GitHub job log of the unittest -v run (task XC-174-AC02)."""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import suite_times  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "suite-times")


def read(name: str) -> str:
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class Parse(unittest.TestCase):
    def setUp(self) -> None:
        self.res = suite_times.parse(read("good.log"))

    def test_a_test_runs_from_the_previous_status_line_to_its_own(self) -> None:
        # The first test starts where unittest started timing (the Ran line's stamp minus its seconds): 02.03 -> 03.0,
        # then 03.0 -> 05.0. test_alpha = 0.97 + 2.0.
        self.assertEqual(self.res["modules"]["test_alpha"], 3.0)

    def test_a_docstring_or_a_warning_ends_the_test_at_its_later_status_line(self) -> None:
        # test_doc: 05.0 -> 09.0 (its status is on the docstring line); test_warn: 09.0 -> 12.0 (status "ok" alone).
        self.assertEqual(self.res["modules"]["test_beta"], 7.0)

    def test_a_skip_and_a_failure_are_status_lines_too(self) -> None:
        self.assertEqual(self.res["modules"]["test_gamma"], 3.0)
        self.assertEqual(self.res["ran"], 6)

    def test_lines_after_the_first_ran_line_are_not_counted(self) -> None:
        # The later step's test_e (test_alpha) would add 15 s if it were counted.
        self.assertEqual(set(self.res["modules"]), {"test_alpha", "test_beta", "test_gamma"})
        self.assertEqual(self.res["modules"]["test_alpha"], 3.0)

    def test_the_modules_add_up_to_the_reported_time_within_one_second(self) -> None:
        self.assertEqual(self.res["reported_s"], 13.0)
        self.assertLessEqual(abs(sum(self.res["modules"].values()) - self.res["reported_s"]), 1.0)


class Refusals(unittest.TestCase):
    def run_cli(self, *logs: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "suite_times.py"),
                               *[os.path.join(FIX, x) for x in logs]], capture_output=True, text=True)

    def test_a_log_without_a_ran_line_exits_1(self) -> None:
        r = self.run_cli("no-ran.log")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no 'Ran N tests", r.stderr)

    def test_a_log_whose_status_lines_are_not_the_ran_count_exits_1(self) -> None:
        r = self.run_cli("wrong-count.log")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Ran 7", r.stderr)

    def test_a_good_log_exits_0_with_one_json_object(self) -> None:
        r = self.run_cli("good.log")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["jobs"][0]["modules"], {"test_alpha": 3.0, "test_beta": 7.0, "test_gamma": 3.0})


if __name__ == "__main__":
    unittest.main()
