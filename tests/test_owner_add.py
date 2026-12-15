"""XC-217: the owner's manual add (tools/owner_add.py, tools/verify-owner-add.mjs).

Every case runs owner_add.main() against a throwaway copy of the files it reads (matrix/queue/suite.json, the schema,
guard/owner.pub) with the environment, the release fetch, the suite commit and the run injected, so nothing here reaches
a network, a container or the owner's key. The checklist is a private file outside the repository, as in use.
"""
from __future__ import annotations

import hashlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import owner_add as O  # noqa: E402

PIN = "a" * 40
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/tmp"}
# Unique tokens planted in every private field: none may appear in any written file or in the output.
SECRET = ["finding-text-7Q2", "hold-reason-K9x", "person@example.invalid", "<msg-4f1e@mail.example.invalid>",
          "Dear team, quoted mail line Z3", "finding-id-private-q7x2"]


def tree() -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    for rel in ("matrix/schema/row.schema.json", "guard/owner.pub"):
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, d / rel)
    (d / "matrix/queue").mkdir(parents=True, exist_ok=True)
    (d / "matrix/queue/suite.json").write_text(json.dumps({"tag": "v1.7.0", "commit": PIN, "version": "1.7.0"}))
    (d / "matrix/rows").mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], check=True)
    return d


def checklist(path: pathlib.Path, **kw) -> pathlib.Path:
    doc = {"hold": False, "hold_reason": SECRET[1], "unpaid_post": False,
           "feed": {"type": "npm", "name": "demo-pkg"},
           "contact_mail": SECRET[2], "message_id": SECRET[3], "quote": SECRET[4],
           "findings": [{"id": SECRET[5], "text": SECRET[0], "fixed_in": "1.2.0"}]}
    doc.update(kw)
    path.write_text(json.dumps(doc))
    return path


def passing_run(*_a, **_k):
    return {"passed": True, "checks": [{"id": "P1", "pass": True}, {"id": "P2", "pass": True}],
            "suite": {"commit": PIN, "version": "1.7.0"}, "requests": 2}


def failing_run(*_a, **_k):
    return {"passed": False, "checks": [{"id": "P1", "pass": True}, {"id": "P4", "pass": False}],
            "suite": {"commit": PIN, "version": "1.7.0"}, "requests": 2}


class Calls:
    """Records every outward call the tool makes through its injected functions."""

    def __init__(self, newest="1.2.0", run=passing_run, commit=PIN):
        self.fetched, self.ran, self.newest, self._run, self.commit = [], 0, newest, run, commit

    def fetch(self, url):
        self.fetched.append(url)
        return {"dist-tags": {"latest": self.newest}}

    def run(self, *a, **k):
        self.ran += 1
        return self._run(*a, **k)

    def suite_commit(self, *_a):
        return self.commit


def call(root, private, args, env=None, calls=None):
    calls = calls or Calls()
    argv = ["--root", str(root), "--private", str(private), "--slug", "demo", "--repo", "https://github.com/o/demo",
            "--category", "sdk", "--version", "1.2.0", "--mode", "package", "--consent-date", "2026-12-14"] + args
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = O.main(argv, env=dict(CLEAN_ENV if env is None else env), fetch=calls.fetch, run=calls.run,
                    suite_commit=calls.suite_commit)
    return rc, out.getvalue(), err.getvalue(), calls


def snapshot(root: pathlib.Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and ".git" not in p.parts}


class Machine(unittest.TestCase):
    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.cl = checklist(self.priv / "checklist.json")

    def test_refuses_under_ci(self):
        for var in ("CI", "GITHUB_ACTIONS"):
            rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(self.cl)], env={**CLEAN_ENV, var: "true"})
            self.assertEqual(rc, 2, var)
            self.assertIn("owner's own machine", out + err)
            self.assertEqual((calls.fetched, calls.ran), ([], 0))

    def test_refuses_a_checklist_inside_the_repository(self):
        (self.root / "notes").mkdir()
        inside = checklist(self.root / "notes" / "checklist.json")
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(inside)])
        self.assertEqual(rc, 2)
        self.assertIn("inside the repository", out + err)
        self.assertEqual((calls.fetched, calls.ran), ([], 0))

    def test_refuses_a_checklist_tracked_by_git(self):
        # a git work tree elsewhere that tracks the checklist (the same refusal, by git, not only by path)
        other = pathlib.Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        cl = checklist(other / "checklist.json")
        subprocess.run(["git", "-C", str(other), "add", "checklist.json"], check=True)
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)])
        self.assertEqual(rc, 2)
        self.assertIn("tracked by git", out + err)
        self.assertEqual((calls.fetched, calls.ran), ([], 0))


class Gate(unittest.TestCase):
    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.cl = checklist(self.priv / "checklist.json")
        self.before = snapshot(self.root)

    def refused(self, rc, calls, text, out_err):
        self.assertEqual(rc, 1, out_err)
        self.assertIn(text, out_err)
        self.assertEqual(snapshot(self.root), self.before)
        self.assertFalse(any(self.priv.glob("demo*")), "a refused gate leaves no result")

    def test_a_failing_check(self):
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(self.cl)], calls=Calls(run=failing_run))
        self.refused(rc, calls, "did not pass", out + err)

    def test_a_suite_not_at_the_pin(self):
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(self.cl)], calls=Calls(commit="b" * 40))
        self.refused(rc, calls, "not at the pinned commit", out + err)
        self.assertEqual(calls.ran, 0)

    def test_a_version_that_is_not_the_newest_release(self):
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(self.cl)], calls=Calls(newest="1.3.0"))
        self.refused(rc, calls, "not the newest release", out + err)
        self.assertEqual(calls.ran, 0)

    def test_a_finding_fixed_above_the_version(self):
        cl = checklist(self.priv / "c2.json", findings=[{"id": SECRET[5], "text": SECRET[0], "fixed_in": "1.2.1"}])
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)])
        self.refused(rc, calls, "fixed_in above", out + err)
        self.assertNotIn(SECRET[5], out + err)
        self.assertEqual((calls.fetched, calls.ran), ([], 0))

    def test_no_consent_date(self):
        argv = ["--root", str(self.root), "--private", str(self.priv), "--slug", "demo", "--repo", "https://github.com/o/demo",
                "--category", "sdk", "--version", "1.2.0", "--mode", "package", "--checklist", str(self.cl)]
        calls = Calls()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = O.main(argv, env=dict(CLEAN_ENV), fetch=calls.fetch, run=calls.run, suite_commit=calls.suite_commit)
        self.refused(rc, calls, "--consent-date", out.getvalue() + err.getvalue())
        self.assertEqual((calls.fetched, calls.ran), ([], 0))

    def test_a_finding_without_fixed_in(self):
        cl = checklist(self.priv / "c3.json", findings=[{"id": "F1", "text": SECRET[0]}])
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)])
        self.refused(rc, calls, "fixed_in", out + err)


class HoldWaits(unittest.TestCase):
    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.before = snapshot(self.root)

    def test_hold_waits_with_one_line(self):
        cl = checklist(self.priv / "checklist.json", hold=True)
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)])
        self.assertEqual(rc, 3)
        self.assertEqual(out, "waits\n")
        self.assertEqual(err, "")
        self.assertEqual((calls.fetched, calls.ran), ([], 0))
        self.assertEqual(snapshot(self.root), self.before)

    def test_hold_never_states_its_reason(self):
        cl = checklist(self.priv / "checklist.json", hold=True)
        rc, out, err, _ = call(self.root, self.priv, ["--checklist", str(cl)])
        for s in SECRET:
            self.assertNotIn(s, out + err)
        self.assertNotIn("hold", (out + err).lower())


class Pass(unittest.TestCase):
    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.cl = checklist(self.priv / "checklist.json")
        self.rc, self.out, self.err, self.calls = call(self.root, self.priv, ["--checklist", str(self.cl)])
        self.written = [p for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts
                        and str(p.relative_to(self.root)) not in snapshot_paths()]

    def test_writes_row_evidence_and_payload(self):
        self.assertEqual(self.rc, 0, self.out + self.err)
        row = json.loads((self.root / "matrix/rows/demo.json").read_text())
        self.assertEqual(row["consent"]["basis"], "written agreement, 2026-12-14")
        for k in ("listing", "data_license", "testnet_only", "badge"):
            self.assertIs(row["consent"][k], True)
        self.assertEqual(row["tier"], "maintainer-package")
        ev = json.loads((self.root / "evidence/owner-add/demo/evidence.json").read_text())
        self.assertEqual(ev["row_sha256"], O.sha256_canonical(row))
        payload = json.loads((self.root / "evidence/owner-add/demo/payload.json").read_text())
        self.assertEqual(payload["payloadType"], "application/vnd.x402conf.owner-add")
        self.assertEqual(payload["payload_sha256"], O.sha256_canonical(ev))

    def test_no_private_text_in_any_written_file_or_output(self):
        self.assertEqual(self.rc, 0, self.out + self.err)
        blob = self.out + self.err + "".join(p.read_text(errors="replace") for p in self.written)
        for s in SECRET:
            self.assertNotIn(s, blob)
        self.assertNotRegex(blob, r"[\w.+-]+@[\w-]+\.[\w.]+")
        self.assertNotRegex(blob, r"(?im)^(message-id|from|to|subject):")

    def test_python_and_node_agree_on_the_evidence_hash(self):
        self.assertEqual(self.rc, 0, self.out + self.err)
        ev_path = self.root / "evidence/owner-add/demo/evidence.json"
        node = subprocess.run(["node", str(ROOT / "tools/verify-owner-add.mjs"), "--hash", str(ev_path)],
                              capture_output=True, text=True, check=False)
        self.assertEqual(node.returncode, 0, node.stderr)
        self.assertEqual(node.stdout.strip(), O.sha256_canonical(json.loads(ev_path.read_text())))
        # a non-ASCII string hashes the same in both languages
        probe = pathlib.Path(tempfile.mkdtemp()) / "p.json"
        probe.write_text(json.dumps({"b": "Zürich é –", "a": [1, True, None]}, ensure_ascii=False), encoding="utf-8")
        node = subprocess.run(["node", str(ROOT / "tools/verify-owner-add.mjs"), "--hash", str(probe)],
                              capture_output=True, text=True, check=False)
        self.assertEqual(node.stdout.strip(), O.sha256_canonical(json.loads(probe.read_text(encoding="utf-8"))))


def snapshot_paths() -> set[str]:
    return {"matrix/schema/row.schema.json", "guard/owner.pub", "matrix/queue/suite.json"}


class FailLeavesNothing(unittest.TestCase):
    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.cl = checklist(self.priv / "checklist.json")
        self.before = snapshot(self.root)
        self.head = subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout

    def check(self, calls):
        orig = subprocess.run
        seen = []

        def spy(cmd, *a, **k):
            seen.append(cmd)
            return orig(cmd, *a, **k)
        subprocess.run = spy
        try:
            rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(self.cl)], calls=calls)
        finally:
            subprocess.run = orig
        self.assertNotEqual(rc, 0)
        self.assertEqual(snapshot(self.root), self.before)
        self.assertEqual(subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], capture_output=True,
                                        text=True).stdout, self.head)
        self.assertEqual(subprocess.run(["git", "-C", str(self.root), "status", "--porcelain"], capture_output=True,
                                        text=True).stdout, "")
        flat = [" ".join(map(str, c)) if isinstance(c, list | tuple) else str(c) for c in seen]
        for bad in ("push", "gh ", "pull request", "api.github.com"):
            self.assertFalse(any(bad in f for f in flat), (bad, flat))
        self.assertFalse(any("github.com" in u and "api.github.com/repos" not in u for u in calls.fetched))
        return calls

    def test_a_failing_run_leaves_the_repository_byte_identical(self):
        self.check(Calls(run=failing_run))

    def test_a_run_that_raises_leaves_nothing(self):
        def boom(*_a, **_k):
            raise RuntimeError("container died")
        self.check(Calls(run=boom))


class LiveWaits(unittest.TestCase):
    """Until XC-212's url_run exists, --mode live refuses before any request (AC07/AC11 are built in B2)."""

    def test_live_mode_refuses_before_any_request(self):
        root, priv = tree(), pathlib.Path(tempfile.mkdtemp())
        cl = checklist(priv / "checklist.json")
        argv = ["--checklist", str(cl), "--mode", "live"]
        rc, out, err, calls = call(root, priv, argv)
        self.assertEqual(rc, 2)
        self.assertEqual((calls.fetched, calls.ran), ([], 0))


if __name__ == "__main__":
    unittest.main()
