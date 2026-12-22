"""XC-354: the list of checks under a listed project says what its run recorded.

Under every row the matrix page has a drawer with one line for each check of the catalogue, and docs/site/matrix/rows.json
holds the same list. From 16 Dec 2026 that list was derived from the row's tier and its count of failures, so a check no
run had recorded read "pass". The list is made from the results the row's counts are made from: a recorded check reads
its recorded status, every other check reads not_run.

Passing only holds for every line: none reads fail or warn. A result that is not a pass reads "private", and so does
every result of a check that decides no listing, a pass too: such a check is in no count, and it can fail in a row that
stays listed, so its line must say nothing about what the run found."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from typing import Any
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import matrix_rows as M  # noqa: E402
from owner_add import row_sha256  # noqa: E402

T = M.T   # x402conf.tiers, as the page's generator holds it

SLUG = "example-pay"
RUN = f"evidence/impl-matrix/{SLUG}-1.4.0"
PASSED = ("P1", "P2", "P3", "P5")          # what the run of a built row recorded as passed
KINDS = ("none", "owner", "suite-run", "self-hosted", "queue", "facilitator", "client")


MARKED = "P99"   # a check that decides no listing, planted for one test: no row's count holds it
WORDS = {"pass", "not_applicable", "not_run", M.PRIVATE}     # all a public line may read


def passes(checks: list[dict[str, str]]) -> int:
    """The lines that read pass. No line may read anything but the four words."""
    assert {c["status"] for c in checks} <= WORDS, sorted({c["status"] for c in checks} - WORDS)
    return sum(1 for c in checks if c["status"] == "pass")


def marked() -> Any:
    """The catalogue with one more check, marked as deciding no listing (XC-345)."""
    return mock.patch.dict(T.S.CATALOG, {MARKED: {"profile": "resilience", "basis": "planted", "listing": False}})


def derived_before(v: dict[str, Any]) -> list[dict[str, str]]:
    """The list as tools/matrix_rows.py made it until XC-354: from the tier and the count of failures, never the results."""
    out = []
    for cid in T.catalogue():
        if cid in (v["na_reasons"] or {}):
            st = "not_applicable"
        elif v["tier"] == T.TIER1 and cid not in T.EXTERNAL:
            st = "not_run"
        else:
            st = "pass"       # a row with a failure is never shown, so "fail" was never reached
        out.append({"id": cid, "status": st})
    return out


def write(root: str, rel: str, doc: object) -> None:
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as h:
        json.dump(doc, h)


def recorded(**more: str) -> dict[str, dict[str, str]]:
    """A whole run as an attestation holds it: four passes, one check not applicable, the rest not run."""
    res = {cid: {"status": "not_run", "reason": "not requested in this workflow"} for cid in T.catalogue()}
    res.update({cid: {"status": "pass"} for cid in PASSED})
    res["P4"] = {"status": "not_applicable", "reason": "the endpoint offers no SVM network"}
    res.update({cid: {"status": st} for cid, st in more.items()})
    return res


def built(root: str, kind: str, **more: str) -> dict[str, Any]:
    """One accepted row of each kind tools/matrix_rows.py reads results for, with the evidence it reads them from."""
    row: dict[str, Any] = {
        "schema": "x402-conformance.matrix-row/1", "slug": SLUG, "project": "Example Pay", "type": "sdk",
        "repo": "https://github.com/example/example-pay", "languages": ["TypeScript"], "chains": ["EVM"],
        "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.4.0",
        "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
        "evidence": None, "tier": None, "attestation": None}
    suite = {"version": "1.8.0"}
    if kind == "owner":      # the owner's manual add: its own evidence, bound to the row
        row["consent"]["basis"] = "written agreement, 2026-12-14"
        row["tier"] = T.TIER_MLIVE
        write(root, f"{M.OWNER_EVIDENCE}/{SLUG}/evidence.json",
              {"slug": SLUG, "row_sha256": row_sha256(row), "passed": True, "ran_on": "2026-12-20", "suite": suite,
               "checks": [{"id": cid, "pass": True} for cid in PASSED]})
    elif kind == "suite-run":    # the suite's own workflow ran the package and signed the run: first tier
        row.update(tier=T.TIER1, attestation=f"matrix/attestations/{SLUG}.json")
        write(root, row["attestation"],
              {"schema": M.SUITE_RUN, "verified_at": "2026-12-20T10:00:00Z", "suite_status": "current",
               "run_json": json.dumps({"results": recorded(), "suite": suite})})
    elif kind == "self-hosted":  # the project's own signed attestation: second tier
        row.update(tier=T.TIER2, attestation=f"matrix/attestations/{SLUG}.json")
        write(root, row["attestation"],
              {"suite_status": "current",
               "attestation": {"results": recorded(**more), "suite": suite, "generated_at": "2026-12-20T10:00:00Z"}})
    elif kind in ("queue", "facilitator", "client"):   # a run the maintainers made, read from its run.json
        row["evidence"] = RUN
        write(root, M.COMPAT, {"rows": [{"row": RUN.rsplit("/", 1)[-1], "run": f"{RUN}/run.json",
                                         "run_at": "2026-12-20T10:00:00Z", "environment": "testnet"}]})
        run: dict[str, Any] = {"versions": {"x402-conformance": "1.8.0"}}
        if kind == "client":
            row["tier"] = T.TIER_MPACKAGE
            run.update(kind="client", results=[{"check": f"{cid} a client check", "status": "pass", "pass": True}
                                                for cid in ("C1", "C2")])
        else:
            row["tier"] = T.TIER_MFACILITATOR if kind == "facilitator" else T.TIER1
            ids = sorted(T.FACILITATOR_GRADED) if kind == "facilitator" else PASSED
            run["results"] = [{"target": "http://127.0.0.1:1",
                               "checks": [{"check": f"{cid} a check", "pass": True, "severity": "error"} for cid in ids]}]
        write(root, f"{RUN}/run.json", run)
    return row


class CheckList(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def view_of(self, kind: str) -> dict[str, Any]:
        root = os.path.join(self.root, kind)
        got = M.view([built(root, kind)], root)
        self.assertEqual(len(got), 1, kind)
        return got[0]

    def test_every_listed_row_lists_as_many_passes_as_it_counts(self) -> None:
        rows, problems = M.load_rows(ROOT)
        self.assertEqual(problems, [])
        listed = M.view(rows, ROOT)
        self.assertTrue(listed, "no listed row to read")
        with open(os.path.join(ROOT, "docs", "site", "matrix", "rows.json"), encoding="utf-8") as h:
            published = {v["slug"]: v for v in json.load(h)["rows"]}
        for v in listed:
            with self.subTest(row=v["slug"]):
                self.assertEqual([c["id"] for c in v["checks"]], T.catalogue())
                self.assertEqual(passes(v["checks"]), v["checks_passed"] or 0)    # a row without a count holds none
                self.assertEqual(published[v["slug"]]["checks"], v["checks"], "the published list is not this one")
                self.assertEqual(passes(published[v["slug"]]["checks"]), published[v["slug"]]["checks_passed"] or 0)
        # and one built row of each kind, so that no way of reading results is left to the rows listed today
        counts = {}
        for kind in KINDS:
            with self.subTest(kind=kind):
                v = self.view_of(kind)
                counts[kind] = v["checks_passed"]
                self.assertEqual(passes(v["checks"]), v["checks_passed"] or 0)
                self.assertNotIn("fail", {c["status"] for c in v["checks"]})
        self.assertEqual(counts, {"none": None, "owner": 4, "suite-run": 4, "self-hosted": 4, "queue": 4,
                                  "facilitator": len(T.FACILITATOR_GRADED), "client": 2})

    def test_a_check_the_run_did_not_record_reads_not_run(self) -> None:
        said = M.check_list({"P1": {"status": "pass"}, "P4": {"status": "not_applicable", "reason": "no SVM network"},
                             "P6": {"status": "warn"}, "P7": {"status": "fail"}, "P9": {"status": "certified"},
                             "P10": "pass", "R1": {"pass": True}, "not-a-check": {"status": "pass"}})
        self.assertEqual([c["id"] for c in said], T.catalogue())
        status = {c["id"]: c["status"] for c in said}
        # passing only: a warning and a failure are never a line of the public list
        self.assertEqual({k: status[k] for k in ("P1", "P4", "P6", "P7")},
                         {"P1": "pass", "P4": "not_applicable", "P6": M.PRIVATE, "P7": M.PRIVATE})
        self.assertFalse({"fail", "warn"} & set(status.values()))
        # a status the suite does not write, an entry that is no result, and a check with no entry: none reads pass
        self.assertEqual({status[k] for k in ("P9", "P10", "R1")}, {"not_run"})
        self.assertEqual({s for k, s in status.items() if k not in ("P1", "P4", "P6", "P7")}, {"not_run"})
        for nothing in (None, {}, [], "pass"):
            self.assertEqual({c["status"] for c in M.check_list(nothing)}, {"not_run"})
        # a row with no run, and a row whose run recorded four passes: every other line reads not_run
        self.assertEqual({c["status"] for c in self.view_of("none")["checks"]}, {"not_run"})
        owner = {c["id"]: c["status"] for c in self.view_of("owner")["checks"]}
        self.assertEqual(sorted(k for k, s in owner.items() if s == "pass"), sorted(PASSED))
        self.assertEqual({s for k, s in owner.items() if k not in PASSED}, {"not_run"})
        whole = {c["id"]: c["status"] for c in self.view_of("self-hosted")["checks"]}
        self.assertEqual((whole["P4"], whole["P6"], whole["R1"]), ("not_applicable", "not_run", "not_run"))
        queue = {c["id"]: c["status"] for c in self.view_of("queue")["checks"]}
        self.assertEqual({queue[k] for k in T.catalogue() if k not in T.EXTERNAL}, {"not_run"})
        # a check that decides no listing: whatever its run found reads the one word, so the word tells nothing
        with marked():
            self.assertFalse(T.decides_listing(MARKED))
            for found, reads in (("pass", M.PRIVATE), ("fail", M.PRIVATE), ("warn", M.PRIVATE),
                                 ("not_applicable", "not_applicable"), ("not_run", "not_run")):
                said = {c["id"]: c["status"] for c in M.check_list({MARKED: {"status": found}, "P1": {"status": "pass"}})}
                self.assertEqual((said[MARKED], said["P1"]), (reads, "pass"), found)
            # and in a row that stays listed although that check failed: its count and its other lines are as before
            for found in ("fail", "warn", "pass"):
                root = os.path.join(self.root, f"marked-{found}")
                got = M.view([built(root, "self-hosted", **{MARKED: found})], root)
                self.assertEqual(len(got), 1, "a check that decides no listing took the row off the page")
                lines = {c["id"]: c["status"] for c in got[0]["checks"]}
                self.assertEqual((lines[MARKED], got[0]["checks_passed"], passes(got[0]["checks"])), (M.PRIVATE, 4, 4))
                self.assertFalse({"fail", "warn"} & set(lines.values()))

    def test_the_list_as_it_was_derived_before_fails(self) -> None:
        wrong = {}
        for kind in KINDS:
            v = self.view_of(kind)
            before = passes(derived_before(v))
            if before != (v["checks_passed"] or 0):
                wrong[kind] = (before, v["checks_passed"])
        everything = len(T.catalogue())    # before, every check a row did not mark not applicable read pass
        self.assertEqual(wrong, {"none": (everything, None), "owner": (everything, 4), "self-hosted": (everything - 1, 4),
                                 "suite-run": (len(T.EXTERNAL) - 1, 4), "queue": (len(T.EXTERNAL) - 2, 4),
                                 "facilitator": (everything - self.na("facilitator"), len(T.FACILITATOR_GRADED)),
                                 "client": (everything - self.na("client"), 2)})

    def na(self, kind: str) -> int:
        return len(self.view_of(kind)["na_reasons"])


if __name__ == "__main__":
    unittest.main()
