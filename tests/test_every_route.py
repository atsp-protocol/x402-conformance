"""XC-330: every check in agent/catalog.json is walked on the route the catalogue names. The walk itself runs in
tools/catalog_walk.py (XC-330-AC01); here its rules are shown to fail, on facts built from the real catalogue."""

from __future__ import annotations

import copy
import importlib.util
import json
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("catalog_walk", ROOT / "tools" / "catalog_walk.py")
walk = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(walk)  # type: ignore[union-attr]


def facts_of(catalog: dict[str, Any]) -> dict[str, Any]:
    """What a complete walk of this catalogue sees, without running it: every proof passed, every command lists what the
    catalogue gives it. The functions a check's own tests call are read from ts/test, as the walk does."""
    f: dict[str, Any] = {"proved": {}, "listed": {}, "doubles": {}, "exported": set(), "results": {}, "python_graded": set(),
                         "ts_tests": {p.name: p.read_text("utf-8") for p in (ROOT / "ts" / "test").glob("*.ts")}}
    for c in catalog["checks"]:
        for ref in c["controls"] + c["faulty_builds"]:
            kind, _, name = ref.partition(":")
            if kind in ("fault", "guard"):
                f["doubles"].setdefault(name, set()).add(c["id"])
            else:
                f["proved"][ref] = True
        parts = walk.label_parts(c["where_it_runs"])
        for command in parts["commands"]:
            f["listed"].setdefault(" ".join(command.split()[:2]), set()).add(c["id"])
        f["exported"] |= set(parts["functions"])
        f["results"][c["id"]] = (True, True)
    return f


class EveryRoute(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = json.loads((ROOT / "agent" / "catalog.json").read_text("utf-8"))
        self.facts = facts_of(self.catalog)

    def check(self, catalog: dict[str, Any], cid: str) -> dict[str, Any]:
        return next(c for c in catalog["checks"] if c["id"] == cid)

    def problems(self, catalog: dict[str, Any] | None = None, **facts: Any) -> list[str]:
        return walk.walk(catalog or self.catalog, {**self.facts, **facts})["problems"]

    def test_a_planted_wrong_route_label_fails_the_walk(self) -> None:
        self.assertEqual(self.problems(), [])
        for cid, label in (("P1", "`x402conf live`"),                                          # another command
                           ("R12", "library only: `probeHead` from `x402-conformance-svm`"),   # another check's function
                           ("R12", "library only: `probeNothing` from `x402-conformance-svm`"),
                           ("F16", "`python3 -m unittest tests.test_live`"),
                           ("C4", "`node --test` on `ts/test/probe.test.ts`"),
                           ("S5", "somewhere in the suite")):
            with self.subTest(check=cid, label=label):
                planted = copy.deepcopy(self.catalog)
                self.check(planted, cid)["where_it_runs"] = label
                found = self.problems(planted)
                self.assertTrue(found and all(p.startswith(f"{cid}: ") for p in found), found)

    def test_a_check_with_no_result_fails_the_walk(self) -> None:
        # its proof did not run; its double passed it; the command gave no failing result; the record leaves it out
        self.assertTrue(any(p.startswith("C1: ") for p in self.problems(proved={
            **self.facts["proved"], self.check(self.catalog, "C1")["faulty_builds"][0]: False})))
        self.assertTrue(any(p.startswith("F2: ") for p in self.problems(doubles={})))
        unfailed = {**self.facts["results"], "F2": (True, False)}
        self.assertTrue(any(p.startswith("F2: ") for p in self.problems(results=unfailed)))
        record = walk.walk(self.catalog, self.facts)["record"]
        record["checks"] = [r for r in record["checks"] if r["id"] != "R7"]
        self.assertEqual(walk.record_problems(record, self.catalog), ["R7: no result"])

    def test_a_failed_or_skipped_test_never_counts_as_a_passed_one(self) -> None:
        ok, bad = walk.tap_names("ok 1 - R9 control, Solana devnet\n  not ok 2 - R9 catches it, Base Sepolia\n"
                                 "ok 3 - R9 catches it, Solana devnet\nok 4 - R8 control # SKIP no network\n"
                                 "ok 5 - R7 uses \\# in its name\n")
        self.assertEqual(ok, {"R9 control, Solana devnet", "R9 catches it, Solana devnet", "R7 uses # in its name"})
        self.assertEqual(bad, {"R9 catches it, Base Sepolia", "R8 control"})

    def test_a_not_run_without_an_allowed_reason_fails_the_walk(self) -> None:
        for reason in ("skipped", "too slow", " "):
            found = self.problems(not_run={"R12": reason})
            self.assertTrue(any(p.startswith("R12: not_run for a reason") for p in found), reason)
        allowed = self.problems(not_run={"R12": "needs a testnet payment: settles on Solana devnet"})
        self.assertEqual(allowed, [])

    def test_the_committed_record_covers_exactly_the_catalogues_checks(self) -> None:
        path = ROOT / "evidence" / "catalog-walk" / f"{self.catalog['suite_version']}.json"
        record = json.loads(path.read_text("utf-8"))
        self.assertEqual(walk.record_problems(record, self.catalog), [])
        self.assertEqual(record["suite_version"], self.catalog["suite_version"])
        self.assertEqual(record["counts"], {"catalogue": len(self.catalog["checks"]),
                                            "ran": sum(r["result"] == "ran" for r in record["checks"]),
                                            "not_run": sum(r["result"] == "not_run" for r in record["checks"])})


if __name__ == "__main__":
    unittest.main()
