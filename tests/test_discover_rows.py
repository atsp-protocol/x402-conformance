"""XC-211: discovery search, newest completed run, eligible bot PRs, idempotence, slugs, K1 removal and caller workflow."""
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
import discover_rows as D  # noqa: E402

CALLER = ".github/workflows/x402-conformance.yml"


def run_json(slug: str, *, passing: bool = True, row: str | None = None) -> dict:
    res = {"P1": {"status": "pass"}} if passing else {"P1": {"status": "fail"}}
    return {"row": row if row is not None else slug, "consent": {"listing": True, "data_license": True,
                                                                 "testnet_only": True, "badge": True},
            "type": "server", "row_type": "merchant-paid-api", "networks": ["eip155:84532"],
            "results": res, "version": "1.2.3", "caller_workflow": CALLER}


def repo(full: str = "Example/Demo", **over: object) -> dict:
    d = {"full_name": full, "id": 101, "private": False, "fork": False, "archived": False,
         "html_url": f"https://github.com/{full}", "default_branch": "main", "language": "TypeScript",
         "topics": ["x402-conformance"]}
    d.update(over)
    return d


def run(rid: str = "9001", day: str = "2026-12-01", **over: object) -> dict:
    d = {"id": int(rid), "status": "completed", "conclusion": "success", "head_branch": "main",
         "path": CALLER, "updated_at": f"{day}T10:00:00Z"}
    d.update(over)
    return d


def art(rid: str = "9001", slug: str = "example--demo", **over: object) -> dict:
    d = {"name": "x402-conformance-run", "expired": False,
         "verified": {"ok": True, "signer": "suite-workflow", "run_json": run_json(slug)}}
    d.update(over)
    return d


def tree(rows: dict[str, dict] | None = None) -> str:
    root = tempfile.mkdtemp(prefix="xc211-")
    os.makedirs(os.path.join(root, "matrix", "rows"))
    os.makedirs(os.path.join(root, "matrix", "attestations"))
    for slug, row in (rows or {}).items():
        Path(root, "matrix", "rows", f"{slug}.json").write_text(json.dumps(row, indent=1))
    return root


def existing(slug: str = "example--demo", **over: object) -> dict:
    d = {"schema": "x402-conformance.matrix-row/1", "slug": slug, "project": "Demo", "type": "merchant-paid-api",
         "repo": "https://github.com/Example/Demo", "languages": ["TypeScript"], "chains": ["EVM"],
         "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.2.3", "contact": "@Example",
         "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
         "source_issue": "https://github.com/Example/Demo/issues/1", "evidence": None, "tier": "external-verified",
         "attestation": f"matrix/attestations/{slug}.json", "repo_id": 101, "caller_workflow": CALLER}
    d.update(over)
    return d


def main_with(root: str, facts: dict, today: str = "2026-12-20") -> tuple[int, str, dict]:
    d = tempfile.mkdtemp(prefix="xc211f-")
    fp, rec = os.path.join(d, "facts.json"), os.path.join(d, "rec.json")
    Path(fp).write_text(json.dumps(facts))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = D.main(["--root", root, "--facts", fp, "--today", today, "--dry-run", "--record", rec])
    return rc, out.getvalue(), json.loads(Path(rec).read_text())


class Search(unittest.TestCase):
    def test_skips_forks_archived_and_private_repositories(self):
        items = [repo("a/ok"), repo("b/fork", fork=True), repo("c/arch", archived=True), repo("d/priv", private=True)]
        got = D.search(lambda p: {"items": items})
        self.assertEqual([r["full_name"] for r in got], ["a/ok"])

    def test_stops_after_ten_pages(self):
        pages = []
        def client(p):
            pages.append(p)
            return {"items": [repo(f"o{r}/r", id=r) for r in range(100)]}
        got = D.search(client)
        self.assertEqual(pages, list(range(1, 11)))
        self.assertEqual(len(got), 1000)

    def test_stops_at_the_rate_limit_and_says_so_in_one_line(self):
        def client(p):
            if p == 2:
                raise D.RateLimited()
            return {"items": [repo(f"o{r}/r", id=r) for r in range(100)]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = D.search(client)
        self.assertEqual(len(got), 100)
        self.assertEqual(out.getvalue().strip(), "matrix-discover: rate limit reached; stopped searching")


class NewestCompleted(unittest.TestCase):
    def test_reads_newest_completed_default_branch_run_whatever_the_conclusion(self):
        runs = [run("1", "2026-12-01", conclusion="failure"), run("2", "2026-12-03", conclusion="success"),
                run("3", "2026-12-04", status="in_progress"), run("4", "2026-12-05", head_branch="other")]
        got = D.newest_completed(runs, "main")
        self.assertEqual(got["id"], 2)

    def test_filters_the_recorded_caller_workflow_path(self):
        runs = [run("1", "2026-12-01", path=CALLER), run("2", "2026-12-03", path=".github/workflows/other.yml")]
        self.assertEqual(D.newest_completed(runs, "main", CALLER)["id"], 1)

    def test_no_completed_run_is_none(self):
        self.assertIsNone(D.newest_completed([run("1", status="queued")], "main"))
        self.assertIsNone(D.newest_completed([], "main"))


class Eligible(unittest.TestCase):
    def test_eligible_run_opens_one_labelled_bot_pr_with_only_that_rows_files(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]}, "artifacts": {"9001": art()}}
        rc, out, rec = main_with(root, facts)
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "matrix-discover: checked 1 repositories")
        self.assertEqual(len(rec["prs"]), 1)
        pr = rec["prs"][0]
        self.assertEqual((pr["kind"], pr["labels"], pr["slug"]), ("row", ["matrix-row: auto"], "example--demo"))
        self.assertEqual(set(pr["files"]), {"matrix/rows/example--demo.json", "matrix/attestations/example--demo.json"})
        self.assertEqual(pr["delete"], [])

    def test_existing_row_is_updated_by_a_new_passing_run(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9002")]}, "artifacts": {"9002": art("9002")}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(len(rec["prs"]), 1)
        self.assertEqual(rec["prs"][0]["kind"], "update")


class Idempotent(unittest.TestCase):
    def test_an_unchanged_run_id_opens_or_updates_nothing(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        Path(root, old["attestation"]).write_text(json.dumps({"run": "https://github.com/Example/Demo/actions/runs/9001"}))
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001")]}, "artifacts": {"9001": art("9001")}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(out.strip(), "matrix-discover: checked 1 repositories")
        self.assertEqual(rec["prs"], [])

    def test_an_open_pr_recording_the_same_run_id_is_not_touched(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001")]}, "artifacts": {"9001": art("9001")},
                 "open_prs": [{"slug": "example--demo", "run_id": "9001"}]}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])


class NothingWritten(unittest.TestCase):
    def base(self) -> tuple[str, dict, str]:
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        good = {"repos": [repo()], "runs": {"Example/Demo": [run()]}, "artifacts": {"9001": art()}}
        _, out, _ = main_with(root, good)
        return root, good, out

    def test_a_non_passing_run_writes_nothing_and_stdout_is_identical(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                     "run_json": run_json("example--demo", passing=False)})}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])
        self.assertEqual(out, "matrix-discover: checked 1 repositories\n")

    def test_an_unverified_run_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "project-workflow",
                                                     "run_json": run_json("example--demo")})}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])

    def test_a_run_whose_row_differs_from_the_derived_slug_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                     "run_json": run_json("example--demo", row="other--slug")})}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])

    def test_a_repository_with_the_topic_but_no_run_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": []}, "artifacts": {}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])
        self.assertEqual(out, "matrix-discover: checked 1 repositories\n")

    def test_an_expired_artifact_writes_nothing(self):
        root = tree()
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run()]},
                 "artifacts": {"9001": art(expired=True)}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])
        self.assertEqual(out, "matrix-discover: checked 1 repositories\n")


class Slug(unittest.TestCase):
    def test_slug_is_owner_repo_lowercased(self):
        self.assertEqual(D.derive_slug("Example", "Demo"), "example--demo")

    def test_over_63_characters_is_refused(self):
        self.assertIsNone(D.derive_slug("a" * 40, "b" * 30))

    def test_a_name_holding_double_dash_is_refused(self):
        self.assertIsNone(D.derive_slug("ex--ample", "demo"))
        self.assertIsNone(D.derive_slug("example", "de--mo"))

    def test_a_changed_repository_id_is_never_updated(self):
        old = existing(repo_id=999)
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo(id=101)], "runs": {"Example/Demo": [run("9002")]}, "artifacts": {"9002": art("9002")}}
        _, _, rec = main_with(root, facts)
        self.assertEqual(rec["prs"], [])


class TopicRemoved(unittest.TestCase):
    def test_listed_row_whose_repository_lost_the_topic_gets_a_removal_pr(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [], "runs": {}, "artifacts": {}}
        _, out, rec = main_with(root, facts)
        self.assertEqual(out.strip(), "matrix-discover: checked 0 repositories")
        self.assertEqual(len(rec["prs"]), 1)
        pr = rec["prs"][0]
        self.assertEqual((pr["kind"], pr["body"], pr["labels"]), ("remove-topic", "removed at the project's request",
                                                                            ["matrix-row: auto"]))
        self.assertEqual(pr["delete"], ["matrix/rows/example--demo.json"])

    def test_the_removal_body_is_not_the_withdrawal_text(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        _, _, rec = main_with(root, {"repos": [], "runs": {}, "artifacts": {}})
        body = rec["prs"][0]["body"]
        self.assertNotIn("withdraw", body.lower())
        self.assertNotIn("failed", body.lower())


class FourteenDays(unittest.TestCase):
    def failing_facts(self, day: str = "2026-12-01") -> dict:
        return {"repos": [repo()], "runs": {"Example/Demo": [run("9001", day)]},
                "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                    "run_json": run_json("example--demo", passing=False)})}}

    def test_one_non_passing_run_changes_nothing(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        before = Path(root, "matrix/rows/example--demo.json").read_bytes()
        _, _, rec = main_with(root, self.failing_facts("2026-12-01"), today="2026-12-01")
        self.assertEqual(rec["prs"], [])
        self.assertEqual(Path(root, "matrix/rows/example--demo.json").read_bytes(), before)

    def test_fourteen_days_after_the_first_non_passing_run_opens_a_removal_pr(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        _, _, rec = main_with(root, self.failing_facts("2026-12-01"), today="2026-12-15")
        self.assertEqual(len(rec["prs"]), 1)
        pr = rec["prs"][0]
        self.assertEqual((pr["body"], pr["labels"]), ("removed: no passing run in 14 days", ["matrix-row: auto"]))
        self.assertEqual(pr["delete"], ["matrix/rows/example--demo.json"])

    def test_a_passing_run_inside_the_fourteen_days_stops_the_clock(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = self.failing_facts("2026-12-01")
        facts["runs"]["Example/Demo"].append(run("9002", "2026-12-05", conclusion="success"))
        facts["artifacts"]["9002"] = art("9002", verified={"ok": True, "signer": "suite-workflow",
                                                           "run_json": run_json("example--demo")})
        _, _, rec = main_with(root, facts, today="2026-12-20")
        # the newer passing run is an update PR, not a removal
        self.assertEqual([p["kind"] for p in rec["prs"]], ["update"])

    def test_a_repository_with_no_completed_run_keeps_its_row(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        before = Path(root, "matrix/rows/example--demo.json").read_bytes()
        facts = {"repos": [repo()], "runs": {"Example/Demo": []}, "artifacts": {}}
        _, _, rec = main_with(root, facts, today="2027-02-01")
        self.assertEqual(rec["prs"], [])
        self.assertEqual(Path(root, "matrix/rows/example--demo.json").read_bytes(), before)


class CallerWorkflow(unittest.TestCase):
    def test_a_verified_non_passing_check_counts_as_not_passing(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001", "2026-12-01")]},
                 "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                     "run_json": run_json("example--demo", passing=False)})}}
        _, _, rec = main_with(root, facts, today="2026-12-15")
        self.assertEqual([p["kind"] for p in rec["prs"]], ["remove-14"])

    def test_an_expired_artifact_is_skipped_and_another_workflow_is_ignored(self):
        old = existing()
        root = tree({old["slug"]: old})
        self.addCleanup(shutil.rmtree, root, True)
        facts = {"repos": [repo()], "runs": {"Example/Demo": [run("9001", "2026-12-01")]},
                 "artifacts": {"9001": art(expired=True)}}
        _, _, rec = main_with(root, facts, today="2026-12-20")
        self.assertEqual(rec["prs"], [])
        facts2 = {"repos": [repo()], "runs": {"Example/Demo": [run("9001", "2026-12-01",
                                                                     path=".github/workflows/other.yml")]},
                  "artifacts": {"9001": art(verified={"ok": True, "signer": "suite-workflow",
                                                      "run_json": run_json("example--demo", passing=False)})}}
        _, _, rec2 = main_with(root, facts2, today="2026-12-20")
        self.assertEqual(rec2["prs"], [])


if __name__ == "__main__":
    unittest.main()
