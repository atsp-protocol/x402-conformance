"""tools/pin_suite.py (XC-168): the suite pin in matrix/queue/suite.json is written from git and checked against git.
A listing is verified against the pinned commit's reusable workflow, so the pin must name a tag that resolves to that
commit, a commit that carries .github/workflows/conformance.yml, and that commit's catalogue."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "pin_suite.py")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
NULL_PIN = {"schema": "x402-conformance.suite-pin/1", "repository": "atsp-protocol/x402-conformance",
            "tag": None, "commit": None, "version": None, "checks": ["S0"]}
SPEC = '''CATALOG = {"S0": {}, "P1": {}, **{f"R{i}": {} for i in range(3)}}
'''


def run(root, *args):
    p = subprocess.run([sys.executable, TOOL, *args, "--root", root], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def git(root, *args):
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True, env=env).stdout.strip()


class Pin(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        git(self.root, "init", "-q", "-b", "main")
        self.put("src/x402conf/__init__.py", "")
        self.put("src/x402conf/spec.py", SPEC)
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.7.0"\n')
        self.put(".github/workflows/conformance.yml", "on: workflow_call\n")
        self.put("matrix/queue/suite.json", json.dumps(NULL_PIN))
        self.commit("release")
        git(self.root, "tag", "v1.7.0")
        self.release = git(self.root, "rev-parse", "HEAD")

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def commit(self, msg):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", msg)

    def pin(self):
        with open(os.path.join(self.root, "matrix/queue/suite.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_tag_writes_tag_commit_version_and_catalogue(self):
        rc, out, err = run(self.root, "--tag", "v1.7.0")
        self.assertEqual(rc, 0, err)
        p = self.pin()
        self.assertEqual((p["tag"], p["commit"], p["version"]), ("v1.7.0", self.release, "1.7.0"))
        self.assertEqual(p["checks"], ["S0", "P1", "R0", "R1", "R2"])
        self.assertEqual(p["schema"], NULL_PIN["schema"])
        self.assertEqual(run(self.root, "--check")[0], 0)

    def test_unknown_tag_is_refused_and_nothing_written(self):
        rc, _, err = run(self.root, "--tag", "v9.9.9")
        self.assertEqual(rc, 1)
        self.assertIn("no tag", err)
        self.assertEqual(self.pin(), NULL_PIN)

    def test_tag_whose_version_differs_is_refused(self):
        git(self.root, "tag", "v1.7.1")
        rc, _, err = run(self.root, "--tag", "v1.7.1")
        self.assertEqual(rc, 1)
        self.assertIn("version", err)

    def test_check_fails_when_suite_json_differs_from_git(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        for key, value in (("commit", "f" * 40), ("version", "1.7.1"), ("checks", ["S0", "P1", "R0", "R1"])):
            p = self.pin()
            good = p[key]
            p[key] = value
            self.put("matrix/queue/suite.json", json.dumps(p))
            rc, _, err = run(self.root, "--check")
            self.assertEqual(rc, 1, key)
            self.assertIn(key, err)
            p[key] = good
            self.put("matrix/queue/suite.json", json.dumps(p))
        self.assertEqual(run(self.root, "--check")[0], 0)

    def test_check_passes_on_null_pin_and_prints_not_pinned(self):
        rc, out, _ = run(self.root, "--check")
        self.assertEqual(rc, 0)
        self.assertIn("not pinned", out)

    def test_require_pinned_fails_on_null_pin(self):
        rc, _, err = run(self.root, "--check", "--require-pinned")
        self.assertEqual(rc, 1)
        self.assertIn("not pinned", err)
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        self.assertEqual(run(self.root, "--check", "--require-pinned")[0], 0)

    def test_partly_set_pin_fails(self):
        p = dict(NULL_PIN, commit=self.release)
        self.put("matrix/queue/suite.json", json.dumps(p))
        self.assertEqual(run(self.root, "--check")[0], 1)

    def test_pin_whose_commit_has_no_reusable_workflow_fails(self):
        git(self.root, "rm", "-q", ".github/workflows/conformance.yml")
        self.put("pyproject.toml", '[project]\nname = "x402-conformance"\nversion = "1.7.2"\n')
        self.commit("drop the workflow")
        git(self.root, "tag", "v1.7.2")
        commit = git(self.root, "rev-parse", "HEAD")
        self.put("matrix/queue/suite.json", json.dumps(dict(NULL_PIN, tag="v1.7.2", commit=commit, version="1.7.2",
                                                             checks=["S0", "P1", "R0", "R1", "R2"])))
        rc, _, err = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("conformance.yml", err)
        self.assertEqual(run(self.root, "--tag", "v1.7.2")[0], 1)

    def test_acceptance_listing_calling_another_tag_fails(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        call = "    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{}\n"
        self.put(".github/workflows/acceptance-listing.yml", "jobs:\n  run:\n" + call.format("v1.7.0"))
        self.assertEqual(run(self.root, "--check")[0], 0)
        self.put(".github/workflows/acceptance-listing.yml", "jobs:\n  run:\n" + call.format("v1.6.0"))
        rc, _, err = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("acceptance-listing", err)
        self.put(".github/workflows/acceptance-listing.yml", "jobs:\n  run:\n" + call.format("v1.7.0") + call.format("main"))
        self.assertEqual(run(self.root, "--check")[0], 1)

    def test_tag_that_moved_fails(self):
        self.assertEqual(run(self.root, "--tag", "v1.7.0")[0], 0)
        self.put("README.md", "later\n")
        self.commit("later")
        git(self.root, "tag", "-f", "v1.7.0")
        rc, _, err = run(self.root, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("commit", err)


if __name__ == "__main__":
    unittest.main()
