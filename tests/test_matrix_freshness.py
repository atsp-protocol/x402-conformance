"""XC-211: matrix_freshness refreshes rows listed through the reusable workflow from x402-conformance-run."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import matrix_freshness as F  # noqa: E402


def row_doc() -> dict:
    return {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay",
            "type": "merchant-paid-api", "repo": "https://github.com/example/example-pay", "languages": ["TypeScript"],
            "chains": ["EVM"], "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.0.0",
            "contact": "@example", "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
            "source_issue": "https://github.com/example/example-pay/issues/1", "evidence": None,
            "tier": "external-verified", "attestation": "matrix/attestations/example-pay.json"}


def run_json(passing: bool = True) -> dict:
    return {"row": "example-pay", "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
            "type": "server", "offer": {}, "version": "1.2.0",
            "results": {"P1": {"status": "pass" if passing else "fail"}}}


def tree() -> str:
    d = tempfile.mkdtemp(prefix="xc211f-")
    os.makedirs(os.path.join(d, "matrix", "rows"))
    os.makedirs(os.path.join(d, "matrix", "attestations"))
    Path(d, "matrix", "rows", "example-pay.json").write_text(json.dumps(row_doc(), indent=1) + "\n")
    return d


class ReusableWorkflow(unittest.TestCase):
    def test_newest_suite_run_is_the_newest_completed_default_branch_run_any_event(self):
        runs = [{"id": 1, "status": "completed", "head_branch": "main", "updated_at": "2026-12-01T00:00:00Z"},
                {"id": 2, "status": "completed", "head_branch": "main", "event": "push",
                 "updated_at": "2026-12-03T00:00:00Z"},
                {"id": 3, "status": "in_progress", "head_branch": "main", "updated_at": "2026-12-04T00:00:00Z"},
                {"id": 4, "status": "completed", "head_branch": "other", "updated_at": "2026-12-05T00:00:00Z"}]
        self.assertEqual(F.newest_suite_run(runs)["id"], 2)

    def test_a_passing_verified_suite_run_updates_the_row_and_attestation(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        row = row_doc()
        facts = {"suite_verified": {"signer": "suite-workflow", "run_json": run_json(True),
                                    "run": "https://github.com/example/example-pay/actions/runs/9001"}}
        note = F.ingest(row, facts, root, "2026-12-15")
        self.assertEqual(note, "attestation verified")
        self.assertEqual((row["version"], row["tier"]), ("1.2.0", "external-verified"))
        att = json.loads(Path(root, "matrix/attestations/example-pay.json").read_text())
        self.assertEqual((att["schema"], att["signer"]), ("x402-conformance.suite-run/1", "suite-workflow"))
        self.assertEqual(json.loads(att["run_json"])["row"], "example-pay")

    def test_a_non_passing_verified_suite_run_leaves_the_row_and_tree_byte_identical(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        row = row_doc()
        before = Path(root, "matrix/rows/example-pay.json").read_bytes()
        facts = {"suite_verified": {"signer": "suite-workflow", "run_json": run_json(False)}}
        note = F.ingest(row, facts, root, "2026-12-15")
        self.assertEqual(note, "")
        self.assertEqual(Path(root, "matrix/rows/example-pay.json").read_bytes(), before)
        self.assertEqual(os.listdir(os.path.join(root, "matrix", "attestations")), [])



# XC-331: the weekly freshness run writes public release facts into a row. An owner-added row's evidence is bound to
# the row by a hash, and that hash leaves the release block out, so a refresh cannot cost a project the tier its
# evidence supports. These tests use the committed owner-added row and its committed evidence, byte for byte.
OWNER_SLUG = "sitesy"
REPO_ROOT = Path(__file__).resolve().parents[1]


def owner_tree() -> str:
    """A tree with the committed rows, the owner-added evidence, the suite pin and the owner's public key."""
    d = tempfile.mkdtemp(prefix="xc331-")
    shutil.copytree(REPO_ROOT / "matrix", Path(d, "matrix"))
    shutil.copytree(REPO_ROOT / "evidence" / "owner-add", Path(d, "evidence", "owner-add"))
    if (REPO_ROOT / "evidence" / "impl-matrix").is_dir():
        shutil.copytree(REPO_ROOT / "evidence" / "impl-matrix", Path(d, "evidence", "impl-matrix"))
    os.makedirs(Path(d, "docs"), exist_ok=True)
    if (REPO_ROOT / "docs" / "compat-matrix.json").is_file():
        shutil.copy(REPO_ROOT / "docs" / "compat-matrix.json", Path(d, "docs", "compat-matrix.json"))
    os.makedirs(Path(d, "guard"), exist_ok=True)
    shutil.copy(REPO_ROOT / "guard" / "owner.pub", Path(d, "guard", "owner.pub"))
    return d


def rows_in(root: str) -> dict:
    out = {}
    for f in sorted(Path(root, "matrix", "rows").glob("*.json")):
        out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    return out


def refresh(root: str) -> None:
    """The weekly run's own write path (F.main) with given facts and no network; the page rebuild is left out."""
    from unittest import mock  # noqa: PLC0415

    facts = {slug: {"latest": "v99.0.0", "default_branch_commit": "a" * 40, "readme": "# a README with no badge\n"}
             for slug in rows_in(root)}
    fp = Path(root, "facts.json")
    fp.write_text(json.dumps(facts))
    done = mock.Mock(returncode=0)
    with mock.patch.object(F.subprocess, "run", return_value=done), contextlib.redirect_stdout(io.StringIO()):
        F.main(["--root", root, "--today", "2026-12-21", "--facts", str(fp)])


def shown(row: dict, root: str) -> tuple:
    """What the matrix shows for a row: its tier, its counts and the two halves of its badge."""
    import matrix_rows as M  # noqa: PLC0415

    tier, res = M.results_of(row, M.run_of(row, M.compat_rows(root)), root)
    if tier is None:
        return (None, None, None)
    c = res.get("counts") or {}
    badge = M.badge_text(str(tier), str(res.get("suite_tag")), c.get("passed"), c.get("applicable"),
                         res.get("last_run"), False, False)
    return (tier, json.dumps(c, sort_keys=True), badge)


class VerifiedTier(unittest.TestCase):
    def setUp(self):
        self.root = owner_tree()
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_a_release_refresh_keeps_an_owner_added_rows_tier_counts_and_badge(self):
        before_row = rows_in(self.root)[OWNER_SLUG]
        before = shown(before_row, self.root)
        self.assertEqual(before[0], "maintainer-live", "the committed owner-added row shows its evidence's tier")
        refresh(self.root)
        after_row = rows_in(self.root)[OWNER_SLUG]
        self.assertEqual(after_row["release"]["latest"], "v99.0.0", "the refresh wrote the release facts")
        self.assertEqual({k: v for k, v in after_row.items() if k != "release"}, before_row,
                         "the refresh changed nothing but the release block")
        self.assertEqual(shown(after_row, self.root), before, "tier, counts and badge are the same after the refresh")

    def test_every_row_with_a_verified_tier_keeps_it_after_a_refresh(self):
        before = {slug: shown(row, self.root) for slug, row in rows_in(self.root).items()}
        self.assertTrue(any(v[0] for v in before.values()), "no row on main shows a tier: the test proves nothing")
        refresh(self.root)
        after = {slug: shown(row, self.root) for slug, row in rows_in(self.root).items()}
        lost = sorted(slug for slug, v in before.items() if v[0] and after[slug] != v)
        self.assertEqual(lost, [], "a release refresh changed what these rows show")

    def test_any_other_change_to_the_row_still_unbinds_its_evidence(self):
        import subprocess  # noqa: PLC0415

        import matrix_rows as M  # noqa: PLC0415

        row = rows_in(self.root)[OWNER_SLUG]
        self.assertIsNotNone(M.owner_results(row, self.root))
        for name, changed in (("version", {**row, "version": "9.9.9"}),
                              ("networks", {**row, "networks": ["eip155:1"]}),
                              ("consent", {**row, "consent": {**row["consent"], "unpaid_live": False}}),
                              ("a new field", {**row, "note": "added later"}),
                              ("release beside another change", {**row, "release": {"latest": "v1"}, "project": "x"})):
            with self.subTest(change=name):
                self.assertIsNone(M.owner_results(changed, self.root), f"{name}: the evidence still binds")
        node = "tools/verify-owner-add.mjs"
        ok = subprocess.run(["node", str(REPO_ROOT / node), OWNER_SLUG], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        refresh(self.root)
        still = subprocess.run(["node", str(REPO_ROOT / node), OWNER_SLUG], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(still.returncode, 0, "the Node check refuses a row that only gained release facts: " + still.stdout)
        p = Path(self.root, "matrix", "rows", f"{OWNER_SLUG}.json")
        p.write_text(json.dumps({**json.loads(p.read_text()), "version": "9.9.9"}, indent=1) + "\n")
        bad = subprocess.run(["node", str(REPO_ROOT / node), OWNER_SLUG], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1, "the Node check accepts a row whose version changed: " + bad.stdout)
        self.assertIn("the row is not the one the evidence names", bad.stdout)

    def test_the_python_and_node_checks_compute_the_same_row_hash(self):
        import subprocess  # noqa: PLC0415

        import owner_add as O  # noqa: PLC0415

        ev = json.loads(Path(self.root, "evidence", "owner-add", OWNER_SLUG, "evidence.json").read_text())
        p = Path(self.root, "matrix", "rows", f"{OWNER_SLUG}.json")
        for when in ("as committed", "after a refresh"):
            if when == "after a refresh":
                refresh(self.root)
            with self.subTest(row=when):
                row = json.loads(p.read_text(encoding="utf-8"))
                node = subprocess.run(["node", str(REPO_ROOT / "tools/verify-owner-add.mjs"), "--row-hash", str(p)],
                                      capture_output=True, text=True)
                self.assertEqual(node.returncode, 0, node.stderr)
                self.assertEqual(node.stdout.strip(), O.row_sha256(row), "Python and Node disagree on the row hash")
                self.assertEqual(O.row_sha256(row), ev["row_sha256"], "the row hash is not the one the evidence holds")


class OwnerRowNotices(unittest.TestCase):
    """XC-336: five months after a row's start the weekly run may date a program notice in it."""
    LATER = "2027-05-20"

    def setUp(self):
        self.root = owner_tree()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.path = Path(self.root, "matrix", "rows", f"{OWNER_SLUG}.json")
        self.row = rows_in(self.root)[OWNER_SLUG]

    def node(self, *args):
        import subprocess  # noqa: PLC0415
        return subprocess.run(["node", str(REPO_ROOT / "tools/verify-owner-add.mjs"), *args], cwd=self.root,
                              capture_output=True, text=True)

    def test_a_program_notice_keeps_an_owner_added_rows_tier_counts_and_badge(self):
        before = shown(self.row, self.root)
        self.assertEqual(before[0], "maintainer-live")
        noticed = {**self.row, "program_notice": self.LATER}
        self.assertEqual(shown(noticed, self.root), before)
        self.path.write_text(json.dumps(noticed, indent=1) + "\n")
        self.assertEqual(self.node(OWNER_SLUG).returncode, 0, "the Node check refuses a row that only gained a notice")

    def test_a_run_with_notices_names_a_row_without_a_contact_and_goes_on(self):
        from unittest import mock  # noqa: PLC0415

        rows = rows_in(self.root)
        self.assertFalse(self.row.get("contact"))
        facts = {slug: {"latest": "v99.0.0", "default_branch_commit": "a" * 40, "readme": ""} for slug in rows}
        fp, notices = Path(self.root, "facts.json"), Path(self.root, "notices.jsonl")
        fp.write_text(json.dumps(facts))
        for _week in (1, 2):
            out = io.StringIO()
            with mock.patch.object(F.subprocess, "run", return_value=mock.Mock(returncode=0)), contextlib.redirect_stdout(out):
                self.assertEqual(F.main(["--root", self.root, "--today", self.LATER, "--facts", str(fp),
                                         "--notices", str(notices)]), 0)
            self.assertIn(f"{OWNER_SLUG}: a program notice is owed by hand", out.getvalue(), "named every week")
        after = rows_in(self.root)
        self.assertFalse(after[OWNER_SLUG].get("program_notice"), "nobody was told: no date")
        sent = [json.loads(line)["slug"] for line in notices.read_text().splitlines()]
        due = sorted(s for s, r in rows.items() if r.get("contact") and r.get("program_start") and not r.get("program_notice")
                     and F.add_months(str(r["program_start"]), 5) <= self.LATER)
        later = [s for s in rows if s > OWNER_SLUG]
        self.assertTrue(later)
        self.assertTrue(all(after[s]["release"]["latest"] == "v99.0.0" for s in later), "the run went on after it")
        self.assertEqual(sorted(sent), due, "each row with a contact gets one notice, once")
        self.assertEqual(shown(after[OWNER_SLUG], self.root), shown(self.row, self.root))

    def test_any_other_change_to_the_row_still_unbinds_its_evidence(self):
        import matrix_rows as M  # noqa: PLC0415

        for name, change in (("version", {"version": "9.9.9"}), ("program_end", {"program_end": "2030-01-01"}),
                             ("program_start", {"program_start": "2026-01-01"}), ("a new field", {"notice": self.LATER})):
            with self.subTest(change=name):
                changed = {**self.row, "program_notice": self.LATER, **change}
                self.assertIsNone(M.owner_results(changed, self.root))
                self.path.write_text(json.dumps(changed, indent=1) + "\n")
                self.assertEqual(self.node(OWNER_SLUG).returncode, 1, "the Node check accepts it")

    def test_the_python_and_node_checks_compute_the_same_row_hash(self):
        import owner_add as O  # noqa: PLC0415

        ev = json.loads(Path(self.root, "evidence", "owner-add", OWNER_SLUG, "evidence.json").read_text())
        noticed = {**self.row, "program_notice": self.LATER, "release": {"latest": "v9"}}
        self.path.write_text(json.dumps(noticed, indent=1) + "\n")
        self.assertEqual(self.node("--row-hash", str(self.path)).stdout.strip(), O.row_sha256(noticed))
        self.assertEqual(O.row_sha256(noticed), ev["row_sha256"])


if __name__ == "__main__":
    unittest.main()
