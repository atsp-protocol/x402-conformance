"""XC-374: the pin that follows a release is rehearsed on every pull request."""
from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from tests import scratch  # noqa: E402

import pin_suite  # noqa: E402

PIN = pin_suite.PIN
READS = "import json, unittest\nPIN = json.load(open('matrix/queue/suite.json'))\n"


def test_file(cls: str, name: str, body: str, head: str = READS) -> str:
    return f"{head}class {cls}(unittest.TestCase):\n    def {name}(self):\n        {body}\n"


def criterion(cid: str, cmd: str) -> dict[str, object]:
    return {"id": cid, "statement": cid, "verifier": {"type": "command", "cmd": cmd}}


class Rehearsal(unittest.TestCase):
    """A small repository in the shape of this one: a release behind it, pinned, and one check more since."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "repo"
        self.root.mkdir()
        scratch.init(self.root, "-b", "main")
        call = "jobs:\n  a:\n    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v1.0.0\n"
        self.put({
            "pyproject.toml": '[project]\nversion = "1.0.0"\n', "src/x402conf/__init__.py": "",
            "src/x402conf/spec.py": "CATALOG = {'A1': {}, 'A2': {}}\n", pin_suite.WORKFLOW: "on: workflow_call\n",
            pin_suite.ACCEPT: call, "vv/claims.json": json.dumps({"done": ["T-1"]}),
            PIN: json.dumps({"schema": "x402-conformance.suite-pin/1", "tag": None, "commit": None, "version": None}),
            "tools/matrix_rows.py": "import json\nPIN = 'matrix/queue/suite.json'\n"
                                    "n = len(json.load(open(PIN))['checks'])\n"
                                    "open('docs/page.md', 'w').write(f'{n} checks\\n')\n",
            "tools/interdeps.py": "import sys\nLISTED = ('tools/pin_suite.py', 'tools/matrix_rows.py')\n"
                                  "assert sys.argv[1:] == ['--docs', '--fix']\n",
            "docs/page.md": "2 checks\n",
            "tests/test_direct.py": test_file("Direct", "test_the_tag_is_a_release",
                                              "self.assertTrue(PIN['tag'].startswith('v'))"),
            "tests/test_through.py": test_file("Through", "test_the_page_is_there",
                                               "self.assertTrue(open('docs/page.md').read())",
                                               "import unittest\nTOOL = 'tools/matrix_rows.py'\n"),
            "tests/test_other.py": test_file("Other", "test_would_fail_if_it_ran",
                                             "self.fail('it does not read the pin')",
                                             '"""Speaks of matrix/queue/suite.json, reads it not."""\nimport unittest\n'),
        })
        self.contract(criterion("T-1-AC01", f"grep -q commit {PIN}"), criterion("T-1-AC02", "exit 7"))
        self.commit("the first release")
        self.git("tag", "-a", "v1.0.0", "-m", "v1.0.0")
        self.git("tag", "-a", "v1", "-m", "v1")
        pin_suite.write(str(self.root), "v1.0.0")
        self.commit("the pin after it")
        self.put({"pyproject.toml": '[project]\nversion = "1.1.0"\n',
                  "src/x402conf/spec.py": "CATALOG = {'A1': {}, 'A2': {}, 'A3': {}}\n"})
        self.commit("one check more")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *pin_suite.AS_NOBODY, *args], check=True, capture_output=True,
                              text=True).stdout

    def put(self, files: dict[str, str]) -> None:
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def contract(self, *first: dict[str, object], more: tuple[dict[str, object], ...] = ()) -> None:
        self.put({"proofline.json": json.dumps({"tasks": [{"id": "T-1", "criteria": list(first)}, *more]})})

    def rehearse(self, version: str = "1.1.0") -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pin_suite.main(["--rehearse", version, "--root", str(self.root)])
        return rc, out.getvalue() + err.getvalue()

    def state(self) -> tuple[str, str, dict[str, bytes]]:
        files = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*")
                 if p.is_file() and ".git" not in p.relative_to(self.root).parts}
        return self.git("for-each-ref"), self.git("status", "--porcelain"), files

    def test_the_rehearsal_builds_the_whole_pin_commit_with_its_generated_pages_without_a_tag_and_leaves_the_tree_as_it_was(
            self) -> None:
        self.put({"notes.txt": "not committed yet\n"})
        before = self.state()
        rc, said = self.rehearse()
        self.assertEqual(rc, 0, said)
        self.assertEqual(self.state(), before)
        self.assertNotIn("v1.1.0", self.git("tag", "-l"))
        self.assertIn(f"changes 3 files: {pin_suite.ACCEPT}, docs/page.md, {PIN}", said)
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp).resolve() / "pin"
            pin_suite.scratch_pin(str(self.root), "1.1.0", str(scratch))
            pin = json.loads((scratch / PIN).read_text(encoding="utf-8"))
            release = pin_suite.must(str(scratch), "rev-parse", "HEAD~1")
            self.assertEqual((pin["tag"], pin["version"], pin["commit"]), ("v1.1.0", "1.1.0", release))
            self.assertEqual(pin["checks"], ["A1", "A2", "A3"])
            self.assertEqual([e["tag"] for e in pin["accepted"]], ["v1.1.0", "v1.0.0"])
            self.assertIsNotNone(pin["accepted"][1]["v1_tag_object"], "the keeping tag of the release before it")
            self.assertIn("conformance.yml@v1.1.0", (scratch / pin_suite.ACCEPT).read_text(encoding="utf-8"))
            self.assertEqual((scratch / "docs/page.md").read_text(encoding="utf-8"), "3 checks\n")
            self.assertTrue((scratch / "notes.txt").is_file(), "the tree as it stands, not only what is committed")
            self.assertTrue(pin_suite.check(str(scratch), True).startswith("pinned v1.1.0"))
        rc, said = self.rehearse("1.2.0")
        self.assertEqual(rc, 1)
        self.assertIn("pyproject.toml says 1.1.0, not 1.2.0", said)

    def test_the_rehearsal_is_red_and_names_the_test_when_a_test_that_reads_the_pin_would_fail_after_the_pin(self) -> None:
        self.put({"tests/test_counts.py": test_file("Counts", "test_two_checks", "self.assertEqual(len(PIN['checks']), 2)")})
        self.assertEqual(subprocess.run([sys.executable, "-m", "unittest", "tests.test_counts"], cwd=self.root,
                                        capture_output=True).returncode, 0, "green before the pin, as on 22 Dec 2026")
        rc, said = self.rehearse()
        self.assertEqual(rc, 1)
        self.assertRegex(said, r"RED after the pin: tests\.test_counts: test_two_checks \(")
        self.assertIn("pin_suite: 1 red\n", said)

    def test_the_rehearsal_runs_every_test_module_that_reads_the_pin_found_by_reading_them(self) -> None:
        self.assertEqual(pin_suite.pin_modules(str(self.root)), ["test_direct", "test_through"])
        real = pin_suite.pin_modules(str(ROOT))
        for module in ("test_pin_suite", "test_auto_listing", "test_attestation", "test_run_queue", "test_new_ids_listing",
                       "test_matrix_rows", "test_release_watch"):
            self.assertIn(module, real)
        for module in ("test_interdeps", "test_glossary", "test_changelog"):
            self.assertNotIn(module, real)
        by_hand = {p.stem for p in (ROOT / "tests").glob("test_*.py") if "queue/suite.json" in p.read_text(encoding="utf-8")}
        self.assertEqual(by_hand - set(real), set())

    def test_the_rehearsal_runs_every_command_criterion_of_the_contract_that_names_the_pin_and_a_red_one_ends_1_and_is_named(
            self) -> None:
        count = f"python3 -c \"import json;assert len(json.load(open('{PIN}'))['checks'])==2\""
        undone = {"id": "T-2", "criteria": [criterion("T-2-AC01", f"test -f not-made-yet && grep -q tag {PIN}"),
                                            criterion("T-2-AC02", "python3 tools/pin_suite.py --rehearse 1.1.0")]}
        self.contract(criterion("T-1-AC01", f"grep -q commit {PIN}"), criterion("T-1-AC02", "exit 7"), more=(undone,))
        self.assertEqual([(i, k) for i, _, k in pin_suite.pin_criteria(str(self.root))],
                         [("T-1-AC01", True), ("T-2-AC01", False)])
        rc, said = self.rehearse()
        self.assertEqual(rc, 0, said)
        self.assertIn("not counted: T-2-AC01 is red before the pin too, and its task is not claimed", said)
        self.contract(criterion("T-1-AC03", count))
        rc, said = self.rehearse()
        self.assertEqual(rc, 1)
        self.assertIn("RED after the pin: T-1-AC03 (exit 1)", said)
        self.contract(criterion("T-1-AC04", f"test -f gone && cat {PIN}"))
        self.assertEqual(self.rehearse()[0], 1, "a claimed task's red counts whenever it began")
        self.contract(more=({"id": "T-2", "criteria": [criterion("T-2-AC03", count)]},))
        rc, said = self.rehearse()
        self.assertEqual(rc, 1, "green before the pin and red after it counts for an open task too")
        self.assertIn("T-2-AC03", said)

    def test_the_release_page_names_the_rule_and_ci_runs_the_rehearsal_on_every_pull_request(self) -> None:
        top = (ROOT / "docs" / "RELEASES.md").read_text(encoding="utf-8").split("\n## ")[0]
        self.assertIn("A release is tagged only from a commit whose pin rehearsal is green "
                      "(`python3 tools/pin_suite.py --rehearse X.Y.Z`).", " ".join(top.split()))
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertRegex(ci, r"(?m)^  pull_request:")
        job = re.search(r"(?ms)^  pin-rehearsal:\n(.*?)(?=^  [a-z][\w-]*:\n|\Z)", ci)
        assert job is not None
        self.assertIn("fetch-depth: 0", job.group(1))
        self.assertIn("tools/pin_suite.py --rehearse", job.group(1))
        self.assertIn("pyproject.toml", job.group(1))
        self.assertNotRegex(job.group(1), r"(?m)^    if:|continue-on-error|\|\| true")


if __name__ == "__main__":
    unittest.main()
