"""tools/compat_matrix.py: the committed matrix matches the evidence, and each way a row can drift from its evidence
is caught: a hand-edited table row, a row with no SHA256SUMS, a tampered run.json and a stale JSON."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "compat_matrix.py")


def run(*args: str, root: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, TOOL, *args, "--root", root], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class CompatMatrix(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copytree(os.path.join(ROOT, "evidence", "impl-matrix"), os.path.join(self.tmp, "evidence", "impl-matrix"))
        os.makedirs(os.path.join(self.tmp, "docs"))
        for f in ("MATRIX.md", "compat-matrix.json"):
            shutil.copy2(os.path.join(ROOT, "docs", f), os.path.join(self.tmp, "docs", f))
        shutil.copytree(os.path.join(ROOT, "docs", "site", "badge"), os.path.join(self.tmp, "docs", "site", "badge"))
        self.rows = sorted(os.listdir(os.path.join(self.tmp, "evidence", "impl-matrix")))
        self.baseline_rows = [n for n in self.rows
                              if "Listed with the project's consent:" not in open(os.path.join(
                                  self.tmp, "evidence", "impl-matrix", n, "README.md"), encoding="utf-8").read()]

    # ---------------- the real tree ----------------
    def test_committed_matrix_is_current(self) -> None:
        rc, out = run("--check", root=ROOT)
        self.assertEqual(rc, 0, out)
        self.assertIn("0 problem(s)", out)

    def test_at_least_five_rows_each_linking_run_and_hashes(self) -> None:
        with open(os.path.join(ROOT, "docs", "MATRIX.md"), encoding="utf-8") as f:
            md = f.read()
        table = md[md.index("<!-- compat-matrix:start -->"):md.index("<!-- compat-matrix:end -->")]
        rows = [line for line in table.splitlines() if line.startswith("| ") and "run.json" in line]
        self.assertGreaterEqual(len(rows), 5)
        for line in rows:
            self.assertIn("/run.json)", line)
            self.assertIn("/SHA256SUMS)", line)

    def test_control_an_untouched_copy_passes(self) -> None:
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 0, out)

    # ---------------- drift ----------------
    def test_a_hand_edited_table_row_is_detected(self) -> None:
        p = os.path.join(self.tmp, "docs", "MATRIX.md")
        with open(p, encoding="utf-8") as f:
            md = f.read()
        edited = md.replace(f"</a>{self.rows[0]} |", f"</a>{self.rows[0]} (edited by hand) |", 1)
        self.assertNotEqual(edited, md)
        with open(p, "w", encoding="utf-8") as f:
            f.write(edited)
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 1, out)
        self.assertIn("stale or hand-edited", out)

    def test_a_row_without_hashes_is_detected(self) -> None:
        os.remove(os.path.join(self.tmp, "evidence", "impl-matrix", self.rows[0], "SHA256SUMS"))
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"{self.rows[0]}: no SHA256SUMS", out)

    def test_a_tampered_run_is_detected(self) -> None:
        p = os.path.join(self.tmp, "evidence", "impl-matrix", self.rows[1], "run.json")
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n")
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"{self.rows[1]}: run.json does not match its hash", out)

    def test_a_stale_json_is_detected(self) -> None:
        p = os.path.join(self.tmp, "docs", "compat-matrix.json")
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n")
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 1, out)
        self.assertIn("compat-matrix.json is stale", out)

    def test_write_is_deterministic_and_repairs_a_stale_copy(self) -> None:
        p = os.path.join(self.tmp, "docs", "compat-matrix.json")
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n")
        rc, _ = run("--write", root=self.tmp)
        self.assertEqual(rc, 0)
        with open(p, encoding="utf-8") as f:
            first = f.read()
        run("--write", root=self.tmp)
        with open(p, encoding="utf-8") as f:
            self.assertEqual(f.read(), first)
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 0, out)


class RowFormat(unittest.TestCase):
    """XC-93 and XC-95: the row format (environment, passed/run, failed count only, date, links) and the badges."""

    setUp = CompatMatrix.setUp

    def table_rows(self, root: str) -> list[str]:
        with open(os.path.join(root, "docs", "MATRIX.md"), encoding="utf-8") as f:
            md = f.read()
        table = md[md.index("<!-- compat-matrix:start -->"):md.index("<!-- compat-matrix:end -->")]
        return [line for line in table.splitlines() if line.startswith("| <a id=")]

    def test_every_row_has_environment_counts_date_and_links(self) -> None:
        import json
        d = json.load(open(os.path.join(ROOT, "docs", "compat-matrix.json")))
        for r in d["rows"]:
            self.assertIn(r["environment"], ("testnet", "devnet", "live-not-run", "out-of-reach"))
            self.assertEqual(r["checks_passed"] + r["failed_count"], r["checks_run"])
        rows = self.table_rows(ROOT)
        self.assertEqual(len(rows), len(d["rows"]))
        for r, line in zip(d["rows"], rows, strict=False):
            cells = [c.strip() for c in line.strip("|").split("|")]
            # the count, and behind it, only where the run had checks with nothing to grade, which ones and why (XC-433)
            none = r.get("nothing_to_grade") or []
            why = rf" \({', '.join(none)} not applicable: [^|()]+\)" if none else ""
            self.assertRegex(cells[5], rf"^{r['checks_passed']}/{r['checks_run']}{why}$")
            self.assertRegex(cells[6], r"^\d+$")
            self.assertRegex(cells[7], r"^\[\d{4}-\d{2}-\d{2}\]\(\.\./evidence/.+/run\.json\)$")
            self.assertIn("(#rerun-or-get-listed)", cells[10])
            self.assertIn("template=check-proposal.yml", cells[11])

    def test_counts_come_from_the_run(self) -> None:
        import json
        row = self.baseline_rows[0]
        p = os.path.join(self.tmp, "evidence", "impl-matrix", row, "run.json")
        doc = json.load(open(p))
        doc["results"][0]["status"], doc["results"][0]["pass"] = "fail", False
        with open(p, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
        sums = os.path.join(self.tmp, "evidence", "impl-matrix", row, "SHA256SUMS")
        import hashlib
        lines = []
        for line in open(sums, encoding="utf-8"):
            h, name = line.split()
            fp = os.path.join(os.path.dirname(sums), name.lstrip("*"))
            lines.append(f"{hashlib.sha256(open(fp, 'rb').read()).hexdigest()}  {name}")
        with open(sums, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 1, out)
        self.assertIn("stale or hand-edited", out)
        self.assertEqual(run("--write", root=self.tmp)[0], 0)
        line = [x for x in self.table_rows(self.tmp) if f'id="row-{row}"' in x][0]
        cells = [c.strip() for c in line.strip("|").split("|")]
        n = len(doc["results"])
        self.assertEqual(cells[5], f"{n - 1}/{n}")
        self.assertEqual(cells[6], "1")
        self.assertNotIn(str(doc["results"][0]["check"]).split(" ")[0] + ",", line)

    def test_a_facilitators_run_by_arrangement_is_counted_check_by_check(self) -> None:
        d = os.path.join(self.tmp, "evidence", "impl-matrix", "demo-sui-facilitator")
        os.makedirs(d)

        def row(*failed: str, **solana: dict[str, object]) -> dict[str, object]:
            checks = [{"check": f"{i} a check", "pass": i not in failed, "severity": "error", "detail": solana.get(i)}
                      for i in ("S0", "S1", "S2", *solana, "F15")]
            at = "https://facilitator.example"
            doc = {"mode": "facilitator-unpaid", "run_by": "maintainer", "slug": "demo-sui-facilitator",
                   "version": "0.1.0+077135c", "target": at, "testnet_id": "sui:testnet", "tool": "x402-conformance 2.0.0",
                   "run_at": "2026-12-23T12:00:00Z", "results": [{"target": at, "http": 200, "checks": checks}]}
            issue = "https://github.com/atsp-protocol/x402-conformance/issues/1"
            text = {"README.md": f"# demo\n\nListed with the project's consent: {issue}\n", "run.json": json.dumps(doc)}
            sums = "".join(f"{hashlib.sha256(t.encode()).hexdigest()}  {n}\n" for n, t in text.items())
            for n, t in {**text, "SHA256SUMS": sums}.items():
                with open(os.path.join(d, n), "w", encoding="utf-8") as f:
                    f.write(t)
            rc, out = run("--write", root=self.tmp)
            self.assertEqual(rc, 0, out)
            with open(os.path.join(self.tmp, "docs", "compat-matrix.json"), encoding="utf-8") as f:
                return next(r for r in json.load(f)["rows"] if r["row"] == "demo-sui-facilitator")

        want = {"stack": "demo-sui-facilitator", "version": "0.1.0+077135c", "network": "sui:testnet", "environment": "testnet",
                "checks_run": 4, "checks_passed": 4, "failed_count": 0}
        got = row()
        self.assertEqual({k: got[k] for k in want}, want)
        # S3 and S4 without a Solana kind had nothing to grade: in the record, not in the count (XC-171)
        empty = {"S3": {"solana_v2_kinds": [], "v1_names_in_v2": []}, "S4": {"solana_exact_kinds": 0}}
        got = row(**empty)
        self.assertEqual({k: got[k] for k in want}, want)
        self.assertEqual((got["checks"]["S3"], got["checks"]["S4"]), ("not_applicable", "not_applicable"))
        with open(os.path.join(self.tmp, "docs", "MATRIX.md"), encoding="utf-8") as f:
            self.assertIn("| 4/4 (S3, S4 not applicable: no Solana kind of x402 version 2 for this check", f.read())
        got = row(S3={"solana_v2_kinds": [["exact", "solana:x"]], "v1_names_in_v2": []}, S4={"solana_exact_kinds": 1})
        self.assertEqual((got["checks_run"], got["checks_passed"]), (6, 6))
        got = row("S4", **empty)
        self.assertEqual((got["checks_run"], got["failed_count"]), (5, 1), "a fail is counted whatever it saw")
        got = row("S1")
        self.assertEqual((got["checks_passed"], got["failed_count"]), (3, 1))

    def test_a_hand_edited_count_is_detected(self) -> None:
        p = os.path.join(self.tmp, "docs", "MATRIX.md")
        md = open(p, encoding="utf-8").read()
        edited = md.replace(" | 11/11 | ", " | 12/12 | ", 1)
        self.assertNotEqual(edited, md)
        open(p, "w", encoding="utf-8").write(edited)
        rc, out = run("--check", root=self.tmp)
        self.assertEqual(rc, 1, out)

    def test_the_reference_baseline_has_no_badge_and_is_not_a_listing(self) -> None:
        # Opt-in (XC-96): a row without recorded consent is the suite's own baseline; badges belong to listed projects.
        md = open(os.path.join(ROOT, "docs", "MATRIX.md"), encoding="utf-8").read()
        for name in self.baseline_rows:
            line = next(x for x in md.splitlines() if f'id="row-{name}"' in x)
            self.assertIn("| baseline |", line)
            self.assertFalse(os.path.exists(os.path.join(ROOT, "docs", "site", "badge", f"{name}.svg")))

    def test_the_matrix_has_no_score_rank_or_certified_wording(self) -> None:
        # Our own headers and prose only: a third-party project name (for example agent-score) is not wording.
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from matrix_rows import own_text
        md = own_text(open(os.path.join(ROOT, "docs", "MATRIX.md"), encoding="utf-8").read())
        self.assertNotRegex(md, r"(?i)\bcertified\b|\boverall score\b|\branking\b|\branked\b")


def _wrong_versions(workflow: str, pinned: str) -> tuple[list[str], list[str]]:
    """The rows a matrix workflow starts, and those whose server runs on other packages than their name says. A server
    started from ts/dist has the packages ts/package.json pins; one started in $RUNNER_TEMP/<folder> has those that
    folder's own npm install names; a Python one has the pip-pinned SDK."""
    rows, wrong = [], []
    pip = re.search(r'pip install "x402\[[^]]*\]==([\d.]+)"', workflow)
    for row, start in re.findall(r'^ +([a-z]+-\d+\.\d+\.\d+)\) +port=\d+; start="([^"]*)"', workflow, re.M):
        stack, _, version = row.rpartition("-")
        rows.append(row)
        own = re.match(r"cd \$RUNNER_TEMP/(\S+) && PORT=\$port node (\w+)-server\.mjs$", start)
        if own:
            folder = re.escape(own.group(1))
            block = re.search(rf'cd "\$RUNNER_TEMP/{folder}"\n(.*\n)+?.*cp "\S+/{own.group(2)}-server\.js"', workflow)
            found = dict(re.findall(r"@x402/([a-z]+)@(\S+)", block.group(0) if block else ""))
            ok = own.group(2) == stack and set(found) == {stack, "core", "svm", "evm"} and set(found.values()) == {version}
        elif f"node ts/dist/example/{stack}-server.js" in start:
            ok = version == pinned
        else:
            ok = f"python examples/python/{stack}_server.py" in start and pip is not None and pip.group(1) == version
        if not ok:
            wrong.append(row)
    return rows, wrong


class RowVersions(unittest.TestCase):
    """XC-316: a row is named after the version it ran on, so in both workflows it starts on that version's packages."""

    def setUp(self) -> None:
        self.flows = {}
        for name in ("impl-matrix.yml", "compat-matrix.yml"):
            with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as f:
                self.flows[name] = f.read()
        with open(os.path.join(ROOT, "ts", "package.json"), encoding="utf-8") as f:
            self.pinned = json.load(f)["devDependencies"]["@x402/express"]

    def test_every_row_starts_on_the_version_in_its_name(self) -> None:
        for name, text in self.flows.items():
            with self.subTest(name):
                rows, wrong = _wrong_versions(text, self.pinned)
                self.assertEqual(wrong, [])
                self.assertIn(f"express-{self.pinned}", rows)
                self.assertEqual(sorted(rows), sorted(n for n in os.listdir(os.path.join(ROOT, "evidence", "impl-matrix"))
                                                      if re.match(r"(express|hono|fastapi|flask)-[\d.]+$", n)))
        listed = re.search(r"row: \[(.*)\]", self.flows["impl-matrix.yml"])
        assert listed
        self.assertEqual(sorted(listed.group(1).split(", ")), sorted(_wrong_versions(self.flows["impl-matrix.yml"], "")[0]))

    def test_the_weekly_job_leaves_a_listed_projects_row_alone(self) -> None:
        import yaml
        steps = yaml.safe_load(self.flows["compat-matrix.yml"])["jobs"]["regenerate"]["steps"]
        script = next(s["run"] for s in steps if s.get("name") == "Probe every row again")
        with tempfile.TemporaryDirectory() as tmp:
            for row, text in (("a-listed-one", "Listed with the project's consent: https://github.com/x/y/issues/1\n"),
                              ("ours-1.0.0", "a row of the implementation matrix\n")):
                os.makedirs(os.path.join(tmp, "evidence", "impl-matrix", row))
                with open(os.path.join(tmp, "evidence", "impl-matrix", row, "README.md"), "w", encoding="utf-8") as f:
                    f.write(text)
            p = subprocess.run(["bash", "-e", "-c", script], cwd=tmp, capture_output=True, text=True, timeout=60)
        self.assertIn("a-listed-one: listed, kept as it is", p.stdout)
        self.assertEqual(p.returncode, 1)   # a row of our own without a start command still stops the job
        self.assertIn("no start command for ours-1.0.0", p.stdout)

    def test_a_planted_row_on_other_packages_fails(self) -> None:
        for name, text in self.flows.items():
            for what, planted in (
                    ("starts on the pinned packages", re.sub(r'(express-2\.28\.0\) port=\d+; start=)"[^"]*"',
                     r'\1"PORT=$port node ts/dist/example/express-server.js"', text)),
                    ("one package of another version", text.replace("@x402/express@2.28.0 @x402/core@2.28.0",
                                                                    "@x402/express@2.28.0 @x402/core@2.34.0")),
                    ("another row's folder", text.replace("cd $RUNNER_TEMP/express-2.28.0 &&",
                                                          "cd $RUNNER_TEMP/express-2.27.0 &&"))):
                with self.subTest(f"{name}: {what}"):
                    self.assertNotEqual(planted, text)
                    self.assertEqual(_wrong_versions(planted, self.pinned)[1], ["express-2.28.0"])


if __name__ == "__main__":
    unittest.main()
