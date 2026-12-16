"""XC-217: the owner's manual add (tools/owner_add.py, tools/verify-owner-add.mjs).

Every case runs owner_add.main() against a throwaway copy of the files it reads (matrix/queue/suite.json, the schema,
guard/owner.pub) with the environment, the release fetch, the suite commit and the run injected, so nothing here reaches
a network, a container or the owner's key. The checklist is a private file outside the repository, as in use.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import owner_add as O  # noqa: E402

PIN = "a" * 40
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/tmp"}
# Unique tokens planted in every private field: none may appear in any written file or in the output.
SECRET = ["finding-text-7Q2", "hold-reason-K9x", "person@example.invalid", "<msg-4f1e@mail.example.invalid>",
          "Dear team, quoted mail line Z3", "finding-id-private-q7x2"]


# The version of the suite under test, read from its own tree as tools/owner_add.py reads it. The live-mode tests copy
# that tree as "the pinned suite", so what a run records is this value, whatever release the tree is at.
_VERSION = re.search(r'^__version__ = "([^"]+)"', (ROOT / "src/x402conf/__init__.py").read_text(encoding="utf-8"), re.M)
assert _VERSION is not None, "src/x402conf/__init__.py states no __version__"
SUITE_VERSION = _VERSION.group(1)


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


MAINTAINER = {"kind": "package", "package": {"registry": "npm", "name": "demo-pkg", "start": ["node", "server.js"],
                                             "port": 4021}}


def maintainer(private: pathlib.Path, doc=None) -> pathlib.Path:
    p = private / "maintainer.json"
    p.write_text(json.dumps(MAINTAINER if doc is None else doc))
    return p


def call(root, private, args, env=None, calls=None):
    calls = calls or Calls()
    base = {"--root": str(root), "--private": str(private), "--slug": "demo", "--repo": "https://github.com/o/demo",
            "--category": "sdk", "--version": "1.2.0", "--mode": "package", "--consent-date": "2026-12-14"}
    if "--maintainer" not in args and ("--mode" not in args or args[args.index("--mode") + 1] == "package"):
        base["--maintainer"] = str(maintainer(private))
    for k in list(base):
        if k in args:
            del base[k]
    argv = [x for kv in base.items() for x in kv] + args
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

    def test_a_project_with_no_package_and_no_release_is_refused(self):
        # gate (2) has no path without a public release: no feed is refused before any read, and a repository with
        # no release and no version tag names no newest release. A hosted API lists only once it tags its versions.
        cl = checklist(self.priv / "c-nofeed.json", feed={})
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)])
        self.refused(rc, calls, "release feed was refused", out + err)
        self.assertEqual((calls.fetched, calls.ran), ([], 0))
        for kind in ("github-releases", "github-tags"):
            empty = Calls()
            empty.fetch = lambda url, _seen=empty.fetched: _seen.append(url) or []
            cl = checklist(self.priv / f"c-{kind}.json", feed={"type": kind, "name": "o/demo"})
            rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)], calls=empty)
            self.refused(rc, calls, "is not the newest release (None)", out + err)
            self.assertEqual((len(calls.fetched), calls.ran), (1, 0), kind)

    def test_a_tag_with_a_v_names_the_same_release_as_the_version(self):
        # gate (2) compares versions, as the fixed_in gate does, not strings: tag v1.2.0 is release 1.2.0
        tags = Calls()
        tags.fetch = lambda url, _seen=tags.fetched: _seen.append(url) or [{"name": "v1.2.0"}, {"name": "v1.1.9"}]
        cl = checklist(self.priv / "c-tags.json", feed={"type": "github-tags", "name": "o/demo"})
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)], calls=tags)
        self.assertEqual(rc, 0, out + err)
        newer = Calls()
        newer.fetch = lambda url, _seen=newer.fetched: _seen.append(url) or [{"name": "v1.2.1"}]
        cl = checklist(self.priv / "c-tags2.json", feed={"type": "github-tags", "name": "o/demo"})
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)], calls=newer)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("not the newest release (v1.2.1)", out + err)

    def test_a_finding_fixed_above_the_version(self):
        cl = checklist(self.priv / "c2.json", findings=[{"id": SECRET[5], "text": SECRET[0], "fixed_in": "1.2.1"}])
        rc, out, err, calls = call(self.root, self.priv, ["--checklist", str(cl)])
        self.refused(rc, calls, "fixed_in above", out + err)
        self.assertNotIn(SECRET[5], out + err)
        self.assertEqual((calls.fetched, calls.ran), ([], 0))

    def test_no_consent_date(self):
        argv = ["--root", str(self.root), "--private", str(self.priv), "--slug", "demo", "--repo", "https://github.com/o/demo",
                "--category", "sdk", "--version", "1.2.0", "--mode", "package", "--checklist", str(self.cl),
                "--maintainer", str(maintainer(self.priv))]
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


def outward(seen: list) -> list[str]:
    """The commands in `seen` that would reach GitHub or publish something, each with why: the GitHub CLI, a git push,
    the words 'pull request', the API host.

    A command is judged by its words, each without its folder, never by a piece of text inside a word: gh is called
    when a word is gh or ends in /gh, wherever it stands. The folders these tests work in have random names, and a path
    is one word whose last part is that name: the check used to look for the text 'gh ' anywhere in the line, so
    'git -C /tmp/tmpejyrj6gh ls-files' counted as a call of gh, and the test failed about once in 1400 runs for no
    fault of the code. (tempfile never names a folder exactly gh: its names begin with tmp.)
    """
    found = []
    for c in seen:
        line = " ".join(map(str, c)) if isinstance(c, list | tuple) else str(c)
        # Words are what stands between white space and the shell's own marks, so a word glued to one is still seen:
        # 'cd repo;gh pr create', '(gh pr create)', "git 'push'". A temporary folder's name holds none of these marks,
        # so its path stays one word.
        words = [w for w in re.split(r"""[\s;&|()<>'"`$]+""", line) if w]
        # the program, or any later word (a shell's -c text is words too), with or without its folder: /usr/bin/gh is gh
        if any(pathlib.PurePath(w).name == "gh" for w in words):
            found.append(f"the GitHub CLI: {line}")
        if "push" in words:
            found.append(f"a push: {line}")
        if "pull request" in line.lower():         # two words: no folder name holds a space
            found.append(f"a pull request: {line}")
        if "api.github.com" in line:               # a random folder name holds no dot
            found.append(f"the GitHub API: {line}")
    return found


class Outward(unittest.TestCase):
    """outward() itself: what it must name and what it must leave alone."""

    def test_names_every_outward_command(self):
        for cmd, why in ((["gh", "pr", "create"], "the GitHub CLI"), (["/usr/bin/gh", "api", "user"], "the GitHub CLI"),
                         ("gh pr create --fill", "the GitHub CLI"), (["sh", "-c", "gh pr create"], "the GitHub CLI"),
                         (["sh", "-c", "/usr/bin/gh pr create"], "the GitHub CLI"),
                         (["env", "GH_TOKEN=x", "/opt/homebrew/bin/gh", "api", "user"], "the GitHub CLI"),
                         (["gh"], "the GitHub CLI"),
                         # glued to the shell's marks inside a -c text: no space on one side, or quoted
                         (["sh", "-c", "cd repo;gh pr create --fill"], "the GitHub CLI"),
                         (["sh", "-c", "cd repo&&gh pr create"], "the GitHub CLI"),
                         (["sh", "-c", "(gh pr create)"], "the GitHub CLI"),
                         (["sh", "-c", "echo $(gh api user)"], "the GitHub CLI"),
                         (["sh", "-c", "git commit -m x && git push;echo done"], "a push"),
                         (["sh", "-c", "git push||true"], "a push"),
                         (["sh", "-c", "git 'push' origin main"], "a push"),
                         (["git", "-C", "/tmp/tmpab12cd34", "push", "origin", "main"], "a push"),
                         ("git push origin main", "a push"),
                         (["curl", "-s", "https://api.github.com/user"], "the GitHub API"),
                         (["echo", "open a pull request"], "a pull request")):
            with self.subTest(cmd=cmd):
                got = outward([cmd])
                self.assertEqual(len(got), 1, got)
                self.assertTrue(got[0].startswith(why), got)

    def test_a_folder_name_is_not_a_command(self):
        """The line that failed in CI, and its like: the text is inside a path, which is one word."""
        for cmd in (["git", "-C", "/tmp/tmpejyrj6gh", "ls-files", "--error-unmatch", "checklist.json"],
                    ["git", "-C", "/tmp/tmpejyrj6gh", "rev-parse", "HEAD"],
                    ["git", "-C", "/tmp/tmp__push", "status", "--porcelain"],
                    ["git", "-C", "/tmp/push", "status"], ["git", "-C", "/tmp/tmpgh", "status"],
                    "git -C /tmp/tmpejyrj6gh ls-files --error-unmatch checklist.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(outward([cmd]), [])


class FailLeavesNothing(unittest.TestCase):
    priv_suffix = ""

    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp(suffix=self.priv_suffix))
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
        self.assertEqual(outward(seen), [])
        self.assertFalse(any("github.com" in u and "api.github.com/repos" not in u for u in calls.fetched))
        return calls

    def test_a_failing_run_leaves_the_repository_byte_identical(self):
        self.check(Calls(run=failing_run))

    def test_a_run_that_raises_leaves_nothing(self):
        def boom(*_a, **_k):
            raise RuntimeError("container died")
        self.check(Calls(run=boom))


class FailLeavesNothingInAFolderNamedLikeACommand(FailLeavesNothing):
    """The same two runs with the private folder's name ending in 'gh', as a random name does about once in 1400:
    owner_add runs 'git -C <that folder> ls-files ...', which is not a call of gh."""
    priv_suffix = "gh"


def _url_run_fakes():
    """The url_run test fakes (tests/test_url_run.py): a site that records every request handed to it."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_url_run_fakes", ROOT / "tests" / "test_url_run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


# A planted suite: the real src (for x402conf.pacing), and a url_run that records what it was handed and answers as
# set in STUB_DOC. It proves owner_add runs the suite at --suite, with the consent and limits it should.
STUB = """import json, os
def run(url, *, consent, repository, pacer):
    with open(os.environ["STUB_LOG"], "w") as f:
        json.dump({"url": url, "consent": sorted(consent), "repository": repository,
                   "max_requests": pacer.max_requests, "min_interval": pacer.min_interval,
                   "suite": os.path.dirname(os.path.abspath(__file__))}, f)
    return json.loads(os.environ["STUB_DOC"])
"""
LIVE_PASS = {"eligible": True, "networks": ["eip155:8453"], "requests": [{"method": "GET"}, {"method": "GET"}],
             "results": {"P1": {"pass": True, "detail": {"from": "GET", "body": SECRET[4]}},
                         "P10": {"pass": True}, "R24": {"status": "not_run", "reason": "x"},
                         "R16a": {"status": "not_run", "reason": "no unpaid_head consent"}}}


class _LiveBase(unittest.TestCase):
    """--mode live: the pinned suite's own url_run behind a stub, and what owner_add hands it. No tests of its own."""

    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.suite = pathlib.Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "src", self.suite / "src")
        (self.suite / "tools").mkdir()
        (self.suite / "tools" / "url_run.py").write_text(STUB)
        self.log = self.priv / "stub-log.json"
        self.before = snapshot(self.root)

    def live(self, extra=(), doc=None, cl=None, run=None):
        cl = cl or checklist(self.priv / "checklist.json")
        argv = ["--root", str(self.root), "--private", str(self.priv), "--slug", "demo", "--repo",
                "https://github.com/o/demo", "--category", "merchant-paid-api", "--version", "1.2.0", "--mode", "live",
                "--consent-date", "2026-12-14", "--checklist", str(cl), "--url", "https://api.example.com/v1/paid",
                "--suite", str(self.suite), *extra]
        calls = Calls()
        out = io.StringIO()
        old = {k: os.environ.get(k) for k in ("STUB_LOG", "STUB_DOC")}
        os.environ.update({"STUB_LOG": str(self.log), "STUB_DOC": json.dumps(LIVE_PASS if doc is None else doc)})
        try:
            with redirect_stdout(out), redirect_stderr(out):
                rc = O.main(argv, env=dict(CLEAN_ENV), fetch=calls.fetch, run=run or O.default_run,
                            suite_commit=calls.suite_commit)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        return rc, out.getvalue(), calls

    def handed(self):
        return json.loads(self.log.read_text()) if self.log.exists() else None



class LiveLimits(_LiveBase):
    """XC-217-AC07: in live mode the sender's limits can only lower the cap and raise the interval, and every XC-212
    refusal applies."""

    def test_without_url_it_refuses_to_start(self):
        rc, out, calls = self.live(extra=["--url", "http://api.example.com/x"])
        self.assertEqual(rc, 2, out)
        self.assertEqual((calls.fetched, self.handed()), ([], None))

    def test_limits_may_only_lower_the_cap_and_raise_the_interval(self):
        for bad in ({"max_requests": 9}, {"min_interval": 4}, {"max_requests": True}, {"min_interval": "9"}):
            lim = self.priv / "limits.json"
            lim.write_text(json.dumps(bad))
            rc, out, calls = self.live(extra=["--limits", str(lim)])
            self.assertEqual(rc, 2, (bad, out))
            self.assertIn("only lower the cap", out)
            self.assertEqual((calls.fetched, self.handed()), ([], None), bad)
        lim.write_text(json.dumps({"max_requests": 3, "min_interval": 20}))
        rc, out, _ = self.live(extra=["--limits", str(lim)])
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.handed()["max_requests"], self.handed()["min_interval"]), (3, 20.0))

    def test_no_limits_runs_at_xc212s_cap_and_interval(self):
        rc, out, _ = self.live()
        self.assertEqual(rc, 0, out)
        h = self.handed()
        self.assertEqual((h["max_requests"], h["min_interval"]), (8, 5.0))
        self.assertEqual(h["repository"], "o/demo")
        self.assertEqual(os.path.realpath(h["suite"]), os.path.realpath(self.suite / "tools"))

    def test_the_run_timeout_follows_the_senders_limits(self):
        # 8 requests at a 120 s interval take about 16 min; a fixed 900 s timeout would kill a run the sender allowed
        seen = {}

        def proc(cmd, **kw):
            seen["timeout"] = kw.get("timeout")
            return subprocess.CompletedProcess(cmd, 0)

        lim = self.priv / "limits.json"
        lim.write_text(json.dumps({"max_requests": 8, "min_interval": 120}))
        o = {"--slug": "demo", "--repo": "https://github.com/o/demo", "--url": "https://api.example.com/v1/paid",
             "--suite": str(self.suite), "--limits": str(lim)}
        with self.assertRaises(O.Stop):  # the fake process writes no run.json
            O.live_run(o, self.priv, {"unpaid_post": False}, proc=proc)
        self.assertGreaterEqual(seen["timeout"], 8 * 120 + 60)
        self.assertEqual(O.run_timeout(1, 5.0), 900)  # never below the old floor

    def test_a_pinned_suite_without_url_run_waits_and_sends_nothing(self):
        (self.suite / "tools" / "url_run.py").unlink()
        rc, out, _ = self.live()
        self.assertEqual(rc, 3, out)
        self.assertIn("waits for the pin", out)
        self.assertIsNone(self.handed())
        self.assertEqual(snapshot(self.root), self.before)

    def test_a_non_github_repo_cannot_prove_ownership_and_refuses(self):
        cl = checklist(self.priv / "checklist.json")
        rc, out, calls = self.live(extra=["--repo", "https://gitlab.com/o/demo"], cl=cl)
        self.assertEqual(rc, 2, out)
        self.assertEqual((calls.fetched, self.handed()), ([], None))

    def test_every_xc212_refusal_applies_through_the_real_url_run(self):
        # no stub here: the suite is a copy of this tree's src and its real tools/url_run.py, run in its own process
        # as owner_add always runs it. A URL url_run refuses sends nothing, so the run cannot pass and nothing is
        # written. (Each of these is refused before any request and before any DNS lookup.)
        real = pathlib.Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "src", real / "src")
        (real / "tools").mkdir()
        shutil.copy(ROOT / "tools" / "url_run.py", real / "tools" / "url_run.py")
        self.assertNotIn("opener", O.LIVE_DRIVER)   # owner_add hands url_run no opener and no resolver of its own
        self.assertNotIn("resolve", O.LIVE_DRIVER)
        for url in ("https://127.0.0.1/v1/paid", "https://localhost/v1/paid", "https://db.internal/v1/paid"):
            rc, out, _ = self.live(extra=["--url", url, "--suite", str(real)])
            self.assertEqual(rc, 1, (url, out))
            self.assertIn("did not pass", out)
            self.assertEqual(snapshot(self.root), self.before, url)
            self.assertIsNone(self.handed())        # the stub was never the one that ran


class LivePost(_LiveBase):
    """XC-217-AC11: in live mode a POST is sent only when the checklist records unpaid_post true and the row's consent
    includes unpaid_post; otherwise no POST is sent."""

    def test_post_consent_only_with_unpaid_post_in_the_checklist(self):
        rc, out, _ = self.live()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.handed()["consent"], ["listing", "unpaid_live"])
        row = json.loads((self.root / "matrix/rows/demo.json").read_text())
        self.assertNotIn("unpaid_post", row["consent"])
        self.assertNotIn("unpaid_head", self.handed()["consent"])
        cl = checklist(self.priv / "c-post.json", unpaid_post=True)
        rc, out, _ = self.live(cl=cl)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.handed()["consent"], ["listing", "unpaid_live", "unpaid_post"])
        row = json.loads((self.root / "matrix/rows/demo.json").read_text())
        self.assertIs(row["consent"]["unpaid_post"], True)

    def test_the_real_url_run_sends_no_post_without_the_checklists_unpaid_post(self):
        # composition with the real url_run (fake site, no network): the consent owner_add builds decides the POST
        U = _url_run_fakes()
        body = {"q": "x"}
        for flag, posts in ((False, 0), (True, 1)):
            site = U.paywall(wk=U.manifest(post_body=body))
            c = U.Clock()
            consent = set(O.run_consent({"unpaid_post": flag}))
            doc = U.url_run.run(U.URL, consent=consent, repository="acme/paid-api", opener=site,
                                resolve=lambda _h: U.PUBLIC,
                                pacer=U.Pacer(20, 3, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
            self.assertEqual(sum(1 for q in site.seen if q["method"] == "POST"), posts, flag)
            self.assertEqual(sum(1 for q in site.seen if q["method"] == "HEAD"), 0)
            self.assertLessEqual(len(site.seen), 3)
            self.assertTrue(all("payment" not in k and "signature" not in k for q in site.seen for k in q["headers"]))
            self.assertIsInstance(doc, dict)


class Live(_LiveBase):
    """--mode live: what a passing run writes, how the matrix shows it, and that a run that is not eligible writes
    nothing."""

    def test_a_pass_writes_a_mainnet_only_live_row_that_passes_the_schema(self):
        rc, out, _ = self.live()
        self.assertEqual(rc, 0, out)
        sys.path.insert(0, str(ROOT / "tools"))
        import matrix_rows

        row = json.loads((self.root / "matrix/rows/demo.json").read_text())
        self.assertEqual(matrix_rows.problems(row, str(self.root)), [])
        self.assertEqual((row["tier"], row["environments"], row["networks"]),
                         ("maintainer-live", ["mainnet-only"], ["eip155:8453"]))
        self.assertIs(row["consent"]["unpaid_live"], True)
        ev = json.loads((self.root / "evidence/owner-add/demo/evidence.json").read_text())
        self.assertEqual(ev["requests"], 2)
        self.assertEqual(sorted(c["id"] for c in ev["checks"]), ["P1", "P10"])  # not_run is not graded
        self.assertEqual(ev["suite"], {"commit": PIN, "version": SUITE_VERSION})
        written = "".join(p.read_text() for p in (self.root / "evidence").rglob("*.json")) + \
            (self.root / "matrix/rows/demo.json").read_text() + out
        for s in SECRET:
            self.assertNotIn(s, written)

    def test_the_matrix_shows_the_written_row_from_its_own_evidence_and_only_while_bound(self):
        with mock.patch.object(O, "today", lambda: "2026-12-15"):
            rc, out, _ = self.live()
        self.assertEqual(rc, 0, out)
        sys.path.insert(0, str(ROOT / "tools"))
        import matrix_rows

        row = json.loads((self.root / "matrix/rows/demo.json").read_text())
        v = matrix_rows.view([row], str(self.root))[0]
        self.assertEqual((v["tier"], v["tier_label"], v["last_run"], v["suite_tag"]),
                         ("maintainer-live", matrix_rows.OWNER_LIVE_LABEL, "2026-12-15", "v" + SUITE_VERSION))
        self.assertEqual((v["checks_passed"], v["checks_applicable"]), (2, 2))
        self.assertIn("evidence/owner-add/demo/evidence.json", str(v["evidence"]))
        changed = {**row, "version": "1.2.1"}  # a row edited after the run is not the row the evidence binds
        self.assertIsNone(matrix_rows.view([changed], str(self.root))[0]["tier"])

    def test_a_testnet_offer_is_a_testnet_row(self):
        rc, out, _ = self.live(doc={**LIVE_PASS, "networks": ["eip155:84532"]})
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads((self.root / "matrix/rows/demo.json").read_text())["environments"], ["testnet"])

    def test_not_eligible_writes_nothing(self):
        for doc in ({**LIVE_PASS, "eligible": False}, {**LIVE_PASS, "results": {"P1": {"pass": False}}},
                    {"eligible": True, "results": {"R24": {"status": "not_run"}}, "networks": [], "requests": []}):
            rc, out, _ = self.live(doc=doc)
            self.assertEqual(rc, 1, out)
            self.assertEqual(snapshot(self.root), self.before)


class Package(unittest.TestCase):
    """--mode package (B2): maintainer_run's container with suite_root --suite; the package is the release feed's."""

    def setUp(self):
        self.root, self.priv = tree(), pathlib.Path(tempfile.mkdtemp())
        self.before = snapshot(self.root)
        import maintainer_run as MR

        self.MR = MR

    def package(self, doc, maint=None, cl=None):
        seen = {}

        def fake(plan, version, root, private, suite_root):
            seen.update(plan=plan, version=version, suite_root=str(suite_root))
            return doc

        cl = cl or checklist(self.priv / "checklist.json")
        args = ["--checklist", str(cl), "--suite", "/pinned/suite"]
        if maint is not None:
            args += ["--maintainer", str(maintainer(self.priv, maint))]
        calls = Calls(commit=PIN, run=O.default_run)
        with mock.patch.object(self.MR, "run_package", fake), \
                mock.patch.object(self.MR, "http_status", side_effect=AssertionError("second registry read")):
            rc, out, err, _ = call(self.root, self.priv, args, calls=calls)
        return rc, out + err, seen

    def test_a_pass_runs_the_feeds_package_with_the_pinned_suite(self):
        doc = {"results": [{"check": "P1 x", "pass": True}, {"check": "P8 y", "status": "not_applicable"},
                           {"checks": [{"check": "R2 z", "pass": True}]}]}
        rc, out, seen = self.package(doc)
        self.assertEqual(rc, 0, out)
        self.assertEqual(seen["suite_root"], "/pinned/suite")
        self.assertEqual((seen["plan"]["name"], seen["version"]), ("demo-pkg", "1.2.0"))
        ev = json.loads((self.root / "evidence/owner-add/demo/evidence.json").read_text())
        self.assertEqual([c["id"] for c in ev["checks"]], ["P1", "R2"])
        sys.path.insert(0, str(ROOT / "tools"))
        import matrix_rows

        row = json.loads((self.root / "matrix/rows/demo.json").read_text())
        self.assertEqual(matrix_rows.problems(row, str(self.root)), [])
        self.assertEqual((row["tier"], row["maintainer"]["kind"]), ("maintainer-package", "package"))

    def test_a_failing_or_missing_check_writes_nothing(self):
        for doc in ({"results": [{"check": "P1 x", "pass": True}, {"check": "P4 y", "pass": False}]},
                    {"results": [{"check": "P1 x", "status": "warn"}]}, {"results": []}, None):
            rc, out, _ = self.package(doc)
            self.assertEqual(rc, 1, (doc, out))
            self.assertEqual(snapshot(self.root), self.before)

    def test_a_package_that_is_not_the_release_feeds_is_refused_before_the_run(self):
        other = {**MAINTAINER, "package": {**MAINTAINER["package"], "name": "other-pkg"}}
        rc, out, seen = self.package({"results": [{"check": "P1 x", "pass": True}]}, maint=other)
        self.assertEqual(rc, 1, out)
        self.assertIn("release feed", out)
        self.assertEqual(seen, {})

    def test_a_maintainer_object_the_schema_refuses_writes_nothing(self):
        bad = {**MAINTAINER, "note": SECRET[4]}
        rc, out, _ = self.package({"results": [{"check": "P1 x", "pass": True}]}, maint=bad)
        self.assertEqual(rc, 1, out)
        self.assertIn("schema", out)
        self.assertNotIn(SECRET[4], out)
        self.assertEqual(snapshot(self.root), self.before)

    def test_package_mode_needs_a_maintainer_object_of_kind_package(self):
        rc, out, _ = self.package({"results": []}, maint={"kind": "live"})
        self.assertEqual(rc, 2, out)


if __name__ == "__main__":
    unittest.main()
