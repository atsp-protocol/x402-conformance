"""XC-330: every check in agent/catalog.json is walked on the route the catalogue names. The walk itself runs in
tools/catalog_walk.py (XC-330-AC01); here its rules are shown to fail, on facts built from the real catalogue."""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import json
import re
import socket
import subprocess
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("catalog_walk", ROOT / "tools" / "catalog_walk.py")
walk = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(walk)  # type: ignore[union-attr]


RECORD = ROOT / "evidence" / "catalog-walk"


def facts_of(catalog: dict[str, Any]) -> dict[str, Any]:
    """What the recorded walk saw. What each command said is the record's own, from real runs, never built from the labels;
    the proofs are taken as passed, and the functions a check's own tests call are read from ts/test, as the walk does."""
    record = json.loads((RECORD / f"{catalog['suite_version']}.json").read_text("utf-8"))
    f: dict[str, Any] = {"proved": {}, "doubles": {}, "exported": set(),
                         "commands": {c: (set(v["passed"]), set(v["failed"])) for c, v in record["commands"].items()},
                         "ts_tests": {p.name: p.read_text("utf-8") for p in (ROOT / "ts" / "test").glob("*.ts")}}
    for c in catalog["checks"]:
        for ref in c["controls"] + c["faulty_builds"]:
            kind, _, name = ref.partition(":")
            if kind in ("fault", "guard"):
                f["doubles"].setdefault(name, set()).add(c["id"])
            else:
                f["proved"][ref] = True
        f["exported"] |= set(walk.label_parts(c["where_it_runs"])["functions"])
    return f


class Ports(unittest.TestCase):
    def test_the_commands_take_no_port_that_a_test_file_beside_them_may_take(self) -> None:
        text = (ROOT / "ts/test/ports.ts").read_text(encoding="utf-8")
        found = re.search(r"PORT_BASE = (\d+), PORT_WINDOW = (\d+), PORT_WINDOWS = (\d+)", text)
        assert found
        base, window, windows = map(int, found.groups())
        self.assertEqual(set(walk.PORT_RANGE) & set(range(base, base + window * windows)), set())
        self.assertLess(max(walk.PORT_RANGE), 32768, "from there on Linux numbers its own sockets")
        self.assertIn(walk.free_port(), walk.PORT_RANGE)


class TooLong(unittest.TestCase):
    def test_a_command_that_takes_too_long_is_named_with_its_reason_first(self) -> None:
        late = subprocess.TimeoutExpired(["node", "x"], 150)
        with mock.patch.object(walk.subprocess, "run", side_effect=late), self.assertRaises(SystemExit) as ended:
            walk.command(["x402conf-svm", "client", "--start", "node client.js C7"])
        self.assertEqual(str(ended.exception),
                         "catalog_walk: took longer than 150 s: x402conf-svm client --start node client.js C7")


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
                           ("R31", "`x402conf-svm probe`"),                                    # it never grades R31
                           ("R12", "`x402conf-svm probe`"),
                           ("R20a", "`x402conf-svm probe`"),                                   # the flag is part of the route
                           ("F16", "`x402conf offline`"),
                           ("F10", "library only: `probeAbort`"),                              # proved in Python: no such call
                           ("S0", "library only: `runConformance`"),
                           ("F1", "`x402conf devnet`"),                                        # a testnet route alone
                           # another check's function, which no test file of R12 calls
                           ("R12", "library only: `probeAbort` from `x402-conformance-svm`"),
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
        ok, bad = self.facts["commands"]["x402conf offline"]
        for said in ((ok - {"F2"}, bad), (ok, bad - {"F2"})):
            found = self.problems(commands={**self.facts["commands"], "x402conf offline": said})
            self.assertTrue(any(p.startswith("F2: `x402conf offline` gave no") for p in found), found)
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
        path = RECORD / f"{self.catalog['suite_version']}.json"
        record = json.loads(path.read_text("utf-8"))
        self.assertEqual(walk.record_problems(record, self.catalog), [])
        self.assertEqual((record["schema"], record["suite_version"]),
                         ("x402-conformance.catalog-walk/1", self.catalog["suite_version"]))
        self.assertEqual(record["counts"], {"catalogue": len(self.catalog["checks"]),
                                            "ran": sum(r["result"] == "ran" for r in record["checks"]),
                                            "not_run": sum(r["result"] == "not_run" for r in record["checks"])})

    def test_a_started_server_never_gets_a_port_the_system_could_hand_to_the_double(self) -> None:
        with socket.socket() as held:
            first = walk.free_port()
            for taken in range(first + 1, first + 15):   # hold the next one that can be held: it must be passed over
                with contextlib.suppress(OSError):
                    held.bind(("127.0.0.1", taken))
                    break
            ports = [first, *(walk.free_port() for _ in range(20))]
        self.assertEqual(len(set(ports)), 21)
        self.assertNotIn(taken, ports)
        self.assertLess(max(ports), 32768)


if __name__ == "__main__":
    unittest.main()
