"""Passing only (XC-165): the matrix lists a project only with a run that passed every check it ran. A run with a
failing check writes no row and no file, for tier 1 evidence, a tier 2 attestation and a maintainer run; the run queue
and the weekly check leave a listed row as it is; tools/matrix_withdraw.py withdraws it once the project has the
private report; and no failing check id reaches the matrix, the Pages files, README.md or anything the tools print."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import matrix_rows as M  # noqa: E402
from test_attestation import give_number, make_attestation  # noqa: E402

TOOLS = os.path.join(ROOT, "tools")
ISSUE = "https://github.com/example/example-pay/issues/7"
COMMIT = "c0ffee" + "0" * 34
PIN = {"tag": "v1.6.0", "commit": "69bc4a7adf05983795904639ef12c431742ff850", "version": "1.6.0"}
MESSAGE = "withdrawn: latest run did not pass every check"
MARKER = "ZQX9LEAKMARK"
PUBLIC = ("matrix", os.path.join("docs", "site"), "README.md", os.path.join("docs", "MATRIX.md"))


def tool(name: str, *args: str, env: dict | None = None) -> tuple[int, str, str]:
    p = subprocess.run([sys.executable, os.path.join(TOOLS, name), *args], capture_output=True, text=True, env=env)
    return p.returncode, p.stdout, p.stderr


def digest(root: str) -> dict[str, str]:
    """Every file under root and its hash: a run that changes no file leaves this equal."""
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def make_root(pin: dict | None = None) -> str:
    root = tempfile.mkdtemp()
    for d in ("matrix", os.path.join("evidence", "impl-matrix"), "docs"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d))
    shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(root, "README.md"))
    p = os.path.join(root, "matrix", "queue", "suite.json")
    d = json.load(open(p))
    d.update(pin or PIN)
    json.dump(d, open(p, "w"))
    row = {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay", "type": "sdk",
           "repo": "https://github.com/example/example-pay", "site": None, "languages": ["TypeScript"],
           "chains": ["EVM"], "networks": ["eip155:84532"], "environments": ["testnet"],
           "testnet_endpoint": "https://example.com/paid", "version": "1.4.0", "contact": "@example",
           "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True, "hook": True},
           "source_issue": ISSUE, "evidence": None, "tier": None, "attestation": None,
           "program_start": "2026-10-25", "program_end": "2027-04-25"}
    json.dump(row, open(os.path.join(root, "matrix", "rows", "example-pay.json"), "w"), indent=1)
    give_number(root, "example-pay", "example/example-pay")   # XC-446
    assert tool("matrix_rows.py", "--write", "--root", root)[0] == 0
    return root


def tier1_run(fail: str | None = None, warn: bool = False, empty: bool = False) -> dict:
    """The run queue's external run, every check passing; fail names a check that fails instead."""
    run = json.load(open(os.path.join(ROOT, "tests", "tier1_run.json")))
    for r in run["results"]:
        if empty:
            r["checks"] = []
        for c in r.get("checks", []):
            if c.get("check", "").startswith("P5 "):
                c["pass"] = True
                c.pop("detail", None)
        if fail and r.get("checks") is not None:
            r["checks"].append({"check": f"{fail} a planted check", "pass": False,
                                "severity": "warning" if warn else "error", "detail": {"problems": [fail]}})
            fail = None
    return run


def probe_run(statuses: dict[str, str]) -> dict:
    """A maintainer's probe run (the shape tools/row_from_evidence.py lists): one entry per check."""
    run = json.load(open(os.path.join(ROOT, "evidence", "impl-matrix", "express-2.28.0", "run.json")))
    run["results"] = [{"id": k, "check": f"{k} check", "status": v} for k, v in statuses.items()]
    return run


def bundle(doc: dict) -> str:
    d = tempfile.mkdtemp()
    json.dump(doc, open(os.path.join(d, "run.json"), "w"), indent=1)
    return d


class RowRefusal(unittest.TestCase):
    """AC01: one failing check writes no row and no file; passes and not-applicable checks write; zero checks writes
    nothing."""

    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)

    def refused(self, rc: int, out: str, before: dict, line: str) -> None:
        self.assertEqual(rc, 3, out)
        self.assertEqual(out.strip().splitlines(), [line], out)
        self.assertEqual(digest(self.root), before)

    def listed_rows_never_fail(self) -> None:
        rows, _ = M.load_rows(self.root)
        compat = M.compat_rows(self.root)
        for r in rows:
            _, got = M.results_of(r, M.run_of(r, compat), self.root)
            self.assertEqual((got.get("counts") or {}).get("failed", 0), 0, r["slug"])
        self.assertEqual(M.consistency(rows, self.root), [])

    def test_tier1_evidence_with_one_failing_check_writes_nothing(self) -> None:
        for warn in (False, True):  # a warning is not a pass either
            b = bundle(tier1_run(fail="P9", warn=warn))
            self.addCleanup(shutil.rmtree, b, True)
            before = digest(self.root)
            rc, out, err = tool("row_from_evidence.py", b, "--row", "example-pay", "--consent", ISSUE,
                                "--root", self.root)
            self.refused(rc, out + err, before, "row_from_evidence: not listed: a check failed; results go to "
                                                "the project privately")
            self.assertFalse(os.path.exists(os.path.join(self.root, "evidence", "impl-matrix", "example-pay")))
        self.listed_rows_never_fail()

    def test_tier2_attestation_with_one_failing_check_writes_nothing(self) -> None:
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"}, results={"R13": {"status": "fail"}})
        before = digest(self.root)
        rc, out, err = tool("attestation.py", "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                            "--now", "2026-10-25T00:00:00Z", "--root", self.root, "--apply")
        self.refused(rc, out + err, before, "attestation: not listed: a check failed; results go to the project "
                                            "privately")
        self.assertFalse(os.path.exists(os.path.join(self.root, "matrix", "attestations", "example-pay.json")))
        self.listed_rows_never_fail()

    def test_maintainer_run_with_one_failing_check_writes_nothing(self) -> None:
        for bad in ("fail", "unsupported", "not_run", "warn", "error", "strange"):
            b = bundle(probe_run({"P1": "pass", "P2": "not_applicable", "P3": bad}))
            self.addCleanup(shutil.rmtree, b, True)
            before = digest(self.root)
            rc, out, err = tool("row_from_evidence.py", b, "--row", "mine-1.0.0", "--consent", ISSUE,
                                "--root", self.root)
            self.refused(rc, out + err, before, "row_from_evidence: not listed: a check failed; results go to "
                                                "the project privately")
        self.listed_rows_never_fail()

    def test_passes_and_not_applicable_checks_write_the_row(self) -> None:
        b = bundle(probe_run({"P1": "pass", "P2": "not_applicable", "P3": "pass"}))
        self.addCleanup(shutil.rmtree, b, True)
        rc, out, err = tool("row_from_evidence.py", b, "--row", "mine-1.0.0", "--consent", ISSUE, "--root", self.root)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(os.path.isfile(os.path.join(self.root, "evidence", "impl-matrix", "mine-1.0.0", "run.json")))
        import row_from_evidence as E
        written = json.load(open(os.path.join(self.root, "evidence", "impl-matrix", "mine-1.0.0", "run.json")))
        self.assertEqual(sorted(set(E.outcomes(written))), ["na", "pass"])  # what is written never holds a fail
        self.root = make_root()  # the probe row above has no matrix/rows entry, so the attestation runs in its own root
        self.addCleanup(shutil.rmtree, self.root, True)
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"})
        rc, out, err = tool("attestation.py", "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                            "--now", "2026-10-25T00:00:00Z", "--root", self.root, "--apply")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))["tier"],
                         "full-suite-self-hosted")
        self.listed_rows_never_fail()

    def test_a_run_with_zero_checks_run_writes_nothing(self) -> None:
        no_run = "not listed: no check ran"
        for name, doc in (("probe", probe_run({"P1": "not_applicable", "P2": "not_applicable"})),
                          ("tier 1", tier1_run(empty=True))):
            b = bundle(doc)
            self.addCleanup(shutil.rmtree, b, True)
            before = digest(self.root)
            rc, out, err = tool("row_from_evidence.py", b, "--row", "mine-1.0.0", "--consent", ISSUE,
                                "--root", self.root)
            self.assertEqual(digest(self.root), before, name)
            self.assertEqual((rc, out.strip()), (3, f"row_from_evidence: {no_run}"), f"{name}: {err}")
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"})
        doc = json.load(open(f))
        doc["results"] = {k: {"status": "not_run"} for k in doc["results"]}
        json.dump(doc, open(f, "w"))
        before = digest(self.root)
        rc, out, err = tool("attestation.py", "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                            "--now", "2026-10-25T00:00:00Z", "--root", self.root, "--apply")
        self.refused(rc, out + err, before, f"attestation: {no_run}")


class Withdrawal(unittest.TestCase):
    """AC02: a listed row whose new run fails stays as it is (no file change, no pull request); the maintainer withdraws
    it with the report reference; --due lists rows to withdraw."""

    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"})
        rc, out, err = tool("attestation.py", "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                            "--now", "2026-10-25T00:00:00Z", "--root", self.root, "--apply")
        assert rc == 0, out + err
        self.private = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.private, True)
        self.bin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.calls = os.path.join(self.bin, "calls.jsonl")
        for exe in ("git", "gh"):  # stand-ins that record their arguments: nothing reaches GitHub
            p = os.path.join(self.bin, exe)
            with open(p, "w") as fh:
                fh.write(f"#!{sys.executable}\nimport json, sys\nopen({self.calls!r}, 'a').write("
                         f"json.dumps([{exe!r}] + sys.argv[1:]) + '\\n')\n")
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        self.env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ.get("PATH", "")}

    def failing_attestation(self) -> tuple[str, str]:
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"}, results={"R13": {"status": "fail"}},
                                generated_at="2026-10-22T10:00:00Z")
        return f, g

    def green(self) -> None:
        for name, args in (("matrix_rows.py", ["--check"]), ("attestation.py", ["check"]),
                           ("compat_matrix.py", ["--check"])):
            rc, out, err = tool(name, *args, "--root", self.root)
            self.assertEqual(rc, 0, f"{name}: {out}{err}")

    def test_the_run_queue_leaves_a_listed_row_as_it_is(self) -> None:
        b = bundle(tier1_run(fail="P9"))
        self.addCleanup(shutil.rmtree, b, True)
        before = digest(self.root)
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "run_queue.py"), "publish", "--bundle", b, "--slug",
                            "example-pay", "--ref", "v1.6.0", "--version", "1.6.0", "--root", self.root],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.strip(), "publish: example-pay: no change to the row")
        self.assertEqual(digest(self.root), before)
        self.assertFalse(os.path.exists(self.calls))  # no git, no pull request

    def test_the_weekly_check_leaves_a_listed_row_as_it_is(self) -> None:
        f, g = self.failing_attestation()
        os.replace(f, os.path.join(self.private, "a.json"))
        os.replace(g, os.path.join(self.private, "g.json"))
        facts = os.path.join(self.private, "facts.json")
        json.dump({"example-pay": {"latest": "v1.5.0", "latest_commit": COMMIT, "default_branch_commit": "b" * 40,
                                   "attest": {"file": os.path.join(self.private, "a.json"),
                                              "gh_json": os.path.join(self.private, "g.json")}}}, open(facts, "w"))
        reqs = os.path.join(self.private, "req.jsonl")
        before = digest(self.root)
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "matrix_freshness.py"), "--today", "2026-10-25",
                            "--root", self.root, "--facts", facts, "--requests", reqs],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("example-pay: no change to the row", p.stdout)
        self.assertEqual(digest(self.root), before)
        self.assertFalse(os.path.exists(reqs))
        self.assertFalse(os.path.exists(self.calls))

    def test_withdrawal_without_a_report_is_refused(self) -> None:
        before = digest(self.root)
        for extra in ([], ["--report"], ["--report", ""], ["--report", "--no-pr"]):
            p = subprocess.run([sys.executable, os.path.join(TOOLS, "matrix_withdraw.py"), "--slug", "example-pay",
                                "--root", self.root, *extra], capture_output=True, text=True, env=self.env)
            self.assertEqual(p.returncode, 1, f"{extra}: {p.stdout}")
            self.assertIn("refused, nothing written", p.stdout)
            self.assertEqual(digest(self.root), before, extra)
        self.assertFalse(os.path.exists(self.calls))

    def test_withdrawal_deletes_the_row_and_greys_the_badge(self) -> None:
        report = "private-report-" + MARKER
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "matrix_withdraw.py"), "--slug", "example-pay",
                            "--report", report, "--root", self.root], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "matrix", "attestations", "example-pay.json")))
        self.assertEqual(json.load(open(os.path.join(self.root, "matrix", "withdrawn.json"))), ["example-pay"])
        svg = open(os.path.join(self.root, "docs", "site", "badge", "example-pay.svg")).read()
        self.assertIn(">not listed<", svg)
        self.assertIn("#9e9e9e", svg)
        self.assertNotIn("checks", svg)
        self.green()
        calls = [json.loads(x) for x in open(self.calls).read().splitlines()]
        commit = next(c for c in calls if c[:2] == ["git", "commit"])
        self.assertEqual(commit, ["git", "commit", "-q", "-m", MESSAGE])
        pr = next(c for c in calls if c[:3] == ["gh", "pr", "create"])
        self.assertEqual(pr[pr.index("--title") + 1], MESSAGE)
        self.assertEqual(pr[pr.index("--body") + 1], MESSAGE)
        self.assertEqual(len(pr), 11, pr)  # gh pr create --base main --head BRANCH --title MESSAGE --body MESSAGE
        # The report reference reaches no file, argument or output.
        self.assertNotIn(MARKER, json.dumps(calls) + p.stdout + p.stderr)
        for rel, _ in digest(self.root).items():
            self.assertNotIn(MARKER, open(os.path.join(self.root, rel), errors="replace").read(), rel)

    def test_withdrawal_of_a_tier1_row_removes_its_evidence(self) -> None:
        b = bundle(tier1_run())
        self.addCleanup(shutil.rmtree, b, True)
        root = make_root()
        self.addCleanup(shutil.rmtree, root, True)
        rc, out, err = tool("run_queue.py", "publish", "--bundle", b, "--slug", "example-pay", "--ref", "v1.6.0",
                            "--version", "1.6.0", "--root", root)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(os.path.isdir(os.path.join(root, "evidence", "impl-matrix", "example-pay")))
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "matrix_withdraw.py"), "--slug", "example-pay",
                            "--report", "r-1", "--root", root, "--no-pr"], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(os.path.exists(os.path.join(root, "evidence", "impl-matrix", "example-pay")))
        self.assertFalse(os.path.exists(self.calls))
        self.root = root
        self.green()

    def test_due_lists_a_row_whose_latest_run_did_not_pass(self) -> None:
        results = os.path.join(self.private, "results", "example-pay")
        os.makedirs(results)
        f, _ = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"}, generated_at="2026-10-15T10:00:00Z")
        os.replace(f, os.path.join(results, "1-pass.json"))
        f, _ = self.failing_attestation()
        os.replace(f, os.path.join(results, "2-fail.json"))
        before = digest(self.root)
        args = ["--due", "--results", os.path.join(self.private, "results"), "--root", self.root]
        rc, out, err = tool("matrix_withdraw.py", *args, "--today", "2026-10-30")
        self.assertEqual((rc, out.strip()), (0, "example-pay: latest run did not pass, 8 days ago"), err)
        rc, out, err = tool("matrix_withdraw.py", *args, "--today", "2026-11-05")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("example-pay: latest run did not pass, 14 days ago", out)
        self.assertEqual(digest(self.root), before)
        # A later passing run clears it.
        f, _ = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"}, generated_at="2026-11-01T10:00:00Z")
        os.replace(f, os.path.join(results, "3-pass.json"))
        rc, out, err = tool("matrix_withdraw.py", *args, "--today", "2026-11-05")
        self.assertEqual((rc, out.strip()), (0, ""), err)
        # The results folder must not be in the repository.
        rc, out, err = tool("matrix_withdraw.py", "--due", "--results", os.path.join(self.root, "matrix"),
                            "--root", self.root)
        self.assertEqual(rc, 2, out)


class NoLeak(unittest.TestCase):
    """AC03: a planted failing check id appears in no public file and in nothing the tools print."""

    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.out = ""

    def run_tool(self, name: str, *args: str) -> int:
        rc, out, err = tool(name, *args)
        self.out += out + err
        return rc

    def assert_no_marker(self) -> None:
        self.assertNotIn(MARKER, self.out)
        for top in PUBLIC:
            p = os.path.join(self.root, top)
            files = [p] if os.path.isfile(p) else [os.path.join(d, f) for d, _, fs in os.walk(p) for f in fs]
            for fp in files:
                self.assertNotIn(MARKER, open(fp, errors="replace").read(), os.path.relpath(fp, self.root))

    def test_a_failing_tier1_and_maintainer_run_print_and_write_no_check_id(self) -> None:
        for doc in (tier1_run(fail=MARKER), probe_run({"P1": "pass", MARKER: "fail"})):
            b = bundle(doc)
            self.addCleanup(shutil.rmtree, b, True)
            self.assertEqual(self.run_tool("row_from_evidence.py", b, "--row", "example-pay", "--consent", ISSUE,
                                           "--root", self.root), 3)
            self.assertEqual(self.run_tool("run_queue.py", "publish", "--bundle", b, "--slug", "example-pay", "--ref",
                                           "v1.6.0", "--version", "1.6.0", "--root", self.root), 0)
        self.assert_no_marker()

    def test_a_failing_attestation_prints_and_writes_no_check_id(self) -> None:
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"},
                                results={MARKER: {"status": "fail", "reason": MARKER}})
        self.assertEqual(self.run_tool("attestation.py", "verify", "--file", f, "--gh-json", g, "--slug",
                                       "example-pay", "--now", "2026-10-25T00:00:00Z", "--root", self.root,
                                       "--apply"), 3)
        private = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, private, True)
        facts = os.path.join(private, "facts.json")
        json.dump({"example-pay": {"latest": "v1.4.0", "attest": {"file": f, "gh_json": g}}}, open(facts, "w"))
        self.run_tool("matrix_freshness.py", "--today", "2026-10-25", "--root", self.root, "--facts", facts)
        os.makedirs(os.path.join(private, "example-pay"))
        shutil.copy2(f, os.path.join(private, "example-pay", "run.json"))
        self.run_tool("matrix_withdraw.py", "--due", "--results", private, "--root", self.root, "--today", "2026-11-30")
        self.assertIn("example-pay: latest run did not pass", self.out)
        self.assert_no_marker()

    def test_the_checks_print_no_check_id(self) -> None:
        f, g = make_attestation(self.root, suite={"ref": "v1", "version": "1.6.0"})
        self.assertEqual(self.run_tool("attestation.py", "verify", "--file", f, "--gh-json", g, "--slug",
                                       "example-pay", "--now", "2026-10-25T00:00:00Z", "--root", self.root,
                                       "--apply"), 0)
        # A committed attestation edited to hold a failing check: the checks ask for withdrawal, naming no check.
        p = os.path.join(self.root, "matrix", "attestations", "example-pay.json")
        doc = json.load(open(p))
        doc["attestation"]["results"]["R13"] = {"status": "fail"}
        doc["attestation"]["results"][MARKER] = {"status": "fail"}
        json.dump(doc, open(p, "w"))
        self.assertEqual(self.run_tool("attestation.py", "check", "--root", self.root), 1)
        self.assertEqual(self.run_tool("matrix_rows.py", "--check", "--root", self.root), 1)
        self.assertIn("withdraw the row (tools/matrix_withdraw.py)", self.out)
        self.assertNotIn(MARKER, self.out)
        os.remove(p)  # the committed file was planted by this test, not by a tool
        self.assert_no_marker()


if __name__ == "__main__":
    unittest.main()
