"""Results files the summary and the report cannot use, and file handling (deep-analysis H2: V08, P07, P20).

A malformed results file (not JSON, a truncated write, or JSON of the wrong shape) is named in one line: 'x402conf
report' exits 2, and the Action's summary counts it as a failure that fail-on-error decides, the summary still
written, never a traceback. pr_comment never fails the job over a missing comment file, as its docstring says."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from x402conf import cli as C  # noqa: E402

MALFORMED = {
    "empty": "",
    "truncated": '{"results": {"reference": [',
    "not_json": "this is not json",
    "results_wrong_type": '{"results": "not-a-list"}',
    "check_without_fields": '{"results": [{"nocheck": 1}]}',
}


def report(d: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}
    return subprocess.run([sys.executable, "-m", "x402conf", "report", "--dir", d], capture_output=True, text=True, env=env)


class MalformedResults(unittest.TestCase):
    def check_report(self, name: str, text: str, kind: str) -> None:
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
            r = report(d)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn(name, r.stderr)
            self.assertNotIn("Traceback", r.stderr, kind)

    def test_report_names_each_malformed_offline_file_and_exits_2(self) -> None:
        for kind, text in MALFORMED.items():
            with self.subTest(kind=kind):
                self.check_report("offline.json", text, kind)

    def test_report_names_a_malformed_live_and_resource_server_file(self) -> None:
        for name in ("live.json", "resource-server.json"):
            for kind in ("empty", "not_json", "results_wrong_type"):
                with self.subTest(name=name, kind=kind):
                    self.check_report(name, MALFORMED[kind], kind)

    def summary(self, d: str, fail: str) -> tuple[int, str, str]:
        env = {"X402C_DIR": d, "X402C_FAIL": fail, "X402C_WANT_OFFLINE": "true", "GITHUB_OUTPUT": os.path.join(d, "out"),
               "GITHUB_STEP_SUMMARY": os.path.join(d, "summary.md")}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = C.action_summary(env)
        return code, out.getvalue(), open(env["GITHUB_STEP_SUMMARY"]).read()

    def test_the_summary_names_a_truncated_offline_file_and_is_still_written(self) -> None:
        for kind in ("empty", "truncated", "results_wrong_type"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "offline.json"), "w") as f:
                    f.write(MALFORMED[kind])
                code, out, summary = self.summary(d, "true")
                self.assertEqual(code, 1)
                self.assertIn("offline.json", out)
                self.assertIn("x402 Conformance: fail", summary)

    def test_fail_on_error_false_still_decides_a_malformed_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "offline.json"), "w") as f:
                f.write(MALFORMED["truncated"])
            code, _, _ = self.summary(d, "false")
            self.assertEqual(code, 0)
            self.assertEqual(open(os.path.join(d, "out")).read().strip(), "result=fail")

    def test_a_good_offline_file_is_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}
            good = subprocess.run([sys.executable, "-m", "x402conf", "offline"], capture_output=True, text=True, env=env).stdout
            json.loads(good)
            with open(os.path.join(d, "offline.json"), "w") as f:
                f.write(good)
            self.assertEqual(report(d).returncode, 0)


class FileHandling(unittest.TestCase):
    def test_pr_comment_does_not_fail_over_a_missing_comment_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            ev = os.path.join(d, "event.json")
            with open(ev, "w") as f:
                json.dump({"pull_request": {"number": 1}}, f)
            env = {"GITHUB_EVENT_PATH": ev, "GITHUB_TOKEN": "x", "GITHUB_REPOSITORY": "o/r",
                   "GITHUB_API_URL": "http://127.0.0.1:9"}
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(C.pr_comment(os.path.join(d, "missing.md"), env), 0)

    def test_vv_hygiene_leaves_no_file_open(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import vv
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            vv.hygiene()
            import gc
            gc.collect()
        leaks = [w for w in caught if issubclass(w.category, ResourceWarning) and "vv.py" in str(w.filename)]
        self.assertEqual(leaks, [], [str(w.message)[:120] for w in leaks[:3]])


if __name__ == "__main__":
    unittest.main()
