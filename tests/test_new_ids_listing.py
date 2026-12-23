"""XC-345: a new check id decides no listing by itself.

Every id added after 1.8.0 carries a mark in the catalogue (spec.CATALOG[id]["listing"] is False). One function reads it
(x402conf.tiers), and every path that makes, refreshes or judges a row goes through it. No new id exists when this
task merges, so each test plants one, ZZ9, and holds BOTH directions: marked, a result that fails or warns on it leaves
the row, its tier and its counts as they were; unmarked, the same result is refused as it is today."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import attestation as A  # noqa: E402
import auto_listing as AL  # noqa: E402
import discover_rows as D  # noqa: E402
import maintainer_run as MR  # noqa: E402
import matrix_freshness as MF  # noqa: E402
import matrix_rows as M  # noqa: E402
import row_from_evidence as E  # noqa: E402
import test_auto_listing as TA  # noqa: E402
import test_discover_rows as TD  # noqa: E402
import test_owner_add as TO  # noqa: E402

T = A.T          # x402conf.tiers, the module every tool reads the mark through
S = T.S          # x402conf.spec: the catalogue
NEW = "ZZ9"


def _planted(marked: bool, cid: str = NEW) -> Iterator[str]:
    """A check id the catalogue did not have, with or without the mark, for the length of the block."""
    S.CATALOG[cid] = {"profile": "resilience", "basis": "a planted check id", **({"listing": False} if marked else {})}
    try:
        yield cid
    finally:
        S.CATALOG.pop(cid, None)


planted = contextlib.contextmanager(_planted)


def registry() -> list[dict]:
    return json.loads((ROOT / "docs" / "check-ids.json").read_text(encoding="utf-8"))["ids"]


class Mark(unittest.TestCase):
    def test_every_id_added_after_1_8_0_carries_the_mark(self) -> None:
        reg = registry()
        self.assertEqual(T.unmarked_new_ids(S.CATALOG, reg), [])
        old = [e["id"] for e in reg if (k := T.release_key(e["first_release"])) is not None and k <= T.LAST_UNMARKED_RELEASE]
        self.assertEqual(len([i for i in old if i in S.CATALOG]), 99, "the checks of 1.8.0")
        self.assertEqual([i for i in old if not T.decides_listing(i)], [], "no check of 1.8.0 lost its say in a listing")
        self.assertTrue(T.decides_listing("an id nobody knows"), "an unknown id is never waved through as marked")

    def test_a_planted_new_id_without_the_mark_fails(self) -> None:
        entry = {"profile": "resilience", "basis": "a planted check id"}
        reg, bare = registry(), {**S.CATALOG, NEW: dict(entry)}

        def first(release: str) -> list[dict]:
            return [*reg, {"id": NEW, "first_release": release}]
        for release in ("v2.0.0", "v1.8.1", "unreleased"):
            with self.subTest(first_release=release):
                self.assertEqual(T.unmarked_new_ids(bare, first(release)), [NEW])
        self.assertEqual(T.unmarked_new_ids(bare, reg), [NEW], "an id the registry does not know is new")
        marked = {**S.CATALOG, NEW: {**entry, "listing": False}}
        self.assertEqual(T.unmarked_new_ids(marked, first("v2.0.0")), [])
        self.assertEqual(T.unmarked_new_ids(bare, first("v1.8.0")), [], "an id of 1.8.0 needs no mark")
        # the registry and the agent catalogue show the mark, for a marked id only
        import check_ids  # noqa: PLC0415
        self.assertEqual(check_ids.make_entry(NEW, marked[NEW], "v2.0.0", "active").get("listing"), False)
        self.assertNotIn("listing", check_ids.make_entry("P1", S.CATALOG["P1"], "v1.4.0", "active"))
        # and the versioned schema of the agent catalogue allows that key, false, and nothing else new
        from x402conf.discovery import Validator  # noqa: PLC0415
        one = json.loads((ROOT / "agent/schemas/catalog.schema.json").read_text())["properties"]["checks"]["items"]
        known = json.loads((ROOT / "agent/catalog.json").read_text())["checks"][0]
        for more, valid in (({}, True), ({"listing": False}, True), ({"listing": True}, False), ({"decides": False}, False)):
            with self.subTest(entry=more):
                self.assertEqual(Validator(one).validate({**known, **more}) == [], valid)


class EveryPath(unittest.TestCase):
    def directions(self) -> Iterator[bool]:
        for marked in (True, False):
            with planted(marked), self.subTest(marked=marked):
                yield marked

    def test_the_run_queue_and_a_row_from_evidence(self) -> None:
        doc = {"results": [{"check": "P1 an unpaid GET answers 402", "pass": True},
                           {"checks": [{"check": "R2 served once", "pass": True},
                                       {"check": f"{NEW} planted", "pass": False, "status": "fail", "severity": "warning"}]},
                           {"check": f"{NEW} planted", "pass": False}]}
        d = tempfile.mkdtemp(prefix="x402-new-")
        self.addCleanup(shutil.rmtree, d, True)
        run = os.path.join(d, "run.json")
        Path(run).write_text(json.dumps(doc), encoding="utf-8")
        for marked in self.directions():
            if marked:   # the withdrawal reads the same two functions (tools/matrix_withdraw.py)
                self.assertEqual((E.outcomes(doc), E.passing(run)), (["pass", "pass"], ""))
            else:
                self.assertEqual((E.outcomes(doc), E.passing(run)), (["pass", "pass", "other", "other"], E.NOT_LISTED))

    def test_the_owners_add(self) -> None:
        doc = {"results": [{"check": "P1 x", "pass": True},
                           {"checks": [{"check": "R2 z", "pass": True},
                                       {"check": f"{NEW} planted", "pass": False, "status": "fail", "severity": "warning"}]}]}
        for marked in self.directions():
            case = TO.Package("test_a_pass_runs_the_feeds_package_with_the_pinned_suite")
            case.setUp()
            self.addCleanup(shutil.rmtree, case.root, True)
            self.addCleanup(shutil.rmtree, case.priv, True)
            rc, out, _ = case.package(doc)
            if marked:
                self.assertEqual(rc, 0, out)
                ev = json.loads((case.root / "evidence/owner-add/demo/evidence.json").read_text())
                self.assertEqual([c["id"] for c in ev["checks"]], ["P1", "R2"])
                row = json.loads((case.root / "matrix/rows/demo.json").read_text())
                self.assertEqual((row["tier"], M.problems(row, str(case.root))), ("maintainer-package", []))
            else:
                self.assertEqual(rc, 1, out)
                self.assertEqual(TO.snapshot(case.root), case.before)

    def test_a_maintainer_run(self) -> None:
        doc = {"results": [{"check": "P1 x", "pass": True}, {"check": f"{NEW} planted", "pass": False, "status": "warn"}]}
        d = tempfile.mkdtemp(prefix="x402-new-")
        self.addCleanup(shutil.rmtree, d, True)
        for marked in self.directions():
            self.assertEqual(MR.all_passed(doc), marked)
            # the project still sees it: the job summary names a marked check that did not pass
            summary = os.path.join(d, f"summary-{marked}.md")
            MR.write_job_summary({"GITHUB_STEP_SUMMARY": summary}, {"P1": {"status": "pass"}, NEW: {"status": "warn"}})
            self.assertIn(NEW, Path(summary).read_text(encoding="utf-8"))

    def eligible(self, run: dict, row: dict, root: str, commit: str) -> list[str]:
        pin = json.loads(Path(root, AL.PIN).read_text())
        pin["checks"] = [*pin["checks"], NEW]
        return AL.eligibility(row, TA.verified(commit, run), pin, commit, root)

    def test_the_package_and_url_runs_of_the_reusable_workflow(self) -> None:
        root, commit = TA.make_root()
        self.addCleanup(shutil.rmtree, root, True)
        for marked in self.directions():
            for name, run_doc, row in (("package", TA.run_doc, TA.row_doc()), ("url", TA.url_run_doc, TA.url_row())):
                with self.subTest(run=name):
                    warned = self.eligible(run_doc(commit, results={NEW: {"status": "warn"}}), row, root, commit)
                    failed = self.eligible(run_doc(commit, results={NEW: {"status": "fail"}}), row, root, commit)
                    absent = self.eligible(run_doc(commit), row, root, commit)
                    if marked:
                        self.assertEqual((warned, failed, absent), ([], [], []))
                    else:
                        self.assertEqual((warned, failed), ([A.NOT_LISTED], [A.NOT_LISTED]))
                        self.assertEqual(absent, [f"1 applicable check(s) missing: {NEW}"])

    def test_the_discovery_and_the_merge_check(self) -> None:
        slug = "example--demo"
        rj = TD.run_json(slug)
        rj["results"] = {**rj["results"], NEW: {"status": "warn"}}
        facts = {"repos": [TD.repo()], "runs": {"Example/Demo": [TD.run()]},
                 "artifacts": {"9001": TD.art(verified={"ok": True, "signer": "suite-workflow", "run_json": rj})}}
        root, commit = TA.make_root()
        self.addCleanup(shutil.rmtree, root, True)
        for marked in self.directions():
            tree = TD.tree()
            self.addCleanup(shutil.rmtree, tree, True)
            self.assertEqual(D.passing(rj), marked)
            self.assertEqual([p["slug"] for p in D.discover(tree, facts, "2026-12-20")["prs"]], [slug] if marked else [])
            # the merge check computes the eligibility again from the files at the head
            again = self.eligible(TA.run_doc(commit, results={NEW: {"status": "warn"}}), TA.row_doc(), root, commit)
            self.assertEqual(again, [] if marked else [A.NOT_LISTED])

    def test_the_weekly_freshness_run(self) -> None:
        slug = "example--demo"
        facts = {"suite_verified": {"signer": "suite-workflow", "run": "https://github.com/Example/Demo/actions/runs/9001",
                                    "run_json": {"row": slug, "results": {"P1": {"status": "pass"}, NEW: {"status": "warn"}}}}}
        for marked in self.directions():
            root = tempfile.mkdtemp(prefix="x402-new-")
            self.addCleanup(shutil.rmtree, root, True)
            row = {"slug": slug, "tier": "external-verified", "attestation": f"matrix/attestations/{slug}.json"}
            note = MF.suite_ingest(row, facts, root, "2026-12-22")
            written = os.path.isfile(os.path.join(root, "matrix", "attestations", f"{slug}.json"))
            want = ("attestation verified", True) if marked else ("", False)
            self.assertEqual((note, written, row["tier"]), (*want, "external-verified"))

    def test_a_projects_own_attested_run(self) -> None:
        ids = list(T.pinned_checks())
        row = {"slug": "example", "repo": "https://github.com/example/example"}
        att = {"schema": T.ATTESTATION_FORMAT, "row": "example", "results": {i: {"status": "pass"} for i in ids},
               "vendor": {"repository": "example/example", "ref_type": "tag", "ref": "v1.0.0", "commit": "a" * 40,
                          "run_id": "1"}}
        for marked in self.directions():
            judged = {**att, "results": {**att["results"], NEW: {"status": "warn"}}}
            self.assertEqual(A.passing(judged), "" if marked else A.NOT_LISTED)
            # an attestation made before the id existed lacks it
            _, missing = A.structure(att, row, {"checks": [*ids, NEW]})
            self.assertEqual(missing, [] if marked else [NEW])

    def test_the_counts_the_page_shows(self) -> None:
        ids = list(T.pinned_checks())
        results = {i: {"status": "pass"} for i in ids[:12]}
        before = {t: T.denominator(results, t) for t in (T.TIER1, T.TIER2, T.TIER_MFACILITATOR)}
        for marked in self.directions():
            with mock.patch.object(T, "pinned_checks", lambda: [*ids, NEW]):
                after = {t: T.denominator({**results, NEW: {"status": "fail"}}, t) for t in before}
            if marked:
                self.assertEqual(after, before)
            else:
                self.assertEqual((after[T.TIER2]["failed"], after[T.TIER2]["catalogue"]),
                                 (before[T.TIER2]["failed"] + 1, before[T.TIER2]["catalogue"] + 1))


    def test_the_pages_example_row_counts_as_a_listed_row_with_its_results_would(self) -> None:
        """The matrix page shows one illustrative row. Its 'needs self-hosted' number is the number a listed row with
        the same results gets from the one place that counts (tiers.denominator), so a check that decides no listing is
        in neither. At the 2.0.0 pin the example counted every pinned check, the nine marked ones too: 97, where a listed
        row said 88."""
        ex = M.EXAMPLE
        na = set(ex["na_reasons"])
        results = {i: {"status": "not_applicable" if i in na else "pass"} for i in T.EXTERNAL}
        real = T.denominator(results, T.TIER1)
        self.assertEqual((real["passed"], real["not_applicable"]), (ex["checks_passed"], ex["not_applicable"]),
                         "the example's results are no longer the eleven external checks: mend this test's own row")
        self.assertEqual(ex["needs_self_hosted"], real["needs_self_hosted"])
        # and it is what the page and its data say
        with open(ROOT / "docs" / "site" / "matrix" / "rows.json", encoding="utf-8") as h:
            self.assertEqual(json.load(h)["example"]["needs_self_hosted"], real["needs_self_hosted"])
        with open(ROOT / "docs" / "MATRIX.md", encoding="utf-8") as h:
            self.assertIn(f"/ {real['needs_self_hosted']} needs self-hosted", h.read())


class ReleaseBefore(unittest.TestCase):
    def test_a_run_signed_at_the_release_before_is_held_to_that_releases_list(self) -> None:
        root, commit = TA.make_root()   # a copy of the tree without git history, as the merge check's own copy is
        self.addCleanup(shutil.rmtree, root, True)
        self.assertFalse(os.path.exists(os.path.join(root, ".git")))
        before = "b" * 40
        pin = json.loads(Path(root, AL.PIN).read_text())
        pin.update({"tag": "v2.0.0", "checks": [*pin["checks"], "ZZ1"], "accepted": [
            {"tag": "v2.0.0", "commit": commit, "tag_object": None, "v1_tag_object": None, "until": None},
            {"tag": "v1.8.0", "commit": before, "tag_object": None, "v1_tag_object": None, "until": "2099-01-01"}]})
        row = TA.row_doc()

        def why(signed_at: str, tag: str) -> list[str]:
            doc = TA.verified(signed_at, TA.run_doc(signed_at), accepted={"tag": tag, "commit": signed_at})
            return AL.eligibility(row, doc, pin, commit, root)
        # the pinned release added ZZ1; a run signed at 1.8.0, inside its 30 days, never had it
        self.assertEqual(why(before, "v1.8.0"), [])
        # a run signed at the pinned release itself is still held to the whole list
        self.assertEqual(why(commit, "v2.0.0"), ["1 applicable check(s) missing: ZZ1"])
        # without the registry nothing is known to belong to the earlier release: refused, never waved through
        os.remove(os.path.join(root, "docs", "check-ids.json"))
        self.assertNotEqual(why(before, "v1.8.0"), [])
        self.assertEqual(T.ids_of_release(["P1", "ZZ1"], "v1.8.0", registry()), ["P1"])
        self.assertEqual(T.ids_of_release(["P1", "ZZ1"], "not a release", registry()), ["P1", "ZZ1"])

    def test_the_rows_listed_today_stay_valid_under_a_longer_list(self) -> None:
        root = tempfile.mkdtemp(prefix="x402-new-")
        self.addCleanup(shutil.rmtree, root, True)
        for d in ("matrix", "docs", os.path.join("evidence", "impl-matrix"), os.path.join("evidence", "owner-add")):
            if (ROOT / d).is_dir():
                shutil.copytree(ROOT / d, os.path.join(root, d))
        for f in ("README.md", "pyproject.toml"):
            shutil.copy(ROOT / f, os.path.join(root, f))
        def shown() -> tuple:
            rows, bad = M.load_rows(root)
            self.assertGreater(len(rows), 0)
            # the list of checks under a row is left out here: it is derived from the catalogue, not read from the
            # row's results, and says "pass" for any id; XC-354 makes it say what the run recorded
            view = [{k: v for k, v in row.items() if k != "checks"} for row in M.view(rows, root)]
            return bad, M.consistency(rows, root), A.check(root), json.dumps(view, sort_keys=True)
        base = shown()
        self.assertEqual(base[:3], ([], [], []), "the copy is sound before the list grows")
        pin_file = os.path.join(root, AL.PIN)
        pin = json.loads(Path(pin_file).read_text())
        pin["checks"] = [*pin["checks"], NEW]
        Path(pin_file).write_text(json.dumps(pin), encoding="utf-8")
        ids = list(T.pinned_checks())
        with planted(True), mock.patch.object(T, "pinned_checks", lambda: [*ids, NEW]):
            longer = shown()
            badges = M.badges(M.load_rows(root)[0], root)
        # a facilitator's row names every check of a seller as not applicable, the new one too: that one sentence, on
        # those rows and no others, is all that may be added
        grown = json.loads(base[3])
        for row in grown:
            if row["type"].startswith("facilitator") and row["tier"] == "maintainer-facilitator":
                row["na_reasons"][NEW] = AL.R_FACILITATOR
        self.assertEqual(longer, (*base[:3], json.dumps(grown, sort_keys=True)),
                         "no row, tier or count moves when a marked id joins the pinned list")
        self.assertEqual(badges, M.badges(M.load_rows(root)[0], root), "and no badge")

    def test_a_client_rows_run_grades_what_it_graded_before(self) -> None:
        self.assertEqual(AL.CLIENT_GRADED, ("C1", "C2", "C3", "C5"))
        graded = {"C1": {"status": "pass"}, "C3": {"status": "pass"}, "C5": {"status": "pass"}}
        self.assertEqual(AL.client_listable(graded, returns_response=False, has_max=False), [])
        for other in ("C10", "C11"):   # a client row's run writes no result for a check it does not grade
            got = AL.client_listable({**graded, other: {"status": "pass"}}, returns_response=False, has_max=False)
            self.assertEqual(got, [f"result(s) for checks this client run does not grade: {other}"])


if __name__ == "__main__":
    unittest.main()
