"""XC-335: --list-checks, a command's own JSON and agent/catalog.json name the same checks. What a command grades is the
recorded walk's, from real runs (evidence/catalog-walk, written by tools/catalog_walk.py)."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import unittest
from pathlib import Path
from typing import Any

from x402conf import cli

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("catalog_walk", ROOT / "tools" / "catalog_walk.py")
walk = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(walk)  # type: ignore[union-attr]


class ListedChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = json.loads((ROOT / "agent" / "catalog.json").read_text("utf-8"))
        record = ROOT / "evidence" / "catalog-walk" / f"{self.catalog['suite_version']}.json"
        self.record = json.loads(record.read_text("utf-8"))
        # as the tree has them now: the Python list from the CLI itself, the TypeScript one from the table it reads
        self.listed = {f"x402conf {m}": [c["id"] for c in json.loads(cli.list_checks(m))["checks"]] for m in cli.RUNS}
        self.listed |= {f"x402conf-svm {m}": ids.split() for m, ids in re.findall(r'^  (\w+): "([^"]*)"', walk.ts_runs(), re.M)}

    def problems(self, listed: dict[str, list[str]] | None = None, catalog: dict[str, Any] | None = None) -> list[str]:
        return walk.list_problems(catalog or self.catalog, self.record["commands"], listed or self.listed)

    def test_every_subcommand_lists_exactly_the_checks_its_own_run_grades(self) -> None:
        self.assertEqual({c: sorted(ids) for c, ids in self.listed.items()}, self.record["listed"])
        self.assertEqual({c.split(" --")[0] for c in self.record["commands"]} - set(self.listed), set())
        self.assertEqual([p for p in self.problems() if "list" in p], [])
        silent = {c for c, ids in self.listed.items() if not ids}
        self.assertEqual(silent, {"x402conf report", "x402conf pr-comment", "x402conf parity", "x402conf ci-file"},
                         "these four run no check")

    def test_the_catalogue_names_exactly_the_routes_that_grade_a_check(self) -> None:
        self.assertEqual(self.problems(), [])
        full = next(c for c in self.catalog["checks"] if c["id"] == "R12")
        self.assertIn("`x402conf-svm probe --full`", full["where_it_runs"])
        for cid, old, new, words in (("R12", "`x402conf-svm probe --full`", "`x402conf-svm probe`", "does not name that route"),
                                     ("P3", "`x402conf-svm mcp`", "MCP", "does not name that route"),
                                     ("P10", "`x402conf resource --well-known`", "`x402conf resource --other`",
                                      "was not walked")):
            planted = copy.deepcopy(self.catalog)
            c = next(c for c in planted["checks"] if c["id"] == cid)
            self.assertIn(old, c["where_it_runs"])
            c["where_it_runs"] = c["where_it_runs"].replace(old, new)
            found = self.problems(catalog=planted)
            self.assertTrue(any(p.startswith(f"{cid}: ") and words in p for p in found), found)

    def test_a_planted_and_a_missing_id_fail(self) -> None:
        for command, extra, gone in (("x402conf offline", "F16", "F1"), ("x402conf-svm probe", "R33", "R30"),
                                     ("x402conf devnet", "F7", "F6")):
            ids = self.listed[command]
            self.assertEqual(self.problems({**self.listed, command: [*ids, extra]}),
                             [f"{extra}: `{command}` lists it and never grades it"])
            self.assertEqual(self.problems({**self.listed, command: [i for i in ids if i != gone]}),
                             [f"{gone}: `{command}` grades it and does not list it"])


if __name__ == "__main__":
    unittest.main()
