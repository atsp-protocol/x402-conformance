"""tools/auto_listing.py and the self-run of tools/maintainer_run.py (XC-168): a row is listed automatically only when
the project's own CI ran the suite's reusable workflow at the pinned commit, every check that applies passed, and the
signed run.json carries the row and all four consents. A labelled pull request merges only after 24 hours at an
unchanged head, opened by the workflow from this repository, with no hold, and the eligibility recomputed at the head.
No token, OIDC request token or gh output is ever printed or written."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.ports import free_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import attestation as A  # noqa: E402
import auto_listing as AL  # noqa: E402
import maintainer_run as MR  # noqa: E402
from x402conf import spec  # noqa: E402

NUMBER, OWNER = 101, 202   # what GitHub writes into the certificate for the example's repository (XC-446)


def give_number(root: str, slug: str, repo: str) -> None:
    """The entry that binds a row to its repository's number, as a person adds it."""
    p = os.path.join(root, "matrix", "repository-numbers.json")
    with open(p, encoding="utf-8") as f:
        book = json.load(f)
    book[slug] = {"repository": repo, "repository_number": NUMBER, "owner_number": OWNER}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(book, f, indent=1)

TOOLS = os.path.join(ROOT, "tools")
SLUG = "example-pay"
REPO = "example/example-pay"
REPO_URL = "https://github.com/example/example-pay"
HOST = REPO_URL[: -len(REPO)]  # the GitHub origin, with its trailing slash
RUN_URI = REPO_URL + "/actions/runs/{}/attempts/{}"  # the run an attestation names (XC-230)
BOT = "github-actions[bot]"
CONSENT = {"listing": True, "data_license": True, "testnet_only": True, "badge": True}
IDS = list(spec.CATALOG)
MARK = "zq9MARKERvalue7"
FAIL_ID = "ZQX7FAILCHECK"  # a planted failing check id and reason: it must reach no output and no file (XC-165 AC03)


def row_doc() -> dict:
    return {"schema": "x402-conformance.matrix-row/1", "slug": SLUG, "project": "Example Pay", "type": "sdk",
            "repo": REPO_URL, "site": None, "languages": ["TypeScript"], "chains": ["EVM"],
            "networks": ["eip155:84532"], "environments": ["testnet"],
            "testnet_endpoint": "https://example.com/paid", "version": "1.4.0", "contact": "@example",
            "consent": {**CONSENT, "hook": True}, "source_issue": "https://github.com/example/example-pay/issues/7",
            "evidence": None, "tier": None, "attestation": None, "program_start": "2026-10-25",
            "program_end": "2027-04-25"}


def run_doc(commit: str, **over: object) -> dict:
    """A run.json the reusable workflow would write for a server that passes every check that applies to it."""
    na = AL.derived_na("server", {}, IDS)
    results = {cid: ({"status": "not_applicable", "reason": na[cid]} if cid in na else {"status": "pass"}
                     if cid in AL.GRADED["server"] else {"status": "not_run", "reason": AL.R_SELF_HOSTED})
               for cid in IDS}
    run = {"schema": MR.RUN_SCHEMA, "row": SLUG, "consent": dict(CONSENT), "type": "server", "offer": {},
           "results": results, "suite": {"repository": AL.REPOSITORY, "commit": commit, "version": "1.7.0"}}
    for k, v in over.items():
        if k == "results":
            run["results"] = {**results, **v}  # type: ignore[dict-item]
        else:
            run[k] = v
    return run


def verified(commit: str, run: dict, **over: object) -> dict:
    text = json.dumps(run, sort_keys=True)
    doc = {"schema": A.SUITE_RUN, "slug": SLUG, "verified_at": "2026-12-11", "signer": "suite-workflow",
           "signer_digest": commit, "runner": "github-hosted", "source_repository": REPO,
           "source_repository_number": str(NUMBER), "source_owner_number": str(OWNER),
           "run": REPO_URL + "/actions/runs/1", "suite_status": "current",
           "pinned": {"commit": commit, "version": "1.7.0", "expected": "1.7.0"},
           "run_sha256": hashlib.sha256(text.encode()).hexdigest(), "run_json": text}
    doc.update(over)
    return doc


def make_root(git: bool = False) -> tuple[str, str]:
    """A copy of the matrix, docs and evidence with the example row; with git=True a repository whose HEAD pins
    itself (the pin's commit is HEAD, so the suite version at that commit is readable)."""
    root = tempfile.mkdtemp(prefix="x402-al-")
    # evidence/owner-add holds the evidence of an owner-added row (XC-217); without it such a row has no counts.
    for d in ("matrix", "docs", os.path.join("evidence", "impl-matrix"), os.path.join("evidence", "owner-add")):
        if os.path.isdir(os.path.join(ROOT, d)):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d))
    for f in ("README.md", "pyproject.toml"):
        shutil.copy(os.path.join(ROOT, f), os.path.join(root, f))
    with open(os.path.join(root, AL.ROWS, f"{SLUG}.json"), "w") as f:
        json.dump(row_doc(), f)
    give_number(root, SLUG, REPO)
    commit = "a" * 40
    if git:
        g = ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "init", "-q", root], check=True)
        subprocess.run([*g, "add", "-A"], check=True)
        subprocess.run([*g, "commit", "-q", "-m", "base"], check=True)
        commit = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
    p = os.path.join(root, AL.PIN)
    pin = json.load(open(p))
    pin.update({"tag": "v1.7.0", "commit": commit, "version": "1.7.0", "checks": IDS})
    json.dump(pin, open(p, "w"))
    if git:
        subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                        "-q", "-am", "pin the base commit"], check=True)
    return root, commit


class Eligibility(unittest.TestCase):
    def setUp(self) -> None:
        self.root, self.commit = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.pin = json.load(open(os.path.join(self.root, AL.PIN)))

    def why(self, doc: object = None, row: object = None, run: object = None) -> list[str]:
        if doc is None:
            doc = verified(self.commit, run if run is not None else run_doc(self.commit))
        return AL.eligibility(row if row is not None else row_doc(), doc, self.pin, self.commit, self.root)

    def refused(self, needle: str, **kw: object) -> None:
        bad = self.why(**kw)  # type: ignore[arg-type]
        self.assertTrue(any(needle in b for b in bad), bad)

    def test_eligible_with_all_four_consents_and_the_row_in_the_signed_run(self) -> None:
        run = run_doc(self.commit)
        self.assertEqual(self.why(run=run), [])
        self.assertEqual(set(run["consent"]), set(AL.CONSENT_KEYS))
        self.assertEqual(run["row"], SLUG)

    def test_an_eligible_row_is_listed_at_tier_1_never_tier_2(self) -> None:
        from x402conf import tiers as T  # noqa: PLC0415
        run = run_doc(self.commit)
        self.assertEqual(self.why(run=run), [])
        self.assertEqual(A.apply_suite(verified(self.commit, run), self.root), 0)
        rp = os.path.join(self.root, AL.ROWS, f"{SLUG}.json")
        self.assertEqual(json.load(open(rp))["tier"], T.TIER1)
        shown = [r for r in json.load(open(os.path.join(self.root, "docs", "site", "matrix", "rows.json")))["rows"]
                 if r.get("slug") == SLUG]
        self.assertEqual([(r["tier"], r["tier_label"]) for r in shown], [(T.TIER1, T.TIER_LABEL[T.TIER1])])
        row = json.load(open(rp))
        row["tier"] = T.TIER2  # a suite-workflow run never makes a tier-2 row
        json.dump(row, open(rp, "w"), indent=1)
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "attestation.py"), "check", "--root", self.root],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_project_workflow_signer(self) -> None:
        self.refused("project's own workflow", doc=verified(self.commit, run_doc(self.commit), signer="project-workflow"))

    def test_signer_at_another_commit(self) -> None:
        self.refused("another commit", doc=verified(self.commit, run_doc(self.commit), signer_digest="b" * 40))

    def test_self_hosted_runner(self) -> None:
        self.refused("GitHub-hosted", doc=verified(self.commit, run_doc(self.commit), runner="self-hosted"))

    def test_attestation_from_another_repository(self) -> None:
        self.refused("another repository",
                     doc=verified(self.commit, run_doc(self.commit), source_repository="example/other"))

    def test_an_earlier_suite_release_is_not_listed_automatically(self) -> None:
        self.refused("earlier suite release",
                     doc=verified(self.commit, run_doc(self.commit), suite_status="earlier"))

    def test_one_failing_check(self) -> None:
        # Passing only (XC-165): a fail, a warning or any other status is the one neutral line, alone.
        for st in ("fail", "warn", "error", None):
            bad = self.why(run=run_doc(self.commit, results={"P1": {"status": st, "reason": FAIL_ID}}))
            self.assertEqual(bad, [A.NOT_LISTED], st)
        bad = self.why(run=run_doc(self.commit, results={FAIL_ID: {"status": "fail"}}), row={**row_doc(), "consent": {}})
        self.assertEqual(bad, [A.NOT_LISTED])

    def test_zero_checks_run(self) -> None:
        na = AL.derived_na("server", {}, IDS)
        self.refused("no check ran", run=run_doc(self.commit, results={
            cid: {"status": "not_run"} for cid in IDS if cid not in na}))

    def test_a_missing_applicable_check(self) -> None:
        self.refused("applicable check(s) missing: R1",
                     run=run_doc(self.commit, results={"R1": {"status": "not_run", "reason": "not graded"}}))

    def test_a_graded_check_the_run_did_not_reach(self) -> None:
        self.refused("applicable check(s) missing: P2", run=run_doc(self.commit, results={
            "P2": {"status": "not_run", "reason": "the package run did not reach this check"}}))

    def test_a_graded_check_marked_as_needing_the_self_hosted_run(self) -> None:
        self.refused("applicable check(s) missing: R24",
                     run=run_doc(self.commit, results={"R24": {"status": "not_run", "reason": AL.R_SELF_HOSTED}}))

    def test_ungraded_checks_need_the_self_hosted_run_and_the_reasons_agree(self) -> None:
        import matrix_rows as M
        self.assertEqual(M.SELF_HOSTED, AL.R_SELF_HOSTED)
        run = run_doc(self.commit)
        waiting = [c for c, e in run["results"].items() if e.get("reason") == AL.R_SELF_HOSTED]
        self.assertTrue(waiting and not set(waiting) & AL.GRADED["server"])
        self.assertEqual(self.why(run=run), [])

    def test_a_not_applicable_check_the_suite_did_not_derive(self) -> None:
        self.refused("not applicable without the reason",
                     run=run_doc(self.commit, results={"P1": {"status": "not_applicable", "reason": "no such route"}}))

    def test_a_missing_consent_in_the_row(self) -> None:
        row = row_doc()
        row["consent"]["badge"] = False
        self.refused("the row lacks consent: badge", row=row)

    def test_signed_run_with_no_consent_and_four_ticks_in_the_issue_only(self) -> None:
        self.refused("carries no consent", run=run_doc(self.commit, consent={}))

    def test_signed_consent_lacking_one_key(self) -> None:
        for key in AL.CONSENT_KEYS:
            with self.subTest(key=key):
                c = {k: True for k in AL.CONSENT_KEYS if k != key}
                self.refused(f"the attested consent lacks: {key}", run=run_doc(self.commit, consent=c))

    def test_signed_row_other_than_the_issues_row(self) -> None:
        self.refused("another row", run=run_doc(self.commit, row="example-other"))

    def test_no_pin_lists_nothing(self) -> None:
        bad = AL.eligibility(row_doc(), verified(self.commit, run_doc(self.commit)), self.pin, "", self.root)
        self.assertTrue(any("no suite release is pinned" in b for b in bad), bad)


MAINNET = "eip155:8453"   # Base mainnet
WK_URL = "https://example.com/.well-known/x402"
PAID_URL = "https://example.com/v1/paid"


def url_row(**consent: bool) -> dict:
    row = row_doc()
    row.update({"networks": [MAINNET], "environments": ["mainnet-only"], "testnet_endpoint": None})
    row["consent"] = {**row["consent"], "unpaid_live": True, **consent}
    return row


def url_run_doc(commit: str, consent: dict | None = None, post: bool = False, **over: object) -> dict:
    """A run.json url mode writes for a server whose unpaid checks all pass (XC-212)."""
    graded = AL.graded_url(consent or {})
    na = AL.derived_na("server", {}, IDS)
    results = {cid: ({"status": "not_applicable", "reason": na[cid]} if cid in na else {"status": "pass"}
                     if cid in graded else {"status": "not_run", "reason": AL.R_SELF_HOSTED}) for cid in IDS}
    requests = [{"at": "2026-12-15T12:00:00Z", "method": "GET", "url": WK_URL, "status": 200},
                {"at": "2026-12-15T12:00:05Z", "method": "GET", "url": PAID_URL, "status": 402}]
    if post:
        requests.append({"at": "2026-12-15T12:00:10Z", "method": "POST", "url": PAID_URL, "status": 402})
    fields: dict = {"mode": "url", "url": PAID_URL, "networks": [MAINNET], "requests": requests,
                    "consent": {**CONSENT, "unpaid_live": True, **(consent or {})}}
    fields.update({k: v for k, v in over.items() if k != "results"})
    return run_doc(commit, results={**results, **over.get("results", {})}, **fields)  # type: ignore[arg-type]


class UrlMode(unittest.TestCase):
    """XC-212-AC05: a url-mode run is graded against GRADED_URL, needs consent.unpaid_live, and is the only mode that
    accepts a mainnet id; container mode refuses one."""

    def setUp(self) -> None:
        self.root, self.commit = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.pin = json.load(open(os.path.join(self.root, AL.PIN)))

    def why(self, run: dict, row: dict | None = None) -> list[str]:
        return AL.eligibility(row if row is not None else url_row(), verified(self.commit, run), self.pin,
                              self.commit, self.root)

    def test_a_passing_url_run_on_mainnet_is_eligible(self) -> None:
        self.assertEqual(self.why(url_run_doc(self.commit)), [])

    def test_graded_url_is_the_unpaid_402_checks(self) -> None:
        self.assertEqual(AL.graded_url({}), frozenset({"P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P10"}))
        self.assertEqual(AL.graded_url({"unpaid_head": True}) - AL.graded_url({}), frozenset({"R16a"}))
        self.assertNotIn("R24", AL.graded_url({"unpaid_head": True, "unpaid_post": True}))

    def test_a_graded_check_left_not_run_is_missing(self) -> None:
        run = url_run_doc(self.commit, results={"P3": {"status": "not_run", "reason": AL.R_SELF_HOSTED}})
        self.assertTrue(any("P3" in b for b in self.why(run)), self.why(run))

    def test_r16a_is_graded_when_the_head_was_consented(self) -> None:
        run = url_run_doc(self.commit, {"unpaid_head": True},
                          results={"R16a": {"status": "not_run", "reason": AL.R_SELF_HOSTED}})
        self.assertTrue(any("R16a" in b for b in self.why(run, url_row(unpaid_head=True))))

    def test_r24_not_run_is_accepted_in_url_mode(self) -> None:
        run = url_run_doc(self.commit)
        self.assertEqual(run["results"]["R24"]["status"], "not_run")
        self.assertEqual(self.why(run), [])

    def test_needs_unpaid_live_in_the_run(self) -> None:
        run = url_run_doc(self.commit)
        run["consent"].pop("unpaid_live")
        self.assertTrue(any("unpaid_live" in b for b in self.why(run)), self.why(run))

    def test_needs_unpaid_live_in_the_row(self) -> None:
        row = url_row()
        row["consent"].pop("unpaid_live")
        self.assertTrue(any("unpaid_live" in b for b in self.why(url_run_doc(self.commit), row)))

    def test_container_mode_refuses_a_mainnet_id_in_the_row(self) -> None:
        row = row_doc()
        row["networks"] = ["eip155:84532", MAINNET]
        bad = AL.eligibility(row, verified(self.commit, run_doc(self.commit)), self.pin, self.commit, self.root)
        self.assertTrue(any("mainnet" in b and MAINNET in b for b in bad), bad)

    def test_container_mode_refuses_a_mainnet_id_in_the_run(self) -> None:
        run = run_doc(self.commit, networks=[MAINNET])
        bad = AL.eligibility(row_doc(), verified(self.commit, run), self.pin, self.commit, self.root)
        self.assertTrue(any("mainnet" in b for b in bad), bad)

    def test_container_mode_on_testnet_is_unchanged(self) -> None:
        self.assertEqual(AL.eligibility(row_doc(), verified(self.commit, run_doc(self.commit)), self.pin,
                                        self.commit, self.root), [])

    def test_an_unknown_mode_is_refused(self) -> None:
        self.assertTrue(any("mode" in b for b in self.why(url_run_doc(self.commit, mode="paid"))))


class UrlModeFormPath(unittest.TestCase):
    """XC-229-AC02 and AC03. The consent of a row made from the row form by tools/matrix_rows.py, with or without the
    url-mode ticks, against a passing url-mode run: the ticks and the signed run must both carry the consent."""

    LIVE = "- [X] unpaid_live: my CI may send unpaid GET requests to my own URL (needed for a url-mode row)"
    POST = "- [X] unpaid_post: my CI may send one unpaid POST, with the body my /.well-known/x402 declares, to my own URL"

    def setUp(self) -> None:
        self.root, self.commit = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        with open(os.path.join(self.root, AL.PIN), encoding="utf-8") as f:
            self.pin = json.load(f)

    def form_row(self, *boxes: str) -> dict:
        """A url-mode row whose consent is exactly what tools/matrix_rows.py reads from the form."""
        import matrix_rows as MRows
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_matrix_rows import body
        extra = {"url mode (a service that runs only in production)": "\n".join(boxes)} if boxes else {}
        row, _, bad = MRows.from_issue(body(**extra), "https://github.com/example/example-pay/issues/7")
        self.assertEqual(bad, [])
        out = url_row()
        out["consent"] = dict(row["consent"])  # type: ignore[arg-type]
        return out

    def why(self, run: dict, row: dict) -> list[str]:
        return AL.eligibility(row, verified(self.commit, run), self.pin, self.commit, self.root)

    def test_a_ticked_form_row_and_a_run_with_the_consent_are_eligible(self) -> None:
        self.assertEqual(self.why(url_run_doc(self.commit), self.form_row(self.LIVE)), [])
        both = self.form_row(self.LIVE, self.POST)
        self.assertEqual(self.why(url_run_doc(self.commit, {"unpaid_post": True}, post=True), both), [])

    def test_a_form_row_without_the_tick_is_not_eligible_and_the_reason_names_the_consent(self) -> None:
        bad = self.why(url_run_doc(self.commit), self.form_row())
        self.assertTrue(any("a url-mode row needs consent.unpaid_live" in b for b in bad), bad)
        bad = self.why(url_run_doc(self.commit, {"unpaid_post": True}, post=True), self.form_row(self.LIVE))
        self.assertTrue(any("unpaid_post" in b for b in bad), bad)

    def test_ticks_without_the_signed_consent_list_nothing(self) -> None:
        run = url_run_doc(self.commit)
        run["consent"].pop("unpaid_live")
        bad = self.why(run, self.form_row(self.LIVE, self.POST))
        self.assertTrue(any("the attested url-mode run carries no unpaid_live consent" in b for b in bad), bad)


class UrlModePost(unittest.TestCase):
    """XC-212-AC11: a url-mode run whose recorded requests include a POST is refused unless the attested consent and
    the row both include unpaid_post."""

    def setUp(self) -> None:
        self.root, self.commit = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.pin = json.load(open(os.path.join(self.root, AL.PIN)))

    def why(self, run: dict, row: dict) -> list[str]:
        return AL.eligibility(row, verified(self.commit, run), self.pin, self.commit, self.root)

    def test_post_with_both_consents_is_eligible(self) -> None:
        run = url_run_doc(self.commit, {"unpaid_post": True}, post=True)
        self.assertEqual(self.why(run, url_row(unpaid_post=True)), [])

    def test_post_without_the_attested_consent(self) -> None:
        run = url_run_doc(self.commit, post=True)
        self.assertTrue(any("unpaid_post" in b for b in self.why(run, url_row(unpaid_post=True))))

    def test_post_without_the_row_consent(self) -> None:
        run = url_run_doc(self.commit, {"unpaid_post": True}, post=True)
        self.assertTrue(any("unpaid_post" in b for b in self.why(run, url_row())))

    def test_no_post_needs_no_post_consent(self) -> None:
        self.assertEqual(self.why(url_run_doc(self.commit), url_row()), [])

    def test_a_post_hidden_in_lower_case_is_still_a_post(self) -> None:
        run = url_run_doc(self.commit, post=True)
        run["requests"][-1]["method"] = "post"
        self.assertTrue(any("unpaid_post" in b for b in self.why(run, url_row())))


class Merge(unittest.TestCase):
    NOW = "2026-12-12T12:00:00Z"

    @classmethod
    def setUpClass(cls) -> None:
        cls.root, cls.commit = make_root(git=True)
        # The row's files at the head: the verified attestation and what matrix_rows.py generates from it.
        work = tempfile.mkdtemp(prefix="x402-al-head-")
        shutil.rmtree(work)
        shutil.copytree(cls.root, work, ignore=shutil.ignore_patterns(".git"))
        cls.good = verified(cls.commit, run_doc(cls.commit))
        assert A.apply_suite(dict(cls.good), work) == 0
        cls.tree = {p: open(os.path.join(work, p), encoding="utf-8").read()
                    for p in AL.allowed_paths(SLUG) if os.path.isfile(os.path.join(work, p))}
        shutil.rmtree(work, ignore_errors=True)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.root, ignore_errors=True)

    def pr(self, **over: object) -> dict:
        p = {"number": 5, "author": BOT, "head_repository": "atsp-protocol/x402-conformance",
             "base_repository": "atsp-protocol/x402-conformance", "head_sha": "c" * 40, "files": sorted(self.tree),
             "labels": [AL.AUTO], "labelled_at": "2026-12-11T11:00:00Z", "labelled_by": BOT,
             "labelled_sha": "c" * 40, "tree": dict(self.tree)}
        p.update(over)
        return p

    def merge(self, *prs: dict, extra: tuple[str, ...] = ()) -> tuple[int, str, list]:
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        facts, rec = os.path.join(d, "facts.json"), os.path.join(d, "rec.json")
        json.dump({"pulls": list(prs)}, open(facts, "w"))
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "auto_listing.py"), "merge", "--facts", facts,
                            "--record", rec, "--now", self.NOW, "--root", self.root, *extra],
                           capture_output=True, text=True)
        actions = json.load(open(rec)) if os.path.isfile(rec) else []
        return p.returncode, p.stdout + p.stderr, actions

    def refused(self, needle: str, pr: dict) -> None:
        rc, out, actions = self.merge(pr)
        self.assertEqual(rc, 0, out)
        self.assertIn("not merged", out)
        self.assertIn(needle, out)
        self.assertEqual(actions, [], out)

    def test_eligible_merges_and_records_the_pages_dispatch(self) -> None:
        rc, out, actions = self.merge(self.pr())
        self.assertEqual(rc, 0, out)
        self.assertEqual(actions, [{"merge": 5, "head": "c" * 40, "slug": SLUG}, {"dispatch": "pages.yml"}], out)

    def test_the_row_pr_carries_the_regenerated_readme_block(self) -> None:
        # matrix_rows.py --write rewrites README's matrix block (XC-165), so README.md is one of the row's files.
        self.assertIn("README.md", self.tree)
        self.assertNotEqual(self.tree["README.md"], open(os.path.join(self.root, "README.md"), encoding="utf-8").read())
        self.assertIn(SLUG, self.tree["README.md"])

    def test_a_head_with_a_stale_readme(self) -> None:
        stale = {**self.tree, "README.md": open(os.path.join(self.root, "README.md"), encoding="utf-8").read()}
        self.refused("tools/matrix_rows.py --check fails at the head", self.pr(tree=stale))

    def test_a_readme_change_outside_the_matrix_block(self) -> None:
        # matrix_rows.py --check proves only the block; any other byte of README.md that differs from the base refuses.
        md = self.tree["README.md"]
        for head in (md.replace("<!-- matrix:start -->", "Added line.\n\n<!-- matrix:start -->"), md + "x",
                     md.rstrip("\n"), md.replace("<!-- matrix:end -->", "")):
            with self.subTest(head=head[-40:]):
                self.refused("README outside the matrix block", self.pr(tree={**self.tree, "README.md": head}))

    def test_a_matrix_md_change_outside_its_generated_block(self) -> None:
        md = self.tree.get("docs/MATRIX.md") or open(os.path.join(self.root, "docs/MATRIX.md"), encoding="utf-8").read()
        head = md.replace("<!-- matrix-rows:start -->", "Added line.\n\n<!-- matrix-rows:start -->")
        self.assertNotEqual(head, md)
        self.refused("docs/MATRIX.md outside the matrix block", self.pr(tree={**self.tree, "docs/MATRIX.md": head}))

    def test_an_extra_path(self) -> None:
        self.refused("outside the row's files", self.pr(files=[*self.tree, "tools/auto_listing.py"]))

    def test_a_head_from_a_fork(self) -> None:
        self.refused("not a branch of this repository", self.pr(head_repository="fork"))

    def test_another_opener(self) -> None:
        self.refused(f"not opened by {BOT}", self.pr(author="example-user"))

    def test_a_label_younger_than_24_hours(self) -> None:
        self.refused("younger than 24 hours", self.pr(labelled_at="2026-12-11T13:00:00Z"))

    def test_a_label_set_by_someone_else(self) -> None:
        self.refused(f"not set by {BOT}", self.pr(labelled_by="example-user"))

    def test_a_head_changed_after_labelling(self) -> None:
        self.refused("head changed", self.pr(head_sha="d" * 40))

    def test_the_hold_label(self) -> None:
        self.refused(AL.HOLD, self.pr(labels=[AL.AUTO, AL.HOLD]))

    def test_the_label_without_a_passing_recomputation(self) -> None:
        bad = verified(self.commit, run_doc(self.commit), signer="project-workflow")
        tree = {**self.tree, f"{AL.OUT}/{SLUG}.json": json.dumps(bad, indent=1, sort_keys=True) + "\n"}
        self.refused("eligibility recomputed at the head fails", self.pr(tree=tree))

    def test_a_head_with_a_failing_run_names_no_check(self) -> None:
        run = run_doc(self.commit, results={"P1": {"status": "fail", "reason": FAIL_ID}, FAIL_ID: {"status": "warn"}})
        tree = {**self.tree, f"{AL.OUT}/{SLUG}.json": json.dumps(verified(self.commit, run), indent=1, sort_keys=True)}
        rc, out, actions = self.merge(self.pr(tree=tree))
        self.assertIn(A.NOT_LISTED, out)
        self.assertNotIn(FAIL_ID, out)
        self.assertNotIn("P1", out)
        self.assertEqual(actions, [], out)

    def test_expect_commit_is_refused(self) -> None:
        rc, out, actions = self.merge(self.pr(), extra=("--expect-commit", self.commit))
        self.assertEqual(rc, 2, out)
        self.assertIn("never takes --expect-commit", out)
        self.assertEqual(actions, [])


STUB_GH = f"""#!/bin/sh
echo "gh stderr {MARK}" >&2
case "$1 $2" in
  "attestation verify")
    [ -f "$X402_STUB_FAIL" ] && {{ echo "verify failed {MARK}"; exit 1; }}
    exec python3 "$X402_STUB_DIR/verify.py" "$3" ;;
  "run download") [ -n "$X402_STUB_RUN" ] && cp "$X402_STUB_RUN" "$9/run.json"; echo "{MARK}" ;;
  "pr list") echo '[{{"number": 1, "labels": [], "comments": [{{"author": {{"login": "x"}}, "body": "{MARK}"}}]}}]' ;;
  *) echo "{MARK}" ;;
esac
"""

STUB_VERIFY = f"""import hashlib, json, os, sys
c = os.environ["X402_STUB_COMMIT"]; url = os.environ["X402_STUB_REPO_URL"]
d = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
# The issuer and the signer workflow are the tool's own constants (tools/attestation.py ISSUER, SIGNER_WORKFLOW).
cert = {{"issuer": os.environ["X402_STUB_ISSUER"], "buildSignerURI": os.environ["X402_STUB_SIGNER"] + "@" + c,
        "buildSignerDigest": c, "runnerEnvironment": "github-hosted", "sourceRepositoryURI": url,
        "sourceRepositoryIdentifier": "101", "sourceRepositoryOwnerIdentifier": "202",
        "runInvocationURI": url + "/actions/runs/1/{MARK}"}}
print(json.dumps([{{"verificationResult": {{"signature": {{"certificate": cert}}, "statement": {{
    "subject": [{{"name": "run.json", "digest": {{"sha256": d}}}}]}}}}, "note": "{MARK}"}}]))
"""


class CountFiles(Merge):
    """XC-381: no count is committed, so a listing carries none and a count file is a path outside the row's files."""

    def test_a_listing_pull_request_that_carries_a_count_file_is_not_merged(self) -> None:
        import matrix_rows as M  # noqa: PLC0415
        for path in (M.COUNT_MATRIX, M.COUNT_ADOPTION):
            self.assertNotIn(path, self.tree)
            self.assertNotIn(path, AL.allowed_paths(SLUG))
            tree = {**self.tree, path: M.count_badge(M.COUNT_LABELS[path], 1)}
            self.refused("it changes 1 path(s) outside the row's files", self.pr(files=sorted(tree), tree=tree))


class NoLeak(unittest.TestCase):
    """A marker in GH_TOKEN, ACTIONS_ID_TOKEN_REQUEST_TOKEN and a stub gh's output (stdout and stderr) appears in
    no output, written file or exception text, on a passing and a failing path."""

    def setUp(self) -> None:
        self.root, self.commit = make_root(git=True)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.bin = tempfile.mkdtemp(prefix="x402-stub-")
        self.addCleanup(shutil.rmtree, self.bin, True)
        Path(self.bin, "gh").write_text(STUB_GH)
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        Path(self.bin, "verify.py").write_text(STUB_VERIFY)
        self.out = tempfile.mkdtemp(prefix="x402-out-")
        self.addCleanup(shutil.rmtree, self.out, True)
        self.env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"], "GH_TOKEN": MARK,
                    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": MARK, "X402_STUB_DIR": self.bin,
                    "X402_STUB_COMMIT": self.commit, "X402_STUB_REPO_URL": REPO_URL,
                    "X402_STUB_ISSUER": A.ISSUER, "X402_STUB_SIGNER": HOST + A.SIGNER_WORKFLOW,
                    "X402_STUB_FAIL": os.path.join(self.bin, "fail"), "BRANCH": "matrix-row/example-pay",
                    "ISSUE_BODY": MARK, "ISSUE_URL": "https://github.com/example/example-pay/issues/7"}
        self.rowf = os.path.join(self.out, "row.json")
        json.dump(row_doc(), open(self.rowf, "w"))

    def tool(self, name: str, *args: str) -> tuple[int, str]:
        p = subprocess.run([sys.executable, os.path.join(TOOLS, name), *args], capture_output=True, text=True,
                           env=self.env, cwd=self.out)
        return p.returncode, p.stdout + p.stderr

    def clean(self, *outputs: str) -> None:
        for o in outputs:
            self.assertNotIn(MARK, o)
        for dirpath in (self.out, self.root):
            for base, _dirs, files in os.walk(dirpath):
                if ".git" in base.split(os.sep):
                    continue
                for f in files:
                    self.assertNotIn(MARK.encode(), open(os.path.join(base, f), "rb").read(), os.path.join(base, f))

    def test_attestation_verify_suite(self) -> None:
        run = os.path.join(self.out, "run.json")
        Path(run).write_text(json.dumps(run_doc(self.commit)))
        args = ("verify", "--suite", "--file", run, "--row-file", self.rowf, "--expect-commit", self.commit,
                "--root", self.root)
        rc1, o1 = self.tool("attestation.py", *args, "--out", os.path.join(self.out, "ok.json"))
        self.assertEqual(rc1, 0, o1)
        self.assertIn("suite-workflow", o1)
        self.assertRegex(str(json.load(open(os.path.join(self.out, "ok.json")))["verified_at"]), r"^\d{4}-\d{2}-\d{2}$")
        Path(self.bin, "fail").write_text("")
        rc2, o2 = self.tool("attestation.py", *args, "--out", os.path.join(self.out, "bad.json"))
        self.assertIn("project-workflow", o2)
        rc3, o3 = self.tool("attestation.py", "verify", "--suite", "--file", os.path.join(self.out, "none.json"),
                            "--row-file", self.rowf, "--expect-commit", self.commit, "--root", self.root)
        self.assertNotEqual(rc3, 0, o3)
        self.clean(o1, o2, o3)

    def test_auto_listing_check_label_and_merge(self) -> None:
        doc = os.path.join(self.out, "doc.json")
        json.dump(verified(self.commit, run_doc(self.commit)), open(doc, "w"))
        rc1, o1 = self.tool("auto_listing.py", "check", "--row-file", self.rowf, "--doc", doc, "--expect-commit",
                            self.commit, "--dry-run", "--root", self.root)
        self.assertEqual(rc1, 0, o1)
        json.dump(verified(self.commit, run_doc(self.commit), runner="self-hosted"), open(doc, "w"))
        rc2, o2 = self.tool("auto_listing.py", "check", "--row-file", self.rowf, "--doc", doc, "--expect-commit",
                            self.commit, "--dry-run", "--root", self.root)
        self.assertEqual(rc2, 1, o2)
        rc3, o3 = self.tool("auto_listing.py", "label", "--slug", SLUG, "--root", self.root)
        self.assertIn("not eligible", o3)
        facts = os.path.join(self.out, "facts.json")
        json.dump({"pulls": [{"number": 1, "author": MARK, "files": [], "labels": []}]}, open(facts, "w"))
        rc4, o4 = self.tool("auto_listing.py", "merge", "--facts", facts, "--now", "2026-12-12T00:00:00Z",
                            "--record", os.path.join(self.out, "rec.json"), "--root", self.root)
        self.assertEqual(rc4, 0, o4)
        os.remove(facts)
        self.clean(o1, o2, o3, o4)

    def tree_digest(self) -> dict[str, str]:
        out = {}
        for base, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if d != ".git"]
            for f in files:
                fp = os.path.join(base, f)
                out[os.path.relpath(fp, self.root)] = hashlib.sha256(open(fp, "rb").read()).hexdigest()
        return out

    def test_a_failing_suite_run_is_refused_first_and_writes_nothing(self) -> None:
        # XC-165 AC01/AC03 on the suite path: one neutral line, exit 3, no file written, no check id printed.
        before = self.tree_digest()
        outs = []
        for st in ("fail", "warn", "error"):
            run = os.path.join(self.out, f"run-{st}.json")
            Path(run).write_text(json.dumps(run_doc(self.commit, results={
                "P1": {"status": "pass"}, "P2": {"status": st, "reason": FAIL_ID}, FAIL_ID: {"status": st}})))
            rc1, o1 = self.tool("attestation.py", "verify", "--suite", "--file", run, "--slug", SLUG, "--root",
                                self.root, "--apply")
            rc2, o2 = self.tool("attestation.py", "verify", "--suite", "--file", run, "--row-file", self.rowf,
                                "--expect-commit", self.commit, "--root", self.root,
                                "--out", os.path.join(self.out, "v.json"))
            for rc, o in ((rc1, o1), (rc2, o2)):
                self.assertEqual(rc, A.REFUSED_NOT_PASSING, o)
                self.assertEqual(o.strip(), f"attestation: {A.NOT_LISTED}", o)
            self.assertFalse(os.path.exists(os.path.join(self.out, "v.json")))
            doc, why = A.verify_suite(run, SLUG, self.root, self.commit, row_doc())
            self.assertEqual((doc, why), (None, [A.NOT_LISTED]))
            doc_f = os.path.join(self.out, "doc.json")
            json.dump(verified(self.commit, json.loads(Path(run).read_text())), open(doc_f, "w"))
            rc3, o3 = self.tool("auto_listing.py", "check", "--row-file", self.rowf, "--doc", doc_f,
                                "--expect-commit", self.commit, "--dry-run", "--root", self.root)
            self.assertEqual(rc3, 1, o3)
            self.assertIn(A.NOT_LISTED, o3)
            self.assertNotIn("P2", o3)
            outs += [o1, o2, o3]
        self.assertEqual(self.tree_digest(), before)
        for o in outs:
            self.assertNotIn(FAIL_ID, o)

    def test_label_refuses_a_failing_linked_run_with_one_neutral_line(self) -> None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the verifier runs with PYTHONPATH=src only
        from test_matrix_rows import body  # noqa: PLC0415
        run = os.path.join(self.out, "linked.json")
        json.dump(run_doc(self.commit, results={"P2": {"status": "warn", "reason": FAIL_ID}, FAIL_ID: {"status": "fail"}}),
                  open(run, "w"))
        self.env.update(X402_STUB_RUN=run, ISSUE_BODY=body(**{
            "Full-suite run with an attestation (optional)": REPO_URL + "/actions/runs/5"}))
        before = self.tree_digest()
        rc, o = self.tool("auto_listing.py", "label", "--slug", SLUG, "--root", self.root)
        self.assertEqual(rc, 0, o)
        self.assertIn("not eligible", o)
        self.assertIn(f"auto_listing: - {A.NOT_LISTED}", o)
        listed = [ln for ln in o.splitlines() if ln.startswith("auto_listing: - ")]
        self.assertEqual(listed, [f"auto_listing: - {A.NOT_LISTED}"])
        self.assertNotIn(FAIL_ID, o)
        self.assertNotIn("P2", o)
        self.assertEqual(self.tree_digest(), before)
        os.remove(run)
        self.clean(o)

    def test_apply_and_check_refuse_a_failing_suite_run(self) -> None:
        before = self.tree_digest()
        self.assertEqual(A.apply_suite(verified(self.commit, run_doc(self.commit)), self.root), 0)
        good = self.tree_digest()
        p = os.path.join(self.root, AL.OUT, f"{SLUG}.json")
        # A fail, a warning alone, and a failing check outside the catalogue (which the counts do not see).
        for res in ({"P2": {"status": "fail", "reason": FAIL_ID}, FAIL_ID: {"status": "fail"}},
                    {"P2": {"status": "warn", "reason": FAIL_ID}}, {FAIL_ID: {"status": "fail"}}):
            with self.subTest(res=sorted(res)):
                run = run_doc(self.commit, results=res)
                self.assertEqual(A.apply_suite(verified(self.commit, run), self.root), A.REFUSED_NOT_PASSING)
                self.assertEqual(self.tree_digest(), good)
                # A committed suite run edited to hold it: the checks ask for withdrawal, naming no check.
                json.dump(verified(self.commit, run), open(p, "w"), indent=1, sort_keys=True)
                rc1, o1 = self.tool("attestation.py", "check", "--root", self.root)
                rc2, o2 = self.tool("matrix_rows.py", "--check", "--root", self.root)
                self.assertEqual((rc1, rc2), (1, 1), o1 + o2)
                self.assertIn("withdraw the row (tools/matrix_withdraw.py)", o1)
                self.assertIn("withdraw the row (tools/matrix_withdraw.py)", o2)
                for o in (o1, o2):
                    self.assertNotIn(FAIL_ID, o)
                    self.assertNotIn("P2", o)
                self.assertEqual(A.apply_suite(verified(self.commit, run_doc(self.commit)), self.root), 0)
        self.assertNotEqual(before, good)

    def test_pin_suite_check(self) -> None:
        rc1, o1 = self.tool("pin_suite.py", "--check", "--root", ROOT)
        self.assertEqual(rc1, 0, o1)
        # A null pin (the state before a release is pinned) fails --require-pinned, whatever the repository pins.
        nul = tempfile.mkdtemp(prefix="x402-nul-")
        self.addCleanup(shutil.rmtree, nul, True)
        os.makedirs(os.path.join(nul, "matrix", "queue"))
        with open(os.path.join(nul, AL.PIN), "w") as f:
            json.dump({"tag": None, "commit": None, "version": None}, f)
        rc2, o2 = self.tool("pin_suite.py", "--check", "--require-pinned", "--root", nul)
        self.assertNotEqual(rc2, 0, o2)
        self.assertIn("not pinned", o2)
        rc3, o3 = self.tool("pin_suite.py", "--tag", "v0.0.0-none", "--root", self.root)
        self.assertNotEqual(rc3, 0, o3)
        self.clean(o1, o2, o3)


def fake_grade(plan: dict, private: Path) -> tuple[dict, dict]:
    del plan, private
    return {}, {}


class Package(unittest.TestCase):
    """maintainer_run package --row writes the consent it was given and nothing else, and the row as given."""

    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="x402-pkg-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "project", "demo"))
        # A row file that says otherwise: it must never be read.
        os.makedirs(os.path.join(self.root, "matrix", "rows"))
        json.dump({**row_doc(), "slug": "example-row", "consent": {k: False for k in CONSENT}},
                  open(os.path.join(self.root, "matrix", "rows", "example-row.json"), "w"))
        self.n = 0

    def run_json(self, consent: str | None, row: str = "example-row") -> dict:
        self.n += 1
        out = f"x402run{self.n}"
        env = {"RUNNER_TEMP": self.root}
        if consent is not None:
            env["X402_CONSENT"] = consent
        rc = MR.self_run(["package", "--row", row, "--base", "project", "--path", "demo", "--type", "server",
                          "--runtime", "python", "--start", "python3 server.py", "--port", "4020", "--out", out,
                          "--root", self.root], env, grade=fake_grade)
        self.assertEqual(rc, 0)
        return json.load(open(os.path.join(self.root, out, "run.json")))

    def test_unset_or_empty_consent_holds_no_key(self) -> None:
        self.assertEqual(self.run_json(None)["consent"], {})
        self.assertEqual(self.run_json("")["consent"], {})

    def test_all_four(self) -> None:
        self.assertEqual(self.run_json("listing,data_license,testnet_only,badge")["consent"], CONSENT)

    def test_one_left_out_holds_the_other_three(self) -> None:
        for key in CONSENT:
            with self.subTest(key=key):
                given = ",".join(k for k in CONSENT if k != key)
                self.assertEqual(self.run_json(given)["consent"], {k: True for k in CONSENT if k != key})

    def test_an_unknown_token_adds_no_key(self) -> None:
        got = self.run_json("listing,hook,maintainer_run,LISTING, badge")["consent"]
        self.assertEqual(got, {"listing": True, "badge": True})

    def test_the_row_is_written_verbatim_and_no_row_file_is_read(self) -> None:
        got = self.run_json("listing", row="example-other-row")
        self.assertEqual(got["row"], "example-other-row")
        self.assertEqual(self.run_json("listing")["consent"], {"listing": True})

    def test_a_refused_call_writes_nothing(self) -> None:
        rc = MR.self_run(["package", "--row", "Bad Row", "--base", "project", "--path", "demo", "--type", "server",
                          "--runtime", "python", "--start", "python3 server.py", "--port", "4020", "--out", "x",
                          "--root", self.root], {"X402_CONSENT": "listing"}, grade=fake_grade)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.root, "x")))


def no_container(plan: dict, private: Path) -> tuple[dict, dict]:
    raise AssertionError("url mode built or started a container")


class UrlRun(unittest.TestCase):
    """XC-212: the reusable workflow's step in url mode hands over to tools/url_run.py: no container, no project code;
    run.json carries mode url, the URL, the networks, every request and the results the listing grades."""

    def setUp(self) -> None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the verifier runs with PYTHONPATH=src only
        import test_url_run as U  # noqa: PLC0415
        self.U = U
        self.root = tempfile.mkdtemp(prefix="x402-url-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "project"))
        self.n = 0

    def runner(self, consent: str = ""):
        U = self.U

        def go(url: str, *, consent: set, repository: str) -> dict:
            c = U.Clock()
            return U.url_run.run(url, consent=consent, repository=repository, opener=self.site,
                                 resolve=lambda h: U.PUBLIC,
                                 pacer=U.Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0))
        return go

    def self_run(self, consent: str, mode: str = "url", url: str | None = None, env: dict | None = None,
                 site: object = None) -> tuple[int, str]:
        self.site = site or self.U.paywall()
        self.n += 1
        out = f"x402run{self.n}"
        e = {"RUNNER_TEMP": self.root, "X402_CONSENT": consent, "GITHUB_REPOSITORY": self.U.REPO,
             "X402_URL": url if url is not None else self.U.URL, **(env or {})}
        rc = MR.self_run(["package", "--row", SLUG, "--base", "project", "--path", ".", "--type", "server",
                          "--runtime", "python", "--start", "", "--port", "4020", "--route", "/paid",
                          "--mode", mode, "--url", url if url is not None else self.U.URL, "--out", out,
                          "--root", self.root], e, grade=no_container, url_runner=self.runner())
        return rc, out

    def test_url_mode_writes_the_run_the_listing_grades(self) -> None:
        # as the reusable workflow runs it: GitHub names the run and the attempt (XC-230)
        rc, out = self.self_run("listing,data_license,testnet_only,badge,unpaid_live",
                                env={"GITHUB_RUN_ID": "17389205461", "GITHUB_RUN_ATTEMPT": "1"})
        self.assertEqual(rc, 0)
        run = json.load(open(os.path.join(self.root, out, "run.json")))
        self.assertEqual((run["run"]["id"], run["run"]["attempt"]), ("17389205461", "1"))
        self.assertEqual((run["mode"], run["url"], run["networks"]), ("url", self.U.URL, ["eip155:8453"]))
        self.assertEqual([q["method"] for q in run["requests"]], ["GET", "GET"])
        self.assertEqual(run["consent"], {**CONSENT, "unpaid_live": True})
        self.assertEqual(run["results"]["P1"]["status"], "pass")
        self.assertEqual(run["results"]["R24"], {"status": "not_run", "reason": AL.R_SELF_HOSTED})
        self.assertEqual(run["results"]["R16a"], {"status": "not_run", "reason": AL.R_SELF_HOSTED})
        root, commit = make_root()
        self.addCleanup(shutil.rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        run["suite"]["commit"] = commit
        doc = {**verified(commit, run), "run": RUN_URI.format("17389205461", "1")}
        self.assertEqual(AL.eligibility(url_row(), doc, pin, commit, root), [])

    def test_url_mode_with_head_consent_grades_r16a(self) -> None:
        rc, out = self.self_run("listing,data_license,testnet_only,badge,unpaid_live,unpaid_head")
        self.assertEqual(rc, 0)
        run = json.load(open(os.path.join(self.root, out, "run.json")))
        self.assertEqual(run["results"]["R16a"]["status"], "pass")
        self.assertEqual(run["consent"]["unpaid_head"], True)

    def test_ownership_not_proven_writes_nothing(self) -> None:
        rc, out = self.self_run("listing,data_license,testnet_only,badge,unpaid_live",
                                site=self.U.paywall(wk=self.U.manifest("github.com/acme/other")))
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(os.path.join(self.root, out)))

    def test_container_mode_refuses_a_url(self) -> None:
        rc, out = self.self_run("listing", mode="container")
        self.assertEqual(rc, 2)

    def test_an_unknown_mode_is_refused(self) -> None:
        self.assertEqual(self.self_run("listing", mode="paid")[0], 2)

    def test_url_mode_needs_a_url(self) -> None:
        self.assertEqual(self.self_run("listing", url="")[0], 2)

    def test_unpaid_words_are_dropped_in_container_mode(self) -> None:
        self.assertEqual(MR.consent_from("listing,unpaid_live,unpaid_post"), {"listing": True})
        self.assertEqual(MR.consent_from("listing,unpaid_live,unpaid_post", url_mode=True),
                         {"listing": True, "unpaid_live": True, "unpaid_post": True})


FIXTURES = os.path.join(ROOT, "tests", "fixtures")
REPOSITORY_URL = HOST + AL.REPOSITORY


def have_docker() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class Demos(unittest.TestCase):
    """The two demo projects through maintainer_run's container (the same self-run the reusable workflow does): each
    passes every check that applies with none missing; a copy with one planted fault fails that check and is not
    eligible; the dry-run check opens, labels and merges nothing. Docker is required: without it this fails."""

    DEMOS = {"demo-project": ("server", "server.py"), "demo-facilitator": ("facilitator", "facilitator.py")}
    # One fault per demo, and the check it must fail.
    FAULTS = {"demo-project": ("        self.answer(b\"\")\n",
                               "        self.send_response(200)\n        self.send_header(\"content-length\", \"0\")\n"
                               "        self.end_headers()\n", "R16a"),
              "demo-facilitator": ("\"network\": \"eip155:84532\"", "\"network\": \"base-sepolia\"", "S2")}
    runs: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = tempfile.mkdtemp(prefix="x402-demo-")
        if not have_docker():
            return
        for slug, (kind, script) in cls.DEMOS.items():
            for planted in (False, True):
                name = slug + ("-planted" if planted else "")
                d = os.path.join(cls.root, "project", name)
                shutil.copytree(os.path.join(FIXTURES, slug), d)
                if planted:
                    old, new, _cid = cls.FAULTS[slug]
                    src = open(os.path.join(d, script)).read()
                    assert src.count(old) == 1, (slug, old)
                    with open(os.path.join(d, script), "w") as f:
                        f.write(src.replace(old, new))
                env = {"RUNNER_TEMP": cls.root, "X402_CONSENT": ",".join(AL.CONSENT_KEYS)}
                port = free_port()
                rc = MR.self_run(["package", "--row", slug, "--base", "project", "--path", name, "--type", kind,
                                  "--runtime", "python", "--start", f"python3 {script} {port}",
                                  "--port", str(port), "--out", "out-" + name, "--root", cls.root], env)
                cls.runs[name] = (rc, os.path.join(cls.root, "out-" + name, "run.json"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.root, True)

    def setUp(self) -> None:
        if not have_docker():
            self.fail("docker is not available; this criterion needs docker")

    def run_of(self, name: str) -> dict:
        rc, path = self.runs[name]
        self.assertEqual(rc, 0, name)
        return json.load(open(path))

    def why(self, slug: str, run: dict) -> list[str]:
        root, commit = make_root()
        self.addCleanup(shutil.rmtree, root, True)
        pin = json.load(open(os.path.join(root, AL.PIN)))
        run = {**run, "suite": {**run["suite"], "repository": AL.REPOSITORY, "commit": commit, "version": "1.7.0"}}
        row = json.load(open(os.path.join(FIXTURES, slug, "row.json")))
        doc = {**verified(commit, run, slug=slug, source_repository=AL.REPOSITORY,
                          source_repository_number=str(row["repo_id"])),
               "run": REPOSITORY_URL + "/actions/runs/1"}
        return AL.eligibility(row, doc, pin, commit, root)

    def test_each_demo_passes_every_check_that_applies(self) -> None:
        for slug, (kind, _script) in self.DEMOS.items():
            with self.subTest(slug=slug):
                run = self.run_of(slug)
                res = run["results"]
                self.assertEqual(set(res), set(IDS))
                graded = {cid: res[cid]["status"] for cid in AL.GRADED[kind]}
                self.assertTrue(graded and all(s in ("pass", "not_applicable") for s in graded.values()), graded)
                self.assertTrue(any(s == "pass" for s in graded.values()), graded)
                missing = [cid for cid, e in res.items() if e["status"] == "not_run" and e.get("reason") != AL.R_SELF_HOSTED]
                self.assertEqual(missing, [])
                self.assertFalse([cid for cid, e in res.items() if e["status"] == "fail"])
                self.assertEqual(run["consent"], CONSENT)
                self.assertEqual(self.why(slug, run), [])

    def test_a_planted_fault_fails_that_check_and_is_not_eligible(self) -> None:
        for slug in self.DEMOS:
            with self.subTest(slug=slug):
                cid = self.FAULTS[slug][2]
                run = self.run_of(slug + "-planted")
                self.assertEqual(run["results"][cid]["status"], "fail", run["results"][cid])
                self.assertEqual([c for c, e in run["results"].items() if e["status"] != "pass"
                                  and e["status"] not in ("not_applicable", "not_run")], [cid])
                # Passing only (XC-165): refused with the one neutral line, which names no check.
                self.assertEqual(self.why(slug, run), [A.NOT_LISTED])

    def test_the_planted_copies_differ_from_the_demos_only_in_the_fault(self) -> None:
        for slug, (_kind, script) in self.DEMOS.items():
            with self.subTest(slug=slug):
                good = open(os.path.join(FIXTURES, slug, script)).read()
                bad = open(os.path.join(self.root, "project", slug + "-planted", script)).read()
                old, new, _cid = self.FAULTS[slug]
                self.assertEqual(good.replace(old, new), bad)
                self.assertNotEqual(good, bad)

    def test_the_dry_run_check_opens_labels_and_merges_nothing(self) -> None:
        stub = tempfile.mkdtemp(prefix="x402-gh-")
        self.addCleanup(shutil.rmtree, stub, True)
        calls = os.path.join(stub, "calls")
        with open(os.path.join(stub, "gh"), "w") as f:
            f.write(f"#!/bin/sh\necho \"$@\" >> '{calls}'\nexit 0\n")
        os.chmod(os.path.join(stub, "gh"), 0o755)
        for slug in self.DEMOS:
            for name in (slug, slug + "-planted"):
                with self.subTest(name=name):
                    root, commit = make_root()
                    self.addCleanup(shutil.rmtree, root, True)
                    run = self.run_of(name)
                    run = {**run, "suite": {**run["suite"], "repository": AL.REPOSITORY, "commit": commit,
                                            "version": "1.7.0"}}
                    doc = os.path.join(root, "verified.json")
                    with open(doc, "w") as f:
                        number = json.load(open(os.path.join(FIXTURES, slug, "row.json")))["repo_id"]
                        json.dump({**verified(commit, run, slug=slug, source_repository=AL.REPOSITORY,
                                              source_repository_number=str(number)),
                                   "run": REPOSITORY_URL + "/actions/runs/1"}, f)
                    env = {**os.environ, "PATH": stub + os.pathsep + os.environ.get("PATH", "")}
                    p = subprocess.run([sys.executable, os.path.join(TOOLS, "auto_listing.py"), "check", "--row-file",
                                        os.path.join(FIXTURES, slug, "row.json"), "--doc", doc, "--expect-commit",
                                        commit, "--dry-run", "--root", root], capture_output=True, text=True,
                                       env=env, timeout=120)
                    self.assertIn("dry run: nothing opened, labelled or merged", p.stdout)
                    self.assertEqual(p.returncode, 1 if name.endswith("-planted") else 0, p.stdout)
                    self.assertFalse(os.path.exists(calls), "the dry-run check called gh")


class SelfRunHelpers(unittest.TestCase):
    """The self-run waits for the server's own HTTP answer, and reads S0 from the live run only when it held."""

    def test_run_suite_grades_with_the_suite_root_it_is_given(self) -> None:
        # a pinned checkout passed as suite_root is the suite that grades; the default stays this checkout
        seen: list[str] = []
        real = MR.subprocess.run

        def spy(cmd: list[str], **kw: object) -> object:
            seen.append(str(kw["env"]["PYTHONPATH"]))  # type: ignore[index]
            return real(["true"], check=False)

        MR.subprocess.run = spy  # type: ignore[assignment]
        self.addCleanup(setattr, MR.subprocess, "run", real)
        private = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, private, True)
        pinned = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, pinned, True)
        MR.run_suite(["x"], private, suite_root=pinned)
        MR.run_suite(["x"], private)
        self.assertEqual(seen, [str(pinned / "src"), str(MR.ROOT / "src")])

    def test_wait_http_needs_an_http_answer_not_an_open_port(self) -> None:
        answers = iter([0, 0, 402])
        self.assertTrue(MR.wait_http("http://127.0.0.1:1/paid", 5, get=lambda u: (next(answers), {}, b"")))
        self.assertFalse(MR.wait_http("http://127.0.0.1:1/paid", 0.7, get=lambda u: (0, {}, b"")))

    def test_s0_held_only_on_a_graded_http_200(self) -> None:
        ok = {"http": 200, "checks": [{"check": "S1 SupportedResponse shape", "pass": True}]}
        self.assertTrue(MR.s0_held({"results": [ok]}))
        for bad in ({"results": []}, {"results": [{**ok, "http": 500}]}, {"results": [{**ok, "error": "x"}]},
                    {"results": [{**ok, "skipped": "budget"}]}, {"results": [{**ok, "checks": []}]},
                    {"results": [{**ok, "checks": [{"check": "S0 GET /supported answers HTTP 200", "pass": False}]}]},
                    {"results": [ok, {**ok, "http": 404}]}, None, {"results": "x"}):
            with self.subTest(bad=bad):
                self.assertFalse(MR.s0_held(bad))

    def test_results_map_sets_s0_from_the_live_run_only(self) -> None:
        live = {"results": [{"target": "http://127.0.0.1:1", "mode": "live-GET-only", "http": 200,
                             "checks": [{"check": "S1 shape", "pass": True, "severity": "error"}]}]}
        got = MR.results_map("facilitator", {"live.json": live}, {})
        self.assertEqual(got["S0"], {"status": "pass", "reason": MR.S0_HELD})
        live["results"][0]["http"] = 503
        self.assertNotEqual(MR.results_map("facilitator", {"live.json": live}, {})["S0"]["status"], "pass")
        self.assertNotEqual(MR.results_map("server", {"live.json": live}, {})["S0"]["status"], "pass")


class CheckIds(unittest.TestCase):
    """A run checked against --expect-commit at a commit other than the pinned one is held to that commit's catalogue:
    before a release is pinned, and on a pull request that adds a check after one is. A run at the pinned commit, and
    every run without --expect-commit, is held to the pinned release's own list."""

    def test_a_run_is_held_to_the_catalogue_of_the_commit_it_names(self) -> None:
        root = tempfile.mkdtemp(prefix="x402-ids-")
        self.addCleanup(shutil.rmtree, root, True)
        shutil.copytree(os.path.join(ROOT, "src", "x402conf"), os.path.join(root, "src", "x402conf"))
        g = ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "init", "-q", root], check=True)
        subprocess.run([*g, "add", "-A"], check=True)
        subprocess.run([*g, "commit", "-q", "-m", "base"], check=True)
        commit = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
        stale = {"tag": None, "checks": IDS[:-6]}
        self.assertEqual(AL.check_ids(stale, commit, root), IDS)
        self.assertEqual(AL.check_ids(stale, None, root), IDS[:-6])
        self.assertIsNone(AL.check_ids(stale, "b" * 40, root))
        # A release is pinned at another commit (the pull request case): the run names its own commit, so it is held
        # to its own catalogue, which has the checks the pinned release lacks.
        pinned = {"tag": "v1.7.0", "commit": "a" * 40, "checks": IDS[:-6]}
        self.assertEqual(AL.check_ids(pinned, commit, root), IDS)
        self.assertIsNone(AL.check_ids(pinned, "b" * 40, root))
        # A run at the pinned commit, or one that names no commit, is held to the pinned release's list.
        self.assertEqual(AL.check_ids({**pinned, "commit": commit}, commit, root), IDS[:-6])
        self.assertEqual(AL.check_ids(pinned, None, root), IDS[:-6])



class DemoHold(unittest.TestCase):
    """XC-219-AC03: the shortened hold applies only to slug atsp-protocol--x402-conformance-demo."""
    NOW = __import__("datetime").datetime(2026, 12, 15, 12, 0, tzinfo=__import__("datetime").timezone.utc)

    def pr(self, slug: str, hours: int = 2) -> dict:
        import datetime
        at = (self.NOW - datetime.timedelta(hours=hours)).isoformat()
        return {"number": 5, "author": BOT, "head_repository": "atsp-protocol/x402-conformance",
                "base_repository": "atsp-protocol/x402-conformance", "head_sha": "c" * 40,
                "files": [f"{AL.ROWS}/{slug}.json", f"{AL.OUT}/{slug}.json"],
                "labels": [AL.AUTO], "labelled_at": at, "labelled_by": BOT, "labelled_sha": "c" * 40}

    def test_demo_slug_with_the_dispatch_input_accepts_a_one_hour_hold(self):
        slug, bad = AL.rules(self.pr(AL.DEMO_SLUG, 2), self.NOW, demo_hold=True)
        self.assertEqual(slug, AL.DEMO_SLUG)
        self.assertEqual(bad, [])

    def test_every_other_slug_keeps_the_24_hour_hold_even_with_the_demo_input(self):
        for slug in ("atsp-protocol--other-demo", "example-pay"):
            _, bad = AL.rules(self.pr(slug, 2), self.NOW, demo_hold=True)
            self.assertTrue(any("younger than 24 hours" in b for b in bad), (slug, bad))

    def test_demo_slug_keeps_the_24_hour_hold_without_the_dispatch_input(self):
        _, bad = AL.rules(self.pr(AL.DEMO_SLUG, 2), self.NOW, demo_hold=False)
        self.assertTrue(any("younger than 24 hours" in b for b in bad), bad)


class DiscoveredRows(unittest.TestCase):
    """XC-344: a proposal and a removal, as the discovery job opens them, through the merge job as it runs live."""

    def setUp(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tests"))   # CI runs this module alone
        import test_discover_rows as W  # noqa: PLC0415 - it builds on this module
        self.w = W.World()
        self.w.setUp()
        self.addCleanup(self.w.doCleanups)
        self.before, self.after = W.DAY1_LATER, W.DAY2
        self.w.project()
        self.w.discover()

    def states(self) -> list[str]:
        return [p["state"] for p in self.w.state["prs"]]

    def test_a_proposal_as_opened_merges_after_the_hold_and_not_before(self) -> None:
        self.assertIn("the label is younger than 24 hours", self.w.merge(self.before))
        self.assertEqual(self.states(), ["OPEN"])
        self.assertIn("#1 merged (example--demo)", self.w.merge(self.after))
        self.assertEqual(self.states(), ["MERGED"])

    def test_a_removal_as_opened_merges_after_the_hold_and_not_before(self) -> None:
        self.w.merge(self.after)
        self.w.land(self.w.state["prs"][0])
        s = self.w.state
        s["repositories"]["Example/Demo"]["topics"] = []
        self.w.change(repositories=s["repositories"], search=[{"items": []}])
        self.w.discover()
        gone = self.w.files(self.w.state["prs"][1])
        self.assertIn("matrix/attestations/example--demo.json", gone)
        self.assertIn("the label is younger than 24 hours", self.w.merge(self.before))
        s["repositories"]["Example/Demo"]["topics"] = ["x402-conformance"]   # the topic is back: the reason is gone
        self.w.change(repositories=s["repositories"])
        self.assertIn("not due for removal any more", self.w.merge(self.after))
        s["repositories"]["Example/Demo"]["topics"] = []
        self.w.change(repositories=s["repositories"])
        self.assertIn("#2 merged (example--demo)", self.w.merge(self.after))

    def test_an_unchanged_run_resets_neither_the_head_nor_the_hold(self) -> None:
        first = self.w.state["prs"]
        head = self.w.git("rev-parse", first[0]["head"], cwd=self.w.origin)
        self.w.change(now="2026-12-22T09:00:00Z")
        self.w.discover()
        self.assertEqual(self.w.state["prs"], first)
        self.assertEqual(self.w.git("rev-parse", first[0]["head"], cwd=self.w.origin), head)
        s = self.w.state   # the owner's veto: a proposal they closed is not opened again an hour later
        s["prs"][0]["state"] = "CLOSED"
        self.w.change(prs=s["prs"])
        self.w.project(rid="9002", day="2026-12-22")
        self.w.discover()
        self.assertEqual(self.states(), ["CLOSED"])


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------- XC-210: accepted releases and tag objects
R18, R17, R19 = "2" * 40, "1" * 40, "3" * 40       # the v1.8.0, v1.7.0 and v1.9.0 release commits
T18, T17, V1 = "c" * 40, "d" * 40, "e" * 40      # their annotated tag objects, and v1's (on v1.8.0)


def pin_two(root: str, until17: str) -> dict:
    """suite.json with v1.8.0 pinned and v1.7.0 accepted until until17."""
    p = os.path.join(root, AL.PIN)
    pin = json.load(open(p))
    pin.update({"tag": "v1.8.0", "commit": R18, "version": "1.8.0", "accepted": [
        {"tag": "v1.8.0", "commit": R18, "tag_object": T18, "v1_tag_object": V1, "until": None},
        {"tag": "v1.7.0", "commit": R17, "tag_object": T17, "v1_tag_object": None, "until": until17}]})
    json.dump(pin, open(p, "w"))
    return pin


def pin_three(root: str, until17: str) -> dict:
    """XC-459: v1.9.0 pinned two days after v1.8.0: v1.7.0 stands third, with the date it had."""
    pin = pin_two(root, until17)
    pin["accepted"][0]["until"] = "2027-01-21"
    pin["accepted"].insert(0, {"tag": "v1.9.0", "commit": R19, "tag_object": "a" * 40, "v1_tag_object": None, "until": None})
    pin.update({"tag": "v1.9.0", "commit": R19, "version": "1.9.0"})
    with open(os.path.join(root, AL.PIN), "w", encoding="utf-8") as f:
        json.dump(pin, f)
    return pin


def fake_gh(digest: str, ref: str, signer: str = A.SIGNER_WORKFLOW, repo: str = REPO):
    """gh attestation verify as the spike saw it for an outside caller: it passes only when --signer-digest is the
    certificate's digest and the signer workflow is the suite's."""
    def gh(path: str, r: str, dg: str) -> object:
        if dg != digest or signer != A.SIGNER_WORKFLOW or r != repo:
            return None
        sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
        cert = {"issuer": A.ISSUER, "buildSignerURI": f"{HOST}{signer}@{ref}", "buildSignerDigest": digest,
                "runnerEnvironment": "github-hosted", "sourceRepositoryURI": f"{HOST}{repo}",
                "sourceRepositoryIdentifier": str(NUMBER), "sourceRepositoryOwnerIdentifier": str(OWNER),
                "runInvocationURI": f"{HOST}{repo}/actions/runs/1/attempts/1"}  # GitHub's form: run and attempt
        return [{"verificationResult": {"signature": {"certificate": cert},
                                        "statement": {"subject": [{"digest": {"sha256": sha}}]}}}]
    return gh


class _Signed(unittest.TestCase):
    def setUp(self) -> None:
        self.root, _ = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.real_gh = A.gh_verify
        self.addCleanup(setattr, A, "gh_verify", self.real_gh)
        self.f = os.path.join(self.root, "run.json")

    def signed(self, digest: str, ref: str, suite_commit: str, version: str, now: str, until17: str = "2099-01-01",
               pinned: Any = None, **kw: str) -> dict:
        pin = (pinned or pin_two)(self.root, until17)
        run = run_doc(suite_commit, suite={"repository": AL.REPOSITORY, "commit": suite_commit, "version": version})
        if AL.release_of(run) and AL.release_of(run) > AL.LAST_WITHOUT_RUN:  # type: ignore[operator]
            run["run"] = {"id": "1", "attempt": "1", "started": "2026-12-20T00:00:00Z"}  # XC-230: the release writes it
        with open(self.f, "w") as fh:
            json.dump(run, fh, sort_keys=True)
        A.gh_verify = fake_gh(digest, ref, **kw)
        doc, why = A.verify_suite(self.f, SLUG, self.root, None, row=row_doc(), now=now)
        self.assertEqual(why, [])
        self.pin = pin
        return doc  # type: ignore[return-value]


class Grace(_Signed):
    """XC-210-AC06. A passing run signed at the previous pin inside its window is listed, 'tested with' that pin's tag;
    after the window it is not; the merge path never takes --expect-commit."""

    def test_the_previous_pin_inside_its_window_is_eligible_and_tested_with_its_tag(self) -> None:
        doc = self.signed(T17, "refs/tags/v1.7.0", R17, "1.7.0", "2026-12-20")
        self.assertEqual((doc["signer"], doc["suite_status"], doc["tested_with"]), ("suite-workflow", "current", "v1.7.0"))
        self.assertEqual(AL.eligibility(row_doc(), doc, self.pin, R18, self.root), [])

    def test_the_previous_pin_after_its_window_is_not_eligible(self) -> None:
        doc = self.signed(T17, "refs/tags/v1.7.0", R17, "1.7.0", "2026-12-20", until17="2000-01-01")
        self.assertEqual(doc["signer"], "project-workflow")
        self.assertNotEqual(AL.eligibility(row_doc(), doc, self.pin, R18, self.root), [])

    def test_a_run_signed_two_releases_back_is_listed_until_its_own_date(self) -> None:
        for digest, tag, commit in ((T17, "v1.7.0", R17), (T18, "v1.8.0", R18)):
            with self.subTest(tag):
                doc = self.signed(digest, f"refs/tags/{tag}", commit, tag[1:], "2027-01-19", until17="2027-01-19",
                                  pinned=pin_three)
                self.assertEqual((doc["signer"], doc["suite_status"], doc["tested_with"]), ("suite-workflow", "current", tag))
                self.assertEqual(AL.eligibility(row_doc(), doc, self.pin, R19, self.root), [])
        doc = self.signed(T17, "refs/tags/v1.7.0", R17, "1.7.0", "2027-01-20", until17="2027-01-19", pinned=pin_three)
        self.assertEqual(doc["signer"], "project-workflow")

    def test_the_merge_path_never_takes_expect_commit(self) -> None:
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "auto_listing.py"), "merge", "--expect-commit", R18,
                            "--root", self.root], capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("never takes --expect-commit", p.stdout + p.stderr)



class RunIdentity(unittest.TestCase):
    """XC-230: run.json names the workflow run it came from (the run id, the attempt and the start time in UTC), so two
    runs of one commit no longer give the same bytes, and the listing check refuses a file that names another run than
    the one its attestation was made in. A file without the fields is judged as before only when it names a release
    that did not write them (1.7.2 or earlier); a later release's file must carry them."""

    ID, ATTEMPT, STARTED = "17389205461", "2", "2026-12-16T08:40:12Z"

    def setUp(self) -> None:
        self.root, self.commit = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.pin = json.loads(Path(self.root, AL.PIN).read_text(encoding="utf-8"))

    def block(self, **over: object) -> dict:
        return {"id": self.ID, "attempt": self.ATTEMPT, "started": self.STARTED, **over}

    def attested(self, run: dict, uri: object) -> dict:
        """The verified record of run, with the run the attestation's certificate names (None: it named none)."""
        doc = verified(self.commit, run)
        doc["run"] = uri
        return doc

    def why(self, run: dict, uri: object = None) -> list[str]:
        doc = self.attested(run, uri if uri is not None else RUN_URI.format(self.ID, self.ATTEMPT))
        return AL.eligibility(row_doc(), doc, self.pin, self.commit, self.root)

    def package(self, root: str, n: int, env: dict, clock: float, mode: str = "container") -> dict:
        """One self-run as the reusable workflow's step makes it, in container mode or in url mode (a stand-in for
        tools/url_run.py: ownership proven, no request sent)."""
        out = f"x402run{n}"
        url = ["--mode", "url", "--url", "https://example.com/paid"] if mode == "url" else []
        e = {"RUNNER_TEMP": root, **env, **({"X402_CONSENT": "unpaid_live", "GITHUB_REPOSITORY": REPO}
                                             if mode == "url" else {})}

        def stand_in(target: str, *, consent: set, repository: str) -> dict:
            del target, consent, repository
            return {"ownership": {"proven": True}, "checks": [], "offer": {}, "networks": [], "requests": []}
        rc = MR.self_run(["package", "--row", SLUG, "--base", "project", "--path", "demo", "--type", "server",
                          "--runtime", "python", "--start", "python3 server.py", "--port", "4020", "--out", out,
                          "--root", root, *url], e, grade=fake_grade, url_runner=stand_in, clock=lambda: clock)
        self.assertEqual(rc, 0)
        return json.loads(Path(root, out, "run.json").read_text(encoding="utf-8"))

    def test_two_runs_of_one_commit_differ(self) -> None:
        root = tempfile.mkdtemp(prefix="x402-rid-")
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "project", "demo"))
        first = self.package(root, 1, {"GITHUB_RUN_ID": "17389205461", "GITHUB_RUN_ATTEMPT": "1"}, 1797409200.0)
        second = self.package(root, 2, {"GITHUB_RUN_ID": "17389211907", "GITHUB_RUN_ATTEMPT": "1"}, 1797409260.0)
        self.assertEqual(first["suite"], second["suite"])  # the same commit of the suite
        self.assertNotEqual(Path(root, "x402run1", "run.json").read_bytes(), Path(root, "x402run2", "run.json").read_bytes())
        self.assertEqual(first["run"], {"id": "17389205461", "attempt": "1", "started": "2026-12-16T08:20:00Z"})
        self.assertEqual(second["run"], {"id": "17389211907", "attempt": "1", "started": "2026-12-16T08:21:00Z"})
        # each is the file of its own run only: graded against the other run's attestation it is refused
        for mine, other in ((first, second), (second, first)):
            run = run_doc(self.commit, run=mine["run"], suite={**run_doc(self.commit)["suite"], "version": "1.7.2"})
            self.assertEqual(self.why(run, RUN_URI.format(mine["run"]["id"], "1")), [])
            self.assertTrue(any("another workflow run" in b for b in self.why(run, RUN_URI.format(other["run"]["id"], "1"))))
        # url mode writes the same block
        u1 = self.package(root, 4, {"GITHUB_RUN_ID": "17389205461", "GITHUB_RUN_ATTEMPT": "1"}, 1797409200.0, "url")
        u2 = self.package(root, 5, {"GITHUB_RUN_ID": "17389205461", "GITHUB_RUN_ATTEMPT": "2"}, 1797409500.0, "url")
        self.assertEqual((u1["mode"], u1["run"]), ("url", {"id": "17389205461", "attempt": "1",
                                                           "started": "2026-12-16T08:20:00Z"}))
        self.assertEqual(u2["run"], {"id": "17389205461", "attempt": "2", "started": "2026-12-16T08:25:00Z"})
        # a run outside a workflow (no run id, or one that is not a number) writes no partial block
        for n, env in ((3, {}), (6, {"GITHUB_RUN_ID": "17389205461"}), (7, {"GITHUB_RUN_ID": "x", "GITHUB_RUN_ATTEMPT": "1"})):
            with self.subTest(env=env):
                self.assertNotIn("run", self.package(root, n, env, 1797409320.0))

    def test_the_run_the_attestation_names_is_eligible(self) -> None:
        for version in ("1.7.0", "1.7.1", "1.7.2", "1.8.0"):
            with self.subTest(version=version):
                run = run_doc(self.commit, run=self.block(), suite={**run_doc(self.commit)["suite"], "version": version})
                self.assertEqual(self.why(run), [])

    def test_another_run_id_is_refused(self) -> None:
        bad = self.why(run_doc(self.commit, run=self.block(id="17389205462")))
        self.assertIn(AL.R_OTHER_RUN, bad)
        self.assertFalse([b for b in bad if self.ID in b or "17389205462" in b], bad)  # no value of the file is echoed

    def test_another_attempt_is_refused(self) -> None:
        self.assertIn(AL.R_OTHER_RUN, self.why(run_doc(self.commit, run=self.block(attempt="1"))))
        self.assertIn(AL.R_OTHER_RUN, self.why(run_doc(self.commit, run=self.block()), RUN_URI.format(self.ID, "3")))

    def test_an_attestation_that_names_no_attempt_or_no_run_cannot_be_matched(self) -> None:
        run = run_doc(self.commit, run=self.block())
        for uri in (REPO_URL + "/actions/runs/" + self.ID, "", REPO_URL + "/actions/runs/" + self.ID + "/attempts/x"):
            with self.subTest(uri=uri):
                doc = self.attested(run, uri or None)
                self.assertIn(AL.R_RUN_UNMATCHED, AL.eligibility(row_doc(), doc, self.pin, self.commit, self.root))

    def test_a_partial_or_malformed_block_is_refused(self) -> None:
        for blk in ({"id": self.ID, "attempt": self.ATTEMPT}, self.block(id=""), self.block(id=17389205461),
                    self.block(attempt="02"), self.block(started="2026-12-16 08:40:12"), self.block(extra="x"),
                    self.block(started="2026-12-16T08:40:12+01:00"), None, "17389205461", []):
            with self.subTest(blk=blk):
                self.assertIn(AL.R_RUN_FORM, self.why(run_doc(self.commit, run=blk)))

    def test_a_file_of_an_earlier_accepted_release_is_judged_as_before(self) -> None:
        for version in ("1.7.0", "1.7.1", "1.6.4", "1.7.2"):  # 1.7.2 was released without the block
            with self.subTest(version=version):
                run = run_doc(self.commit, suite={**run_doc(self.commit)["suite"], "version": version})
                self.assertNotIn("run", run)
                self.assertEqual(self.why(run), [])
                self.assertEqual(self.why(run, REPO_URL + "/actions/runs/1"), [])  # the old attestation form too

    def test_a_file_of_a_release_that_writes_the_fields_must_carry_them(self) -> None:
        for version in ("1.7.3", "1.7.10", "1.8.0", "2.0.0"):
            with self.subTest(version=version):
                run = run_doc(self.commit, suite={**run_doc(self.commit)["suite"], "version": version})
                self.assertIn(AL.R_NO_RUN, self.why(run))

    def test_a_named_run_trips_no_secret_or_email_filter(self) -> None:
        text = json.dumps(run_doc(self.commit, run=self.block()), sort_keys=True)
        self.assertIsNone(A.SECRET.search(text))
        self.assertIsNone(A.EMAIL.search(text))

class FlagSpelling(unittest.TestCase):
    """A known flag written with '=' (--expect-commit=SHA) is refused with the usage text on every path. opts() matches
    whole arguments only, so before this such a flag was ignored without a word, and a run thought to be pinned to a
    commit was held to the default list instead."""

    def run_main(self, *argv: str) -> tuple[int, str]:
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                rc = AL.main(list(argv))
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 2
        return rc, out.getvalue()

    def test_a_known_flag_with_equals_is_refused_on_every_path(self) -> None:
        sha = "a" * 40
        for argv in (("check", "--slug", "x", f"--expect-commit={sha}"), ("check", "--slug=x"),
                     ("label", "--slug", "x", f"--expect-commit={sha}"), ("merge", "--now=2026-12-15T00:00:00Z"),
                     ("check", "--slug", "x", "--root=/tmp")):
            rc, out = self.run_main(*argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn("write it as two arguments", out, argv)

    def test_a_value_that_contains_equals_is_still_a_value(self) -> None:
        self.assertEqual(AL.opts(["check", "--slug", "a=b"], ("--slug",)), {"--slug": "a=b"})
