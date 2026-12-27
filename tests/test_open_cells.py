"""XC-391: the open cells of the coverage in one list, and a roadmap that calls nothing future that has shipped."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_coverage  # noqa: E402
import open_cells  # noqa: E402

CAT = open_cells.catalogue(str(ROOT))
LEDGER = json.loads((ROOT / open_cells.LEDGER).read_text(encoding="utf-8"))


def roadmap(line: str, heading: str = "## Later: breadth") -> list[str]:
    return open_cells.shipped(f"# Roadmap\n\n{heading}\n\n{line}\n\n## Scope\n\nThe `upto` scheme and MCP are in scope.\n", CAT)


def made(cat: dict[str, dict[str, Any]] | None = None, runs: dict[str, str] | None = None,
         ledger: dict[str, Any] | None = None, reasons: dict[str, str] | None = None) -> dict[str, Any]:
    return open_cells.registry(cat or CAT, ledger or LEDGER, {**build_coverage.RUNS, **(runs or {})}, build_coverage.ROUTES,
                               open_cells.REASONS if reasons is None else reasons)


def names(reg: dict[str, Any]) -> list[str]:
    return [c["name"] for c in reg["open"]]


class Roadmap(unittest.TestCase):
    def one(self, line: str, *parts: str, heading: str = "## Later: breadth") -> None:
        found = roadmap(line, heading)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("docs/ROADMAP.md:5: "), found[0])
        for part in parts:
            self.assertIn(part, found[0])

    def test_a_later_line_naming_a_family_that_shipped_fails(self) -> None:
        self.one("- **Settlement preemption** for Permit2.", "R21")
        self.one("- Settlement pre-emption.", "R21", heading="### Planned for next year")
        self.one("- The W checks for sites.", "W1, W2, W3")
        self.one("- A client that resumes (C4).", "check C4")
        self.assertEqual(roadmap("- Settlement preemption.", "## Built beyond this plan"), [], "a heading about built work")

    def test_a_later_line_naming_a_scheme_with_checks_fails(self) -> None:
        self.one("- The `upto` scheme.", "upto", "U1, U2, U3, U4")
        self.one("- More work, and then on the next\n  line the batch-settlement scheme.", "batch-settlement", "B1, B2, B3, B4")

    def test_a_later_line_naming_a_transport_with_checks_fails(self) -> None:
        self.one("- **The MCP transport**: a read-only check.", "mcp", "X1, X2")
        self.one("| A2A | next year |", "a2a", "G1", heading="## Future work")

    def test_a_later_line_naming_an_extension_with_checks_fails(self) -> None:
        self.one("- SIWX normative checks.", "sign-in-with-x", "W1, W2, W3")
        self.one("- A Bazaar check.", "bazaar", "D1")

    def test_a_later_line_naming_nothing_that_shipped_passes(self) -> None:
        self.assertEqual(roadmap("- The `auth-capture` scheme.\n- EIP-2612 gas sponsoring.\n- More chains."), [])
        self.assertEqual(open_cells.shipped((ROOT / open_cells.ROADMAP).read_text(encoding="utf-8"), CAT), [])


class Cells(unittest.TestCase):
    def test_every_check_states_how_it_can_be_run(self) -> None:
        ways = {c["id"]: c["ways"] for c in made()["checks"]}
        self.assertEqual(set(ways), set(CAT))
        self.assertEqual({i for i, w in ways.items() if not w}, set(), "each can be run by whoever uses the suite")
        self.assertEqual(ways["F16"], ["python_cli"], "since `x402conf facilitator` (XC-457)")
        self.assertEqual(ways["P1"], ["python_cli", "typescript_cli", "action", "hosted", "library"])
        self.assertEqual(ways["S5"], ["python_cli"])
        self.assertEqual(ways["R14"], ["typescript_cli", "action"])
        self.assertEqual(ways["X1"], ["typescript_cli", "library"])
        for i, w in ways.items():
            self.assertEqual("hosted" in w, bool(build_coverage.ROUTES[i]["hosted"]), i)
            self.assertEqual(w == ["library"], build_coverage.RUNS[i].startswith("library only"), i)

    def test_a_check_only_a_library_call_reaches_is_an_open_cell(self) -> None:
        reg = made()
        self.assertEqual({c["name"] for c in reg["open"] if c["open"] == "only a library call reaches it"},
                         {i for i in CAT if build_coverage.RUNS[i].startswith("library only")})
        self.assertIn("R33", names(reg))
        self.assertNotIn("D1", names(reg), "the hosted full run grades it where the site gave its permission")
        closed = made(runs={"R33": "`x402conf-svm probe --refused`, and `probeRefusedOrder` from `x402-conformance-svm`"})
        self.assertNotIn("R33", names(closed))
        self.assertEqual(closed["count"], reg["count"] - 1)

    def test_the_nine_client_checks_have_a_command_path(self) -> None:
        nine = set("C1 C2 C3 C5 C6 C7 C8 C10 C11 C12 C13 C15 C16 C17 C18 C19 C21 C22 C23 C24 C25 C26 C27".split())
        cli = (ROOT / "ts" / "src" / "cli.ts").read_text(encoding="utf-8")
        listed = re.search(r'^  client: "([^"]+)",$', cli, re.M)   # what --list-checks prints for the client command
        assert listed is not None
        # the command's list is what the page says that it runs; the buyer of a paid tool (--mcp) is a program of its own
        runs = {i: way for i, way in build_coverage.RUNS.items() if "`x402conf-svm client" in way}
        self.assertEqual(set(listed.group(1).split()), set(runs))
        of_a_tool = {i for i, way in runs.items() if "`x402conf-svm client --mcp`" in way}
        self.assertEqual(set(runs) - of_a_tool, nine | {"C4", "C14"}, "the two that start the command again")
        said = (ROOT / "ts" / "src" / "route-checks.ts").read_text(encoding="utf-8")
        needs = dict(re.findall(r'^  (\w+): "(--[^"]*)', said, re.M))
        self.assertEqual({i for i in runs if needs.get(i, "").startswith("--mcp")}, of_a_tool, "--list-checks names it")
        reg = made()
        self.assertEqual({c["id"] for c in reg["checks"] if c["id"] in nine and "typescript_cli" in c["ways"]}, nine)
        self.assertEqual(set(names(reg)) & (nine | of_a_tool), set())
        self.assertEqual({"C4", "C14"} & set(names(reg)), set(), "a client can be given to them")

    def test_the_twenty_one_server_side_checks_have_a_command_path(self) -> None:
        ids = set("B1 B2 B3 B4 D1 G1 R11g R13 R15 R19 R21 R22 R25 R29 R31 U1 U2 U3 U4 R55 W1 W2 W3 X2 X3 X4 R11h R42".split())
        reg = made()
        self.assertEqual({c["id"] for c in reg["checks"] if c["id"] in ids and "typescript_cli" in c["ways"]}, ids)
        self.assertEqual(set(names(reg)) & ids, set())
        self.assertNotIn("F16", names(reg), "a payment service is asked for it by `x402conf facilitator`")

    def test_a_ledger_entry_without_a_check_is_an_open_cell(self) -> None:
        reg = made()
        listed = [(e["kind"], e["name"]) for e in reg["ledger"]]
        self.assertEqual(listed, [(k, e["name"]) for many, k in open_cells.KINDS.items() for e in LEDGER[many]])
        self.assertEqual([c["name"] for c in reg["open"] if c["kind"] != "check"],
                         ["eip2612-gas-sponsoring", "erc20-approval-gas-sponsoring"])
        new = made(ledger={**LEDGER, "schemes": [*LEDGER["schemes"], {"name": "brand-new", "task": "XC-1"}]})
        self.assertIn("brand-new", names(new), "an entry the script has no rule for shows as open, not as covered")
        without = {i: e for i, e in CAT.items() if not i.startswith("B")}
        self.assertIn("batch-settlement", names(made(cat=without)))

    def test_a_cell_with_a_written_reason_shows_the_reason(self) -> None:
        reg = made(reasons={"R33": "a reason of this test"})
        self.assertEqual({c["name"]: c["reason"] for c in reg["open"]}["R33"], "a reason of this test")
        self.assertIn("| R33 | check | only a library call reaches it | a reason of this test |", open_cells.section(reg))
        with mock.patch.dict(build_coverage.RUNS, {"F16": "`python3 -m unittest tests.test_offline.F16`"}):
            self.assertIn("| F16 | check | nothing a user can run reaches it | no reason written |",
                          open_cells.section(made(reasons={})))
        with self.assertRaises(SystemExit) as end:
            made(reasons={"P1": "not open at all"})
        self.assertIn("P1", str(end.exception))

    def test_a_cell_with_a_written_reason_stays_in_the_count(self) -> None:
        bare, reasoned = made(reasons={}), made(reasons={i: "why" for i in names(made())})
        self.assertEqual(reasoned["count"], bare["count"])
        self.assertEqual(names(reasoned), names(bare))
        self.assertEqual(reasoned["count"], len(reasoned["open"]))


class Count(unittest.TestCase):
    def test_the_readme_states_the_number_of_open_cells(self) -> None:
        count = json.loads((ROOT / open_cells.OUT).read_text(encoding="utf-8"))["count"]
        self.assertEqual(count, made()["count"])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        line = next(x for x in readme.splitlines() if x.startswith("The catalogue has "))
        self.assertTrue(line.startswith(f"The catalogue has {len(CAT)} checks in "))
        self.assertIn(f"; {count} cells of the coverage are open ([the list](", line)
        self.assertIsNotNone(re.search(r"^## Open cells$", (ROOT / open_cells.PAGE).read_text(encoding="utf-8"), re.M))


if __name__ == "__main__":
    unittest.main()
