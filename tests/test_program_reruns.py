"""XC-228: program dates from opt-in or the first report, reruns inside the free period with consent, no change on failure."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import matrix_rows as MR  # noqa: E402
import owner_add as OA  # noqa: E402
import release_watch as RW  # noqa: E402

ISSUE = "https://github.com/atsp-protocol/x402-conformance/issues/7"
NPM = "https://registry.npmjs.org/demo-pkg"
HOOK = ("- [X] Install the notify hook so each new release joins the x402-conformance run queue\n"
        "- [X] Optional reruns: rerun the same checks on each new release of my project and of the suite "
        "during the free period")


def body(**over: str) -> str:
    f = {
        "Project name": "Example Pay", "Type": "SDK", "Repository URL": "https://github.com/example/example-pay",
        "Docs or site URL": "_No response_", "Languages": "TypeScript", "Chain families": "EVM",
        "Networks (CAIP-2 ids)": "eip155:84532", "Environments you offer": "testnet",
        "Testnet endpoint URL (if any)": "https://sandbox.example.com/paid",
        "Version or commit": "1.4.0", "Full-suite run with an attestation (optional)": "_No response_",
        "Public contact handle": "@example",
        "Consent": "- [X] I'm authorised to list this project, and I agree to list this project in the public matrix.\n"
                   "- [X] I agree that its public results are published under CC BY 4.0 (DATA-LICENSE)\n"
                   "- [X] I agree to testnet-only probes of the endpoints above, never mainnet.\n"
                   "- [X] Display the badge in our README with attribution to Optitransfer/x402-conformance",
        "Free run program": HOOK,
    }
    f.update(over)
    return "\n\n".join(f"### {k}\n\n{v}" for k, v in f.items()) + "\n"


def temp_tree() -> str:
    root = tempfile.mkdtemp(prefix="xc228-")
    shutil.copytree(os.path.join(ROOT, "matrix", "schema"), os.path.join(root, "matrix", "schema"))
    shutil.copytree(os.path.join(ROOT, "evidence", "impl-matrix"), os.path.join(root, "evidence", "impl-matrix"))
    ev = os.path.join(root, "evidence", "impl-matrix")
    for name in os.listdir(ev):
        readme = os.path.join(ev, name, "README.md")
        if os.path.isfile(readme) and "Listed with the project's consent:" in open(readme, encoding="utf-8").read():
            shutil.rmtree(os.path.join(ev, name))
    shutil.copytree(os.path.join(ROOT, "docs"), os.path.join(root, "docs"))
    cp = os.path.join(root, "docs", "compat-matrix.json")
    compat = json.loads(Path(cp).read_text(encoding="utf-8"))
    compat["rows"] = [r for r in compat["rows"] if r.get("row") in os.listdir(ev)]
    Path(cp).write_text(json.dumps(compat, indent=1), encoding="utf-8")
    os.makedirs(os.path.join(root, "matrix", "rows"), exist_ok=True)
    return root


class Dates(unittest.TestCase):
    def test_form_opt_in_date_and_update_keeps_dates(self):
        root = temp_tree()
        self.addCleanup(shutil.rmtree, root, True)
        issue = os.path.join(root, "issue.md")
        Path(issue).write_text(body(), encoding="utf-8")
        tool = os.path.join(ROOT, "tools", "matrix_rows.py")
        r = subprocess.run([sys.executable, tool, "--from-issue", issue, "--issue-url", ISSUE, "--root", root,
                            "--today", "2026-10-25"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        p = os.path.join(root, "matrix", "rows", "example-pay.json")
        row = json.loads(Path(p).read_text())
        self.assertEqual((row["program_start"], row["program_end"]), ("2026-10-25", "2027-04-25"))
        self.assertTrue(row["consent"]["reruns"])
        # a later update from the form keeps the original dates, never a later rerun date
        Path(issue).write_text(body(**{"Version or commit": "1.5.0"}), encoding="utf-8")
        r = subprocess.run([sys.executable, tool, "--from-issue", issue, "--issue-url", ISSUE, "--root", root,
                            "--today", "2026-11-20"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        row = json.loads(Path(p).read_text())
        self.assertEqual((row["program_start"], row["program_end"]), ("2026-10-25", "2027-04-25"))

    def test_owner_add_row_uses_written_agreement_date(self):
        o = {"--slug": "example-pay", "--repo": "https://github.com/example/example-pay", "--category": "sdk",
             "--version": "1.4.0", "--mode": "live", "--url": "https://example.com/paid",
             "--consent-date": "2026-10-15"}
        cl = {"findings": [], "unpaid_post": False, "reruns": False}
        result = {"passed": True, "checks": [{"id": "S0", "pass": True}], "suite": {"version": "1.8.0"},
                  "requests": 0}
        row, _ = OA.build(o, result, cl)
        self.assertEqual((row["program_start"], row["program_end"]), ("2026-10-15", "2027-04-15"))

    def test_earlier_emailed_report_date_is_the_start_and_a_later_one_is_ignored(self):
        base = {"--slug": "example-pay", "--repo": "https://github.com/example/example-pay", "--category": "sdk",
                "--version": "1.4.0", "--mode": "live", "--url": "https://example.com/paid",
                "--consent-date": "2026-10-15"}
        cl = {"findings": [], "unpaid_post": False, "reruns": True}
        result = {"passed": True, "checks": [{"id": "S0", "pass": True}], "suite": {"version": "1.8.0"},
                  "requests": 0}
        row, _ = OA.build({**base, "--first-report-date": "2026-09-01"}, result, cl)
        self.assertEqual((row["program_start"], row["program_end"]), ("2026-09-01", "2027-03-01"))
        self.assertTrue(row["consent"]["reruns"])
        row2, _ = OA.build({**base, "--first-report-date": "2026-11-01"}, result, cl)
        self.assertEqual((row2["program_start"], row2["program_end"]), ("2026-10-15", "2027-04-15"))

    def test_watchlist_uses_earlier_of_report_and_opt_in_dates(self):
        d = Path(tempfile.mkdtemp(prefix="xc228w-"))
        self.addCleanup(shutil.rmtree, d, True)
        p = d / "wl.json"
        p.write_text(json.dumps({"projects": [
            {"project": "demo-pkg", "last_tested": "1.2.0", "report_date": "2026-09-01",
             "opt_in_date": "2026-08-15", "feeds": [{"type": "npm", "name": "demo-pkg"}]},
            {"project": "demo-two", "last_tested": "1.0.0", "report_date": "2026-07-01",
             "opt_in_date": "2026-09-01", "feeds": [{"type": "npm", "name": "demo-two"}]}]}), encoding="utf-8")
        got = {p["project"]: p for p in RW.load_watchlist(str(p))}
        self.assertEqual((got["demo-pkg"]["start"].isoformat(), got["demo-pkg"]["end"].isoformat()),
                         ("2026-08-15", "2027-02-15"))
        self.assertEqual((got["demo-two"]["start"].isoformat(), got["demo-two"]["end"].isoformat()),
                         ("2026-07-01", "2027-01-01"))


class Window(unittest.TestCase):
    def setUp(self):
        self.root = temp_tree()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.queue = os.path.join(self.root, "queue")
        self.digest = os.path.join(self.root, "digest.md")
        self.facts = os.path.join(self.root, "facts.json")
        self.wl = os.path.join(self.root, "wl.json")
        self.row_path = os.path.join(self.root, "matrix", "rows", "example-pay.json")
        os.makedirs(os.path.join(self.root, "matrix", "queue"), exist_ok=True)
        Path(os.path.join(self.root, "matrix", "queue", "caps.json")).write_text(json.dumps(
            {"max_testnet_spend_per_run": 0, "max_testnet_spend_per_day": 0, "min_probe_interval_s": 5,
             "max_runs_per_day": 10, "min_hours_between_runs_per_slug": 24, "networks": ["eip155:84532"]}))
        Path(os.path.join(self.root, "matrix", "queue", "suite.json")).write_text(json.dumps(
            {"tag": "v1.7.2", "accepted": [{"tag": "v1.7.2", "until": None}]}))
        self.row({"version": "1.2.0"})
        Path(self.wl).write_text(json.dumps({"projects": [
            {"project": "demo-pkg", "slug": "example-pay", "last_tested": "1.2.0",
             "report_date": "2026-06-01", "feeds": [{"type": "npm", "name": "demo-pkg"}]}]}), encoding="utf-8")
        self.write_facts("1.2.0")

    def row(self, over: dict) -> None:
        r = {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay", "type": "sdk",
             "repo": "https://github.com/example/example-pay", "languages": ["TypeScript"], "chains": ["EVM"],
             "networks": ["eip155:84532"], "environments": ["testnet"],
             "testnet_endpoint": "https://sandbox.example.com/paid", "version": "1.2.0", "contact": "@example",
             "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                         "hook": True, "reruns": True},
             "source_issue": ISSUE, "evidence": None, "tier": None, "attestation": None,
             "program_start": "2026-06-01", "program_end": "2026-12-01"}
        r.update(over)
        Path(self.row_path).write_text(json.dumps(r, indent=1) + "\n")

    def write_facts(self, latest: str) -> None:
        Path(self.facts).write_text(json.dumps({NPM: {"dist-tags": {"latest": latest}}}))

    def watch(self, today: str) -> int:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return RW.main(["watch", "--watchlist", self.wl, "--queue", self.queue, "--digest", self.digest,
                            "--facts", self.facts, "--today", today, "--root", self.root])

    def entry(self, name: str = "example-pay.json") -> dict | None:
        p = Path(self.queue) / name
        return json.loads(p.read_text()) if p.exists() else None

    def test_project_release_inside_period_queues_exactly_one_rerun(self):
        self.write_facts("1.3.0")
        self.assertEqual(self.watch("2026-08-01"), 0)
        e = self.entry()
        self.assertEqual((e["state"], e["auto"], e["new_version"]), ("approved", True, "1.3.0"))
        before = Path(self.queue, "example-pay.json").read_text()
        self.assertEqual(self.watch("2026-08-02"), 0)
        self.assertEqual(Path(self.queue, "example-pay.json").read_text(), before)
        self.assertEqual([n for n in os.listdir(self.queue) if n.endswith(".json")], ["example-pay.json"])

    def test_outside_period_no_rerun_and_the_row_keeps_its_result(self):
        before = Path(self.row_path).read_bytes()
        self.write_facts("1.3.0")
        self.assertEqual(self.watch("2026-12-02"), 0)
        e = self.entry()
        self.assertTrue(e["state"].startswith("expired: free period ended 2026-12-01"))
        self.assertNotEqual(e.get("auto"), True)
        self.assertEqual(Path(self.row_path).read_bytes(), before)

    def test_suite_release_inside_period_queues_one_rerun(self):
        self.assertEqual(self.watch("2026-08-01"), 0)
        self.assertIsNone(self.entry("example-pay.suite.json"))
        Path(os.path.join(self.root, "matrix", "queue", "suite.json")).write_text(json.dumps(
            {"tag": "v1.8.0", "accepted": [{"tag": "v1.8.0", "until": None}]}))
        self.assertEqual(self.watch("2026-08-02"), 0)
        e = self.entry("example-pay.suite.json")
        self.assertIsNotNone(e)
        self.assertEqual((e["trigger"], e["suite_tag"], e["state"], e["auto"]),
                         ("suite", "v1.8.0", "approved", True))
        before = Path(self.queue, "example-pay.suite.json").read_text()
        self.assertEqual(self.watch("2026-08-03"), 0)
        self.assertEqual(Path(self.queue, "example-pay.suite.json").read_text(), before)

    def test_suite_release_outside_period_queues_nothing(self):
        self.assertEqual(self.watch("2026-12-01"), 0)
        Path(os.path.join(self.root, "matrix", "queue", "suite.json")).write_text(json.dumps(
            {"tag": "v1.8.0", "accepted": [{"tag": "v1.8.0", "until": None}]}))
        self.assertEqual(self.watch("2026-12-02"), 0)
        self.assertIsNone(self.entry("example-pay.suite.json"))


class Consent(unittest.TestCase):
    def test_schema_and_form_carry_the_optional_reruns_consent(self):
        schema = json.loads(Path(ROOT, "matrix", "schema", "row.schema.json").read_text())
        consent = schema["properties"]["consent"]
        self.assertIn("reruns", consent["properties"])
        self.assertNotIn("reruns", consent.get("required", []))
        form = Path(ROOT, ".github", "ISSUE_TEMPLATE", "matrix-row.yml").read_text()
        self.assertIn("reruns", form)
        row, _, bad = MR.from_issue(body(), ISSUE, "2026-08-01")
        self.assertEqual(bad, [])
        self.assertTrue(row["consent"]["reruns"])

    def test_with_reruns_consent_the_queue_entry_runs_without_a_separate_go(self):
        d = Path(tempfile.mkdtemp(prefix="xc228c-"))
        self.addCleanup(shutil.rmtree, d, True)
        root = d / "tree"
        (root / "matrix" / "rows").mkdir(parents=True)
        (root / "matrix" / "queue").mkdir(parents=True)
        (root / "matrix" / "queue" / "caps.json").write_text(json.dumps({"min_probe_interval_s": 7}))
        row = {"slug": "demo-pkg", "version": "1.2.0", "testnet_endpoint": "https://sandbox.example.com/paid",
               "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                           "hook": True, "reruns": True, "unpaid_head": True},
               "program_start": "2026-06-01", "program_end": "2026-12-01"}
        (root / "matrix" / "rows" / "demo-pkg.json").write_text(json.dumps(row))
        wl = d / "wl.json"
        wl.write_text(json.dumps({"projects": [{"project": "demo-pkg", "last_tested": "1.2.0",
                                                "report_date": "2026-06-01",
                                                "feeds": [{"type": "npm", "name": "demo-pkg"}]}]}))
        facts = d / "facts.json"
        facts.write_text(json.dumps({NPM: {"dist-tags": {"latest": "1.3.0"}}}))
        queue, digest = d / "q", d / "digest.md"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = RW.main(["watch", "--watchlist", str(wl), "--queue", str(queue), "--digest", str(digest),
                          "--facts", str(facts), "--today", "2026-08-01", "--root", str(root)])
        self.assertEqual(rc, 0, err.getvalue())
        ep = queue / "demo-pkg.json"
        e = json.loads(ep.read_text())
        self.assertEqual((e["state"], e["auto"], e["approved_by"]), ("approved", True, "consent.reruns"))
        self.assertEqual(e["limits"], {"endpoint": "https://sandbox.example.com/paid", "unpaid_head": True,
                                       "max_requests": 8, "min_interval": 7})
        # no separate approve step: the automatic approval can be marked done
        self.assertEqual(RW.main(["done", "--entry", str(ep), "--report", "reports/demo-1.3.0"]), 0)
        self.assertEqual(json.loads(ep.read_text())["state"], "done")

    def test_without_reruns_consent_the_rerun_waits_for_the_owners_go(self):
        d = Path(tempfile.mkdtemp(prefix="xc228c2-"))
        self.addCleanup(shutil.rmtree, d, True)
        root = d / "tree"
        (root / "matrix" / "rows").mkdir(parents=True)
        row = {"slug": "demo-pkg", "version": "1.2.0", "testnet_endpoint": "https://sandbox.example.com/paid",
               "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True, "hook": True},
               "program_start": "2026-06-01", "program_end": "2026-12-01"}
        (root / "matrix" / "rows" / "demo-pkg.json").write_text(json.dumps(row))
        wl = d / "wl.json"
        wl.write_text(json.dumps({"projects": [{"project": "demo-pkg", "last_tested": "1.2.0",
                                                "report_date": "2026-06-01",
                                                "feeds": [{"type": "npm", "name": "demo-pkg"}]}]}))
        facts = d / "facts.json"
        facts.write_text(json.dumps({NPM: {"dist-tags": {"latest": "1.3.0"}}}))
        queue, digest = d / "q", d / "digest.md"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = RW.main(["watch", "--watchlist", str(wl), "--queue", str(queue), "--digest", str(digest),
                          "--facts", str(facts), "--today", "2026-08-01", "--root", str(root)])
        self.assertEqual(rc, 0, err.getvalue())
        e = json.loads((queue / "demo-pkg.json").read_text())
        self.assertEqual(e["state"], "awaiting-owner-go")
        self.assertNotIn("auto", e)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(RW.main(["approve", "--entry", str(queue / "demo-pkg.json"), "--by", "mgillr",
                                      "--today", "2026-08-01"]), 0)
        self.assertEqual(json.loads((queue / "demo-pkg.json").read_text())["state"], "approved")


class FailChangesNothing(unittest.TestCase):
    def test_a_failing_rerun_leaves_row_and_public_tree_byte_identical(self):
        root = temp_tree()
        self.addCleanup(shutil.rmtree, root, True)
        row = {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay",
               "type": "sdk", "repo": "https://github.com/example/example-pay", "site": None,
               "languages": ["TypeScript"], "chains": ["EVM"], "networks": ["eip155:84532"],
               "environments": ["testnet"], "testnet_endpoint": "https://sandbox.example.com/paid",
               "version": "1.4.0", "contact": "@example",
               "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                           "hook": True, "reruns": True},
               "source_issue": ISSUE, "evidence": None, "tier": None, "attestation": None,
               "program_start": "2026-06-01", "program_end": "2026-12-01"}
        numbers = {"example-pay": {"repository": "example/example-pay", "repository_number": 101, "owner_number": 202}}
        Path(root, "matrix", "repository-numbers.json").write_text(json.dumps(numbers))   # XC-446
        rp = Path(root, "matrix", "rows", "example-pay.json")
        rp.write_text(json.dumps(row, indent=1) + "\n")
        bundle = Path(root, "bundle")
        bundle.mkdir()
        run = json.loads(Path(ROOT, "tests", "tier1_run.json").read_text())
        # the fixture has a failing P5 check: a rerun that does not pass
        (bundle / "run.json").write_text(json.dumps(run))
        before = {str(p.relative_to(root)): p.read_bytes() for p in Path(root).rglob("*")
                  if p.is_file() and "bundle" not in p.parts}
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "run_queue.py"), "publish",
                            "--bundle", str(bundle), "--slug", "example-pay", "--ref", "v1.5.0", "--version", "1.5.0",
                            "--root", root], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        after = {str(q.relative_to(root)): q.read_bytes() for q in Path(root).rglob("*")
                 if q.is_file() and "bundle" not in q.parts}
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
