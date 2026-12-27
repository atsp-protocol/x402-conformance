"""tools/attestation.py and src/x402conf/tiers.py (XC-98): the run queue verifies a project's own signed full-suite
run and never runs it. A row becomes tier 2, Full suite (self-hosted), only with an attestation from the row's own
repository, on a release tag, signed by GitHub Actions OIDC for that repository at the attested commit, tag and run,
over this exact file, with every check of the pinned suite present (a check that does not apply has a reason). An
attestation from another suite ref is recorded and the row shows the suite version it was tested with (XC-213)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from x402conf import spec  # noqa: E402
from x402conf import tiers as T  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "attestation.py")
ISSUE = "https://github.com/atsp-protocol/x402-conformance/issues/7"
COMMIT = "c0ffee" + "0" * 34
PIN = {"tag": "v1.7.0", "commit": "1" * 40, "version": "1.7.0"}


NUMBER, OWNER = 101, 202   # what GitHub writes into the certificate for the example's repository (XC-446)


def give_number(root: str, slug: str, repo: str) -> None:
    """The entry that binds a row to its repository's number, as a person adds it."""
    p = os.path.join(root, "matrix", "repository-numbers.json")
    book = json.load(open(p))
    book[slug] = {"repository": repo, "repository_number": NUMBER, "owner_number": OWNER}
    with open(p, "w") as f:
        json.dump(book, f, indent=1)


def make_root() -> str:
    root = tempfile.mkdtemp()
    shutil.copytree(os.path.join(ROOT, "matrix"), os.path.join(root, "matrix"))
    shutil.copytree(os.path.join(ROOT, "evidence", "impl-matrix"), os.path.join(root, "evidence", "impl-matrix"))
    shutil.copytree(os.path.join(ROOT, "docs"), os.path.join(root, "docs"))
    p = os.path.join(root, "matrix", "queue", "suite.json")
    d = json.load(open(p))
    d.update(PIN)
    json.dump(d, open(p, "w"))
    give_number(root, "example-pay", "example/example-pay")
    row = {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay", "type": "sdk",
           "repo": "https://github.com/example/example-pay", "site": None, "languages": ["TypeScript"],
           "chains": ["EVM"], "networks": ["eip155:84532"], "environments": ["testnet"],
           "testnet_endpoint": "https://sandbox.example.com/paid", "version": "1.4.0", "contact": "@example",
           "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True, "hook": True},
           "source_issue": ISSUE, "evidence": None, "tier": None, "attestation": None,
           "program_start": "2026-10-25", "program_end": "2027-04-25"}
    json.dump(row, open(os.path.join(root, "matrix", "rows", "example-pay.json"), "w"))
    return root


def make_attestation(root: str, **over: object) -> tuple[str, str]:
    """An attestation file and the gh attestation verify output that signs it.

    The results are the pinned suite's checks. A check the pin does not list is not a current-suite attestation.
    """
    pin_doc = json.load(open(os.path.join(root, "matrix", "queue", "suite.json")))
    ids = pin_doc.get("checks") if isinstance(pin_doc.get("checks"), list) and pin_doc.get("checks") else spec.CATALOG
    results = {cid: {"status": "pass"} for cid in ids}
    for cid in ("U1", "U2", "U3", "B1", "B2", "B3", "X1", "X2", "G1", "W1", "W2", "W3", "D1"):
        results[cid] = {"status": "not_applicable", "reason": "this server has no such surface"}
    doc = {"schema": T.ATTESTATION_FORMAT, "row": "example-pay",
           "suite": {"repository": "atsp-protocol/x402-conformance", "ref": "v1", "version": "1.7.0"},
           "vendor": {"repository": "example/example-pay", "ref": "v1.5.0", "ref_type": "tag", "commit": COMMIT,
                      "workflow_ref": "example/example-pay/.github/workflows/x402-conformance-notify.yml@refs/tags/v1.5.0",
                      "run_id": "123", "run_attempt": "1"},
           "generated_at": "2026-10-22T10:00:00Z", "results": results}
    for k, v in over.items():
        if k == "results":
            doc["results"] = {**results, **v}  # type: ignore[dict-item]
        elif isinstance(v, dict):
            doc[k] = {**doc[k], **v}  # type: ignore[dict-item]
        else:
            doc[k] = v
    f = os.path.join(root, "x402-conformance-attestation.json")
    with open(f, "w") as fh:
        json.dump(doc, fh)
    cert = {"issuer": "https://token.actions.githubusercontent.com",
            "sourceRepositoryURI": "https://github.com/example/example-pay", "sourceRepositoryDigest": COMMIT,
            "sourceRepositoryIdentifier": str(NUMBER), "sourceRepositoryOwnerIdentifier": str(OWNER),
            "sourceRepositoryRef": "refs/tags/v1.5.0",
            "runInvocationURI": "https://github.com/example/example-pay/actions/runs/123/attempts/1"}
    g = os.path.join(root, "verify.json")
    gh = [{"verificationResult": {"signature": {"certificate": cert}, "statement": {
        "subject": [{"name": "x402-conformance-attestation.json",
                     "digest": {"sha256": hashlib.sha256(open(f, "rb").read()).hexdigest()}}]}}}]
    json.dump(gh, open(g, "w"))
    return f, g


def verify(root: str, f: str, g: str, *extra: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, TOOL, "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                        "--now", "2026-10-25T20:00:00Z", "--root", root, *extra], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class Attestation(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)

    def row(self) -> dict:
        return json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))

    def test_a_verified_attestation_makes_the_row_tier_2(self) -> None:
        f, g = make_attestation(self.root)
        rc, out = verify(self.root, f, g, "--apply")
        self.assertEqual(rc, 0, out)
        row = self.row()
        self.assertEqual((row["tier"], row["attestation"], row["version"]),
                         ("full-suite-self-hosted", "matrix/attestations/example-pay.json", "1.5.0"))
        md = open(os.path.join(self.root, "docs", "MATRIX.md")).read()
        line = next(x for x in md.splitlines() if "project-example-pay" in x)
        self.assertIn("| Full suite (self-hosted) |", line)
        # The denominator is the repository's pin. XC-345: a check marked as deciding no listing is in no count, so the
        # number is the pinned checks, less the marked, less the thirteen not applicable: counted here from the pin's
        # ids and the catalogue's marks, not by the function that makes the row.
        # A deprecated check (XC-451) is exercised by no row, and it KEEPS ITS PLACE in a row's counts: where it ran it reads
        # not applicable, so that no listed row moves when a check is deprecated.
        deprecated = [i for i in T.pinned_checks() if "deprecated" in spec.CATALOG.get(i, {})]
        marked = {i for i, entry in spec.CATALOG.items() if entry.get("listing") is False} | set(deprecated)
        n = len([i for i in T.pinned_checks() if i not in marked]) - 13
        self.assertEqual(len(deprecated), 2, deprecated)
        self.assertIn(f"| {n}/{n} | {n} exercised / {13 + len(deprecated)} NA / 0 needs self-hosted | v1.7.0 |", line)
        svg = open(os.path.join(self.root, "docs", "site", "badge", "example-pay.svg")).read()
        self.assertIn("Full suite (self-hosted) \u00b7 x402-conformance v1.7.0 \u00b7 Optitransfer", svg)
        self.assertIn(f"{n}/{n} checks \u00b7 2026-10-22", svg)
        self.assertIn("#2e7d32", svg)
        r = subprocess.run([sys.executable, TOOL, "check", "--root", self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--check", "--root", self.root],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_an_older_suite_is_listed_with_the_version_it_was_tested_with(self) -> None:
        # XC-213 (never shamed): the row shows the suite it was tested with and the date; the badge stays the listed one.
        f, g = make_attestation(self.root, suite={"ref": "v1.6.0", "version": "1.6.0"})
        rc, out = verify(self.root, f, g, "--apply")
        self.assertEqual(rc, 0, out)
        self.assertIn("earlier", out)
        md = open(os.path.join(self.root, "docs", "MATRIX.md")).read()
        self.assertIn("| v1.6.0 |", md)
        self.assertIn("tested with v1.6.0", md)
        svg = open(os.path.join(self.root, "docs", "site", "badge", "example-pay.svg")).read()
        self.assertIn("x402-conformance v1.6.0", svg)
        self.assertIn("#2e7d32", svg)
        self.assertNotIn("#9e9e9e", svg)

    def test_refused_attestations_write_nothing(self) -> None:
        cases = {
            "another repository": {"vendor": {"repository": "evil/repo"}},
            "a branch": {"vendor": {"ref_type": "branch", "ref": "main"}},
            "another row": {"row": "other"},
            "a missing applicable check": {"results": {"R2": {"status": "not_run"}}},
            "a reasonless not applicable": {"results": {"R3": {"status": "not_applicable"}}},
            "an email": {"results": {"U1": {"status": "not_applicable", "reason": "ask me@example.com"}}},
        }
        for name, over in cases.items():
            f, g = make_attestation(self.root, **over)
            rc, out = verify(self.root, f, g, "--apply")
            self.assertEqual(rc, 1, f"{name}: {out}")
            self.assertIsNone(self.row()["tier"], name)
            self.assertFalse(os.path.exists(os.path.join(self.root, "matrix", "attestations", "example-pay.json")), name)

    def test_the_signature_must_be_over_this_file_by_the_rows_repository(self) -> None:
        f, g = make_attestation(self.root)
        gh = json.load(open(g))
        for field, value in (("sourceRepositoryURI", "https://github.com/evil/repo"),
                             ("sourceRepositoryDigest", "d" * 40), ("sourceRepositoryRef", "refs/heads/main"),
                             ("issuer", "https://example.com"),
                             ("runInvocationURI", "https://github.com/example/example-pay/actions/runs/999/attempts/1")):
            bad = json.loads(json.dumps(gh))
            bad[0]["verificationResult"]["signature"]["certificate"][field] = value
            json.dump(bad, open(g, "w"))
            rc, out = verify(self.root, f, g)
            self.assertEqual(rc, 1, f"{field}: {out}")
            self.assertIn("signing identity", out)
        json.dump(gh, open(g, "w"))
        with open(f, "a") as fh:
            fh.write(" ")  # the signature no longer covers the file
        rc, out = verify(self.root, f, g)
        self.assertEqual(rc, 1, out)
        self.assertIn("no verified signature", out)
        rc, out = verify(self.root, f, os.path.join(self.root, "missing.json"))
        self.assertEqual(rc, 1, out)

    def test_nothing_is_verified_without_a_pinned_suite_and_a_signed_run_has_no_end_date(self) -> None:
        p = os.path.join(self.root, "matrix", "queue", "suite.json")
        d = json.load(open(p))
        f, g = make_attestation(self.root)
        json.dump({**d, "tag": None}, open(p, "w"))
        self.assertIn("no suite release is pinned", verify(self.root, f, g)[1])
        json.dump(d, open(p, "w"))
        r = subprocess.run([sys.executable, TOOL, "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                            "--now", "2027-04-26T00:00:00Z", "--root", self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)  # one day after program_end: listing it has no end (XC-409)
        self.assertIn("verified for example-pay", r.stdout)

    def test_the_action_writes_one_entry_per_check_with_reasons(self) -> None:
        d = os.path.join(self.root, "results")
        os.makedirs(d)
        shutil.copy2(os.path.join(ROOT, "evidence", "impl-matrix", "express-2.28.0", "run.json"),
                     os.path.join(d, "resource-server.json"))
        out = os.path.join(self.root, "gh-out")
        env = {"X402C_DIR": d, "X402C_ROW": "example-pay", "X402C_NOT_APPLICABLE": "U1: no upto scheme; X1: no MCP tools",
               "X402C_SUITE_REF": "v1.7.0", "GITHUB_REPOSITORY": "example/example-pay", "GITHUB_REF_NAME": "v1.5.0",
               "GITHUB_REF_TYPE": "tag", "GITHUB_SHA": COMMIT, "GITHUB_RUN_ID": "123", "GITHUB_OUTPUT": out}
        self.assertEqual(T.action_attestation(env), 0)
        doc = json.load(open(os.path.join(d, "attestation", T.ATTESTATION_FILE)))
        self.assertEqual(sorted(doc["results"]), sorted(spec.CATALOG))
        self.assertEqual(doc["results"]["U1"], {"status": "not_applicable", "reason": "no upto scheme", "declared": True})
        self.assertEqual(doc["results"]["R0"]["status"], "pass")
        self.assertEqual(doc["results"]["S0"]["status"], "not_run")
        self.assertEqual((doc["vendor"]["repository"], doc["vendor"]["commit"], doc["suite"]["ref"]),
                         ("example/example-pay", COMMIT, "v1.7.0"))
        self.assertIn("attestation=", open(out).read())
        self.assertEqual(T.action_attestation({**env, "X402C_NOT_APPLICABLE": "Z9: nope"}), 1)
        self.assertNotRegex(json.dumps(doc), r"[0-9a-f]{64}|BEGIN|@[a-z]+\.[a-z]")

    def test_tier_1_counts_only_the_external_checks(self) -> None:
        r = T.tier1_results(T.results_from_run(os.path.join(ROOT, "tests", "tier1_run.json")))
        self.assertEqual(set(r), set(T.EXTERNAL))
        c = T.denominator(r, T.TIER1)
        pin = json.load(open(os.path.join(ROOT, "matrix", "queue", "suite.json")))
        # XC-345: a check marked as deciding no listing is in no count. Counted here from the pin's own ids and the
        # catalogue's marks, not by the function under test: the pinned checks, less the marked, less the eleven. A
        # deprecated check (XC-451) is NOT marked so: it keeps its place in a row's counts, and no listed row moves.
        marked = {i for i, entry in spec.CATALOG.items() if entry.get("listing") is False}
        rest = len([i for i in pin["checks"] if i not in marked]) - len(T.EXTERNAL)
        self.assertEqual((c["passed"], c["applicable"], c["failed"], c["not_applicable"], c["needs_self_hosted"]),
                         (8, 9, 1, 2, rest))
        self.assertEqual(len(pin["checks"]) - len(marked & set(pin["checks"])), c["catalogue"])
        self.assertEqual((r["R16a"]["status"], r["R24"]["status"]), ("pass", "pass"))
        self.assertTrue(T.EXTERNAL <= set(spec.CATALOG))
        self.assertTrue(set(pin["checks"]) <= set(spec.CATALOG))


# ---------------------------------------------------------------- XC-210: accepted releases and tag objects
import importlib.util as _iu  # noqa: E402

_spec = _iu.spec_from_file_location("_tal_fixture", os.path.join(ROOT, "tests", "test_auto_listing.py"))
assert _spec is not None and _spec.loader is not None
TAL = _iu.module_from_spec(_spec)
_spec.loader.exec_module(TAL)  # the shared fixture (row, run, pin and a gh that behaves as for an outside caller)


class AcceptedDigests(TAL._Signed):
    """XC-210-AC03. A run signed at the current pin, and one at the previous pin inside its window, are accepted; one at
    the previous pin after its window, and one at a commit in no entry, are refused."""

    def test_a_run_signed_at_the_current_pin_is_accepted(self) -> None:
        doc = self.signed(TAL.T18, "refs/tags/v1.8.0", TAL.R18, "1.8.0", "2026-12-20")
        self.assertEqual((doc["signer"], doc["suite_status"], doc["accepted"]["tag"]), ("suite-workflow", "current", "v1.8.0"))

    def test_a_run_signed_at_the_previous_pin_inside_its_window_is_accepted(self) -> None:
        doc = self.signed(TAL.T17, "refs/tags/v1.7.0", TAL.R17, "1.7.0", "2026-12-20", until17="2027-01-19")
        self.assertEqual((doc["signer"], doc["suite_status"], doc["tested_with"]), ("suite-workflow", "current", "v1.7.0"))

    def test_a_run_signed_at_the_previous_pin_after_its_window_is_refused(self) -> None:
        doc = self.signed(TAL.T17, "refs/tags/v1.7.0", TAL.R17, "1.7.0", "2027-01-20", until17="2027-01-19")
        self.assertEqual(doc["signer"], "project-workflow")

    def test_a_run_signed_at_a_commit_in_no_entry_is_refused(self) -> None:
        doc = self.signed("8" * 40, "refs/tags/v1.6.0", "8" * 40, "1.6.0", "2026-12-20")
        self.assertEqual(doc["signer"], "project-workflow")
        self.assertNotEqual(doc["suite_status"], "current")


class SignerDigests(TAL._Signed):
    """XC-210-AC05. A signer digest equal to the release commit, the release tag object or v1's tag object of ONE
    accepted entry, with run.json's suite commit that entry's commit, is accepted; a branch ref, a lightweight tag on
    another commit, a fork's workflow, an unlisted tag object and a suite-commit mismatch are refused. The caller is
    an outside repository (example/example-pay), the case a same-repository run cannot show."""

    def ok(self, doc: dict, tag: str) -> None:
        self.assertEqual(doc["signer"], "suite-workflow")
        self.assertEqual(doc["suite_status"], "current")
        self.assertEqual(doc["tested_with"], tag)
        self.assertEqual(TAL.AL.eligibility(TAL.row_doc(), doc, self.pin, TAL.R18, self.root), [])

    def refused(self, doc: dict) -> None:
        self.assertNotEqual(TAL.AL.eligibility(TAL.row_doc(), doc, self.pin, TAL.R18, self.root), [])

    def test_the_release_commit_through_a_lightweight_tag_is_accepted(self) -> None:
        self.ok(self.signed(TAL.R18, "refs/tags/v1.8.0", TAL.R18, "1.8.0", "2026-12-20"), "v1.8.0")

    def test_the_release_tag_object_is_accepted(self) -> None:
        self.ok(self.signed(TAL.T18, "refs/tags/v1.8.0", TAL.R18, "1.8.0", "2026-12-20"), "v1.8.0")

    def test_v1s_tag_object_is_accepted(self) -> None:
        self.ok(self.signed(TAL.V1, "refs/tags/v1", TAL.R18, "1.8.0", "2026-12-20"), "v1.8.0")

    def test_a_branch_ref_at_the_release_commit_is_refused(self) -> None:
        doc = self.signed(TAL.R18, "refs/heads/main", TAL.R18, "1.8.0", "2026-12-20")
        self.assertEqual(doc["signer"], "project-workflow")
        self.refused(doc)

    def test_a_lightweight_tag_on_another_commit_is_refused(self) -> None:
        doc = self.signed("9" * 40, "refs/tags/v1.8.0", TAL.R18, "1.8.0", "2026-12-20")
        self.assertEqual(doc["signer"], "project-workflow")
        self.refused(doc)

    def test_a_forks_workflow_is_refused(self) -> None:
        fork = "someone/x402-conformance/.github/workflows/conformance.yml"
        doc = self.signed(TAL.T18, "refs/tags/v1.8.0", TAL.R18, "1.8.0", "2026-12-20", signer=fork)
        self.assertEqual(doc["signer"], "project-workflow")
        self.refused(doc)

    def test_an_unlisted_tag_object_is_refused(self) -> None:
        doc = self.signed("f" * 40, "refs/tags/v1.8.0", TAL.R18, "1.8.0", "2026-12-20")
        self.assertEqual(doc["signer"], "project-workflow")
        self.refused(doc)

    def test_a_tag_object_with_the_wrong_ref_is_refused(self) -> None:
        doc = self.signed(TAL.T18, "refs/tags/v1", TAL.R18, "1.8.0", "2026-12-20")
        self.assertEqual(doc["signer"], "project-workflow")
        self.refused(doc)

    def test_a_suite_commit_that_is_not_the_signed_releases_is_refused(self) -> None:
        doc = self.signed(TAL.T18, "refs/tags/v1.8.0", TAL.R17, "1.7.0", "2026-12-20")
        self.assertEqual(doc["signer"], "suite-workflow")
        self.assertNotEqual(doc["suite_status"], "current")
        self.refused(doc)


if __name__ == "__main__":
    unittest.main()
