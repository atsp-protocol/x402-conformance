"""XC-362: the page of the load runs is its records and nothing else, and it says what was not measured."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import interdeps as I  # noqa: E402
import load_page as L  # noqa: E402

RUN = Path("evidence/agent-load/live-20261222T113244Z.json")


class LoadPage(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="x402-load-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        shutil.copytree(ROOT / "evidence/agent-load", self.root / "evidence/agent-load")
        (self.root / "docs").mkdir()
        shutil.copy(ROOT / L.PAGE, self.root / L.PAGE)

    def page(self, old: str = "", new: str = "") -> str:
        text = (self.root / L.PAGE).read_text(encoding="utf-8")
        if old:
            self.assertEqual(text.count(old), 1, old)
            (self.root / L.PAGE).write_text(text.replace(old, new), encoding="utf-8")
        return text

    def test_every_record_is_a_row_and_every_row_a_record(self) -> None:
        self.assertEqual(L.problems(ROOT), [])
        found = [p.as_posix() for p in L.records(ROOT)]
        self.assertEqual(found, sorted(found, key=lambda p: p.rsplit("/", 1)[1]))
        self.assertEqual((ROOT / L.PAGE).read_text(encoding="utf-8").count("](../evidence/"), len(found))
        # a record of the coming harness: what it doesn't say is "not recorded", and it needs its row
        later = self.root / "evidence/load/uncached-250-20270103T100000Z.json"
        later.parent.mkdir()
        d = {"schema": "x402-conformance.load/1", "clients": 250, "mode": "uncached", "requests": 1250}
        later.write_text(json.dumps(d))
        self.assertEqual(L.problems(self.root), [f"{later.relative_to(self.root)} has no row"])
        self.assertEqual(L.main(["--root", str(self.root)]), 0)
        line = next(x for x in self.page().splitlines() if "uncached-250" in x)
        self.assertEqual([c.strip() for c in line.strip("|").split("|")][:7],
                         ["2027-01-03", "250", "uncached", "not recorded", "1,250", "not recorded of 250", "not recorded"])
        later.unlink()
        gone = later.relative_to(self.root)
        self.assertEqual(L.problems(self.root), [f"a row names {gone}, which is no record here"])

    def test_a_number_that_differs_from_its_record_fails(self) -> None:
        for shown, other, name in (("| 208.2 |", "| 20.8 |", "p50 ms"), ("| 100 of 100 |", "| 99 of 100 |", "completed"),
                                   ("| 159 |", "| 77 |", "from the cache"),
                                   ("| `a4c0e4ff` |", "| `f9401e91` |", "what the hosts ran")):
            self.page(shown, other)
            a, b = other.strip("| "), shown.strip("| ")
            self.assertEqual(L.problems(self.root), [f"{RUN}: {name} is {a} on the page and {b} in the record"])
            self.assertEqual(L.main(["--check", "--root", str(self.root)]), 1)
            self.page(other, shown)
        self.assertEqual(L.main(["--check", "--root", str(self.root)]), 0)

    def test_the_run_of_22_december_2026_is_on_the_page(self) -> None:
        d = json.loads((ROOT / RUN).read_text(encoding="utf-8"))
        self.assertEqual((d["agents"], d["requests"], d["completed"], d["latency_ms"]["p99"]), (100, 500, 100, 1000.7))
        line = next(x for x in self.page().splitlines() if RUN.name in x)
        self.assertEqual([c.strip() for c in line.strip("|").split("|")][:14],
                         ["2026-12-22", "100", "allowed", "the Range", "500", "100 of 100", "208.2", "637.2", "1,000.7",
                          "0%", "0%", "159", "80.3", "`a4c0e4ff`"])

    def test_the_docs_gate_fails_on_a_stale_page(self) -> None:
        self.assertIn(("tools/load_page.py", ("--check",), ()), I.GENERATORS)
        self.page("| 80.3 |", "| 8.3 |")
        r = subprocess.run([sys.executable, str(ROOT / "tools/load_page.py"), "--check", "--root", str(self.root)],
                           capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("seconds is 8.3 on the page and 80.3 in the record", r.stdout)

    def test_the_readme_and_the_architecture_table_link_the_page(self) -> None:
        readme, table = (ROOT / "README.md").read_text("utf-8"), (ROOT / "docs/ARCHITECTURE.md").read_text("utf-8")
        self.assertIn("https://github.com/atsp-protocol/x402-conformance/blob/main/docs/LOAD.md", readme)
        rows = [x for x in table.splitlines() if x.startswith("| `tools/load_page.py` |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("[LOAD.md](LOAD.md)", rows[0])

    def test_the_page_says_what_was_not_measured_and_promises_nothing_for_other_traffic(self) -> None:
        text = " ".join(self.page().split())
        before = text[:text.index("| day (UTC) |")]
        for said in ("**What was not measured.** No throughput", "slow, dead or hostile",
                     "how long a full run waits for its turn", "how long a new container takes to start",
                     "what the service costs", "how it recovers when a container dies",
                     "They say nothing about your traffic", "they are no service level"):
            self.assertIn(said, before)


if __name__ == "__main__":
    unittest.main()
