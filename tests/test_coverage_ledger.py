"""XC-54: the coverage ledger checker catches missing evidence or reason, bad hashes, unknown tasks and hosted coverage.
XC-394: a cell says what the catalogue shows, in one of three states, each with its proof."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import coverage_ledger as CL  # noqa: E402


def load() -> dict:
    return json.loads(Path(ROOT, "docs", "coverage-ledger.json").read_text(encoding="utf-8"))


class Ledger(unittest.TestCase):
    def test_real_ledger_passes_and_has_the_required_rows(self):
        ok, msg = CL.check(ROOT)
        self.assertTrue(ok, msg)
        doc = load()
        self.assertGreaterEqual(len(doc["facilitators"]), 80)
        self.assertGreaterEqual(len(doc["chains"]), 17)
        self.assertGreaterEqual(len(doc["languages"]), 7)

    def test_a_row_with_neither_evidence_nor_reason_is_detected(self):
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("kind") == "self-hosted" and r.get("task"))
        row.pop("task")
        bad = CL.problems(doc, ROOT)
        self.assertTrue(any("neither evidence nor task nor out-of-reach reason" in b for b in bad), bad)

    def test_an_evidence_link_whose_hash_does_not_verify_is_detected(self):
        d = tempfile.mkdtemp(prefix="xc54-")
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copy2(os.path.join(ROOT, "proofline.json"), os.path.join(d, "proofline.json"))
        shutil.copytree(os.path.join(ROOT, "evidence", "devnet"), os.path.join(d, "evidence", "devnet"))
        p = Path(d, "evidence", "devnet", "run.json")
        p.write_text(p.read_text() + " ", encoding="utf-8")
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("evidence") == "evidence/devnet")
        self.assertIsNotNone(row)
        bad = CL.problems(doc, d)
        self.assertTrue(any("hash does not verify for run.json" in b for b in bad), bad)

    def test_a_task_id_not_in_proofline_is_detected(self):
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("task"))
        row["task"] = "XC-999999"
        bad = CL.problems(doc, ROOT)
        self.assertTrue(any("is not in proofline.json" in b for b in bad), bad)

    def test_a_hosted_row_marked_covered_by_verify_or_settle_is_detected(self):
        doc = load()
        row = next(r for r in doc["facilitators"] if r.get("kind") == "hosted")
        row.pop("reason", None)
        row["evidence"] = "evidence/devnet"
        bad = CL.problems(doc, ROOT)
        self.assertTrue(any("hosted facilitator cannot be marked covered by a /verify or /settle run" in b for b in bad), bad)


def planted(kind: str, name: str, **row: object) -> list[str]:
    """What the checker says of one row of the tree's ledger, replaced by the row given."""
    doc = load()
    i = next(i for i, r in enumerate(doc[kind]) if r["name"] == name)
    doc[kind][i] = {"name": name, **row}
    return CL.problems(doc, ROOT)


class States(unittest.TestCase):
    def one(self, bad: list[str], said: str) -> None:
        self.assertEqual(len(bad), 1, bad)
        self.assertIn(said, bad[0])

    def test_a_cell_that_waits_while_its_checks_ship_fails(self):
        self.one(planted("schemes", "upto", state="open", task="no task yet"),
                 "waits while the catalogue has checks for it: P7, R55, U1, U2, U3, U4")
        old = planted("transports", "mcp", task="XC-51")  # the row as 2.0.0 had it
        self.assertTrue(any("waits while the catalogue has checks for it: X1, X2" in b for b in old), old)
        self.one(planted("chains", "xrpl", family="XRPL", state="open", task="no task yet"),
                 "waits while the catalogue has checks for it: P4")
        self.one(planted("schemes", "upto", state="checks, no run on record", checks=["P7", "U1"]), "the catalogue has")

    def test_a_chain_named_in_the_text_of_a_check_has_no_check_by_that(self):
        cat = {**CL.catalogue(ROOT), "P99": {"basis": "Stellar exact and XRPL exact say so, for every chain"}}
        for row in load()["chains"]:
            self.assertEqual(CL.checks_for("chains", row, cat), ["P4"] if row["name"] == "xrpl" else [], row["name"])
        self.assertEqual(CL.checks_for("chains", {"name": "xrpl"}, {}), [], "a check that is gone from the catalogue")

    def test_a_cell_naming_an_unknown_task_fails(self):
        self.one(planted("languages", "Java", state="open", task="XC-999999"), "is not in proofline.json")

    def test_a_cell_naming_a_task_that_cannot_fill_it_fails(self):
        for kind, name in (("languages", "Java"), ("extensions", "eip2612-gas-sponsoring")):
            self.one(planted(kind, name, state="open", task="XC-51"), f"names no {kind[:-1]}, so it can't fill this cell")
        for kind, says in CL.KINDS.items():  # XC-51 is about facilitators, and about no other kind
            hit = re.search(rf"\b(?:{says})\b", CL.tasks_of(ROOT)["XC-51"], re.I)
            self.assertEqual(bool(hit), kind == "facilitators", kind)
        self.assertEqual(planted("languages", "Java", state="open", task="XC-71"), [])

    def test_a_cell_with_no_task_yet_is_open_and_counted(self):
        self.assertEqual(planted("languages", "Java", state="open", task="no task yet"), [])
        d = tempfile.mkdtemp(prefix="xc394-")
        self.addCleanup(shutil.rmtree, d, True)
        for f in ("proofline.json", "evidence"):
            os.symlink(os.path.join(ROOT, f), os.path.join(d, f))
        os.mkdir(os.path.join(d, "docs"))

        def counts(doc: dict) -> tuple[int, int]:
            Path(d, CL.LEDGER).write_text(json.dumps(doc), encoding="utf-8")
            ok, msg = CL.check(d)
            self.assertTrue(ok, msg)
            got = re.search(r"(\d+) open, (\d+) of them with no task yet", msg)
            assert got
            return int(got[1]), int(got[2])
        doc = load()
        before = counts(doc)
        doc["languages"].append({"name": "Zig", "state": "open", "task": "no task yet"})
        self.assertEqual(counts(doc), (before[0] + 1, before[1] + 1))
        self.one(planted("languages", "Java", state="open", reason="needs-credentials"), "neither a task nor the words")

    def test_a_cell_saying_evidence_without_a_recorded_run_fails(self):
        bad = planted("languages", "Java", state="evidence", task="XC-71")
        self.assertTrue(any("says 'evidence' and names no recorded run" in b for b in bad), bad)
        self.one(planted("languages", "Java", state="evidence", evidence="evidence/no-such-run"), "has no SHA256SUMS")
        self.one(planted("languages", "Java", state="open", task="XC-71", evidence="evidence/devnet"),
                 "names a recorded run and says 'open'")

    def test_every_cell_of_the_tree_is_in_one_of_the_three_states(self):
        doc = load()
        self.assertEqual(doc["states"], CL.MEANS)
        for kind in CL.KINDS:
            for row in doc[kind]:
                self.assertIn(row["state"], CL.STATES, row["name"])
                self.assertEqual(row, CL.written(kind, row, CL.catalogue(ROOT)), f"{row['name']}: run --write")
            # what XC-51 runs stays private by its own text, so it can't bring a recorded run to any cell
            self.assertNotIn("XC-51", [row.get("task") for row in doc[kind]])
        page = Path(ROOT, "docs", "COVERAGE.md").read_text(encoding="utf-8")
        for state in CL.STATES:
            self.assertIn(f"\n- `{state}`: ", page)


class Shipped(unittest.TestCase):
    def cell(self, kind: str, name: str, *checks: str) -> None:
        row = next(r for r in load()[kind] if r["name"] == name)
        self.assertEqual(row["state"], "checks, no run on record", row)
        self.assertLessEqual(set(checks), set(row["checks"]), row)

    def test_upto_and_batch_settlement_name_their_checks(self):
        self.cell("schemes", "upto", "U1", "U2", "U3", "U4")
        self.cell("schemes", "batch-settlement", "B1", "B2", "B3", "B4")

    def test_the_mcp_and_a2a_transports_name_their_checks(self):
        self.cell("transports", "mcp", "X1", "X2")
        self.cell("transports", "a2a", "G1")

    def test_each_extension_with_checks_names_them(self):
        self.cell("extensions", "bazaar", "D1")
        self.cell("extensions", "sign-in-with-x", "W1", "W2", "W3")
        self.cell("extensions", "payment-identifier", "R12", "R13", "R14")
        for name in ("eip2612-gas-sponsoring", "erc20-approval-gas-sponsoring"):
            row = next(r for r in load()["extensions"] if r["name"] == name)
            self.assertEqual((row["state"], row["task"]), ("open", "no task yet"), "no check of the catalogue names it")


if __name__ == "__main__":
    unittest.main()
