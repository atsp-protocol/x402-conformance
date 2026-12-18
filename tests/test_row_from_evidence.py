"""tools/row_from_evidence.py (XC-94): a bundle becomes one committed, listed row, and each unsafe bundle is
refused with nothing written: a bad hash, a mainnet network, a facilitator off loopback, a payment against a live
endpoint, no consent, and an existing row without --update."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "row_from_evidence.py")
CONSENT = "https://github.com/atsp-protocol/x402-conformance/issues/1"


def run(*args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class RowFromEvidence(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        shutil.copytree(os.path.join(ROOT, "evidence", "impl-matrix"), os.path.join(self.root, "evidence", "impl-matrix"))
        os.makedirs(os.path.join(self.root, "docs", "site"))
        for f in ("MATRIX.md", "compat-matrix.json"):
            shutil.copy2(os.path.join(ROOT, "docs", f), os.path.join(self.root, "docs", f))
        shutil.copytree(os.path.join(ROOT, "docs", "site", "badge"), os.path.join(self.root, "docs", "site", "badge"))
        self.bundle = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.bundle, True)
        src = os.path.join(ROOT, "evidence", "impl-matrix", "express-2.28.0", "run.json")
        self.doc = json.load(open(src))
        self.write()

    def write(self, sums: bool = True) -> None:
        with open(os.path.join(self.bundle, "run.json"), "w") as f:
            json.dump(self.doc, f, indent=1)
        with open(os.path.join(self.bundle, "README.md"), "w") as f:
            f.write("# mine-1.0.0\n")
        if sums:
            with open(os.path.join(self.bundle, "SHA256SUMS"), "w") as f:
                for n in ("README.md", "run.json"):
                    f.write(f"{hashlib.sha256(open(os.path.join(self.bundle, n), 'rb').read()).hexdigest()}  {n}\n")

    def go(self, *extra: str) -> tuple[int, str]:
        return run(self.bundle, "--row", "mine-1.0.0", "--root", self.root, *extra)

    def refused(self, rc: int, out: str, text: str) -> None:
        self.assertEqual(rc, 1, out)
        self.assertIn(text, out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "evidence", "impl-matrix", "mine-1.0.0")))

    def test_control_a_good_bundle_becomes_a_listed_row(self) -> None:
        rc, out = self.go("--consent", CONSENT)
        self.assertEqual(rc, 0, out)
        d = os.path.join(self.root, "evidence", "impl-matrix", "mine-1.0.0")
        self.assertIn(CONSENT, open(os.path.join(d, "README.md")).read())
        self.assertIn("| [listed](", next(x for x in open(os.path.join(self.root, "docs", "MATRIX.md")).read().splitlines()
                                          if 'id="row-mine-1.0.0"' in x))
        self.assertIn('id="row-mine-1.0.0"', open(os.path.join(self.root, "docs", "MATRIX.md")).read())
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "compat_matrix.py"), "--check", "--root", self.root],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_a_bad_hash_is_refused(self) -> None:
        with open(os.path.join(self.bundle, "run.json"), "a") as f:
            f.write("\n")
        self.refused(*self.go("--consent", CONSENT), "does not match its hash")

    def test_a_mainnet_network_is_refused(self) -> None:
        self.doc["results"][0]["detail"]["graded_on"] = "eip155:8453"
        self.write()
        self.refused(*self.go("--consent", CONSENT), "mainnet")

    def test_a_facilitator_off_loopback_is_refused(self) -> None:
        self.doc["facilitator_double"] = "https://facilitator.example.com"
        self.write()
        self.refused(*self.go("--consent", CONSENT), "not on loopback")

    def test_a_payment_against_a_live_endpoint_is_refused(self) -> None:
        self.doc["resource"] = "https://shop.example.com/paid"
        self.write()
        self.refused(*self.go("--consent", CONSENT), "payment against a live endpoint")

    def test_no_consent_is_refused(self) -> None:
        self.refused(*self.go(), "no consent")
        self.refused(*self.go("--consent", "yes"), "no consent")

    def test_an_existing_row_needs_update(self) -> None:
        rc, out = run(self.bundle, "--row", "express-2.28.0", "--root", self.root, "--consent", CONSENT)
        self.assertEqual(rc, 1, out)
        self.assertIn("pass --update", out)



class RerunOfAListedRow(unittest.TestCase):
    """A rerun of a listed row: --update replaces the evidence and moves the row's version
    to the version the run recorded, in one change; --version only asserts it; a failing run changes nothing; the
    evidence README names the source run and run.json keeps the run's own date."""
    SLUG = "a2a-live-node"

    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        for d in ("matrix", "evidence", "docs"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.root, d))
        shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(self.root, "README.md"))
        self.ev = os.path.join(self.root, "evidence", "impl-matrix", self.SLUG)
        self.rowf = os.path.join(self.root, "matrix", "rows", f"{self.SLUG}.json")
        self.old = json.load(open(self.rowf))["version"]
        self.bundle = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.bundle, True)
        self.doc = json.load(open(os.path.join(self.ev, "run.json")))
        self.assertEqual(self.doc.get("version"), self.old)
        self.doc["version"] = "1.10.0"
        self.doc["run_at"] = "2026-12-17T22:50:38Z"
        self.write()

    def write(self) -> None:
        with open(os.path.join(self.bundle, "run.json"), "w") as f:
            json.dump(self.doc, f, indent=1)
        with open(os.path.join(self.bundle, "README.md"), "w") as f:
            f.write(f"# {self.SLUG}\n")
        with open(os.path.join(self.bundle, "SHA256SUMS"), "w") as f:
            for n in ("README.md", "run.json"):
                f.write(f"{hashlib.sha256(open(os.path.join(self.bundle, n), 'rb').read()).hexdigest()}  {n}\n")

    def go(self, *extra: str) -> tuple[int, str]:
        return run(self.bundle, "--row", self.SLUG, "--root", self.root, "--consent", CONSENT, *extra)

    def unchanged(self) -> None:
        self.assertEqual(json.load(open(self.rowf))["version"], self.old)
        self.assertEqual(json.load(open(os.path.join(self.ev, "run.json")))["version"], self.old)

    def test_update_moves_evidence_and_row_version_together(self) -> None:
        rc, out = self.go("--update", "--version", "1.10.0", "--source-run", "50176912183")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.load(open(self.rowf))["version"], "1.10.0")
        ran = json.load(open(os.path.join(self.ev, "run.json")))
        self.assertEqual((ran["version"], ran["run_at"]), ("1.10.0", "2026-12-17T22:50:38Z"))
        self.assertIn("actions/runs/50176912183", open(os.path.join(self.ev, "README.md")).read())
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--check", "--root", self.root],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_version_is_only_an_assertion_of_the_runs(self) -> None:
        rc, out = self.go("--update", "--version", "1.9.9")
        self.assertEqual(rc, 1, out)
        self.assertIn("records version 1.10.0", out)
        self.unchanged()

    def test_a_failing_rerun_refreshes_nothing(self) -> None:
        self.assertIs(self.doc["results"][0]["checks"][0]["pass"], True)
        self.doc["results"][0]["checks"][0]["pass"] = False
        self.write()
        rc, out = self.go("--update", "--version", "1.10.0")
        self.assertEqual(rc, 3, out)
        self.unchanged()

    def test_without_update_an_existing_row_is_refused(self) -> None:
        rc, out = self.go("--version", "1.10.0")
        self.assertEqual(rc, 1, out)
        self.assertIn("pass --update", out)
        self.unchanged()

    def test_the_pull_request_carries_the_row_file_and_the_regenerated_pages(self) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("rfe", TOOL)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        seen = []

        class Done:
            returncode = 0
        from unittest import mock
        with mock.patch.object(m.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or Done()):
            self.assertEqual(m.open_pr(self.root, self.SLUG, "maintainer-live"), 0)
        add = next(c for c in seen if c[:2] == ["git", "add"])
        for path in (f"evidence/impl-matrix/{self.SLUG}", "docs", f"matrix/rows/{self.SLUG}.json", "README.md"):
            self.assertIn(path, add)


class SourceRun(unittest.TestCase):
    """source_run_problems: the run a sign step takes its bundle from."""
    REPO = "atsp-protocol/x402-conformance"

    def good(self) -> dict:
        return {"run": {"repository": {"full_name": self.REPO}, "path": ".github/workflows/maintainer-run.yml",
                        "event": "workflow_dispatch", "actor": {"login": "mgillr"}, "triggering_actor": {"login": "mgillr"},
                        "display_title": "maintainer run a2a-live-node 1.10.0"},
                "jobs": [{"name": "run", "conclusion": "success"}, {"name": "sign", "conclusion": "failure"}],
                "artifacts": [{"name": "x402-maintainer-run", "expired": False, "digest": "sha256:" + "ab" * 32}],
                "repo": self.REPO, "slug": "a2a-live-node", "version": "1.10.0", "on_main": True, "digest": "ab" * 32}

    def problems(self, **change) -> list:
        import importlib.util
        spec = importlib.util.spec_from_file_location("rfe2", TOOL)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        g = self.good()
        for k, v in change.items():
            if k in g["run"]:
                g["run"][k] = v
            else:
                g[k] = v
        return m.source_run_problems(g["run"], g["jobs"], g["artifacts"], g["repo"], g["slug"], g["version"],
                                     g["on_main"], g["digest"])

    def test_control_the_owners_passing_run_may_supply_the_bundle(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_each_wrong_field_is_named(self) -> None:
        cases = {"not from": dict(repository={"full_name": "someone/fork"}),
                 "is not .github": dict(path=".github/workflows/other.yml"),
                 "workflow_dispatch": dict(event="push"),
                 "actor is not": dict(actor={"login": "someone"}),
                 "triggering_actor is not": dict(triggering_actor={"login": "someone"}),
                 "not a commit on main": dict(on_main=False),
                 "title is not": dict(display_title="maintainer run a2a-live-node 1.8.0"),
                 "run job did not succeed": dict(jobs=[{"name": "run", "conclusion": "failure"}]),
                 "no single unexpired": dict(artifacts=[{"name": "x402-maintainer-run", "expired": True, "digest": "x"}]),
                 "digest": dict(digest="cd" * 32)}
        for needle, change in cases.items():
            with self.subTest(needle):
                got = self.problems(**change)
                self.assertEqual(len(got), 1, got)
                self.assertIn(needle, got[0])

if __name__ == "__main__":
    unittest.main()
