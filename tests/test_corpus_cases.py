"""XC-388: the rule every corpus case meets, the replay of every case, and the counts on the front pages."""
from __future__ import annotations

import copy
import datetime
import json
import shutil
import subprocess
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import corpus_admit as A  # noqa: E402
import corpus_build as B  # noqa: E402


def build_ts() -> None:
    """The TypeScript builds are replayed too: built when they are missing. A missing tool fails, never skips."""
    if any((ROOT / "ts/dist/test").glob("*.test.js")):
        return
    npm = shutil.which("npm")
    if not npm:
        raise AssertionError("npm is needed for this test: a missing tool fails, never skips")
    for argv in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
        subprocess.run([npm, *argv], cwd=ROOT / "ts", check=True, capture_output=True, timeout=600)


class Admit(unittest.TestCase):
    def setUp(self) -> None:
        self.good = json.loads((ROOT / B.OWN / "F3.json").read_text(encoding="utf-8"))
        self.assertEqual(A.problems(self.good), [])

    def refused(self, says: str, change: Any) -> None:
        """The case with one change is refused, and for that reason alone."""
        case = copy.deepcopy(self.good)
        change(case)
        found = A.problems(case)
        self.assertEqual(len(found), 1, found)
        self.assertIn(says, found[0])

    def seen(self, text: str) -> Any:
        return lambda case: case["results"][0].update(detail={"body": text})

    def test_a_case_naming_no_known_check_is_refused(self) -> None:
        def unknown(case: dict[str, Any]) -> None:
            case["failed_ids"] = case["regression"]["expect_failed"] = ["Z99"]

        self.refused("there is no check Z99", unknown)
        self.refused("expects a check to fail that the case doesn't name", lambda c: c.update(failed_ids=["F4"]))
        self.refused("nothing in it shows that the suite catches it", lambda c: c.pop("regression"))

    def test_a_case_without_a_source_is_refused(self) -> None:
        self.refused("it names no source", lambda c: c.pop("source"))

    def test_a_shared_case_without_the_date_of_the_owners_yes_is_refused(self) -> None:
        self.refused("no day of the owner's yes", lambda c: c.update(source="shared by its owner"))
        for day in ("2026-13-40", "soon"):
            found = A.problems({**self.good, "source": "shared by its owner", "owner_yes": day})
            self.assertTrue(found, day)
        late = (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=2)).isoformat()
        self.refused("has not come yet", lambda c: c.update(source="shared by its owner", owner_yes=late))
        self.refused("of another source than its own", lambda c: c.update(owner_yes="2026-12-01"))

    def test_a_case_holding_a_foreign_host_is_refused(self) -> None:
        self.refused("names the host pay.shop-of-somebody.com", self.seen("it called https://pay.shop-of-somebody.com/settle"))
        self.refused("names the host shop-of-somebody.io", self.seen("no answer from shop-of-somebody.io today"))
        self.refused("names the host 8.8.8.8", self.seen("connect to 8.8.8.8:443 refused"))
        self.refused("links https://github.com/somebody/else", lambda c: c["regression"].update(
            issue="https://github.com/somebody/else/issues/1"))
        # ours: loopback, the names and addresses kept for examples, and the Range
        hosts = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))
        for text in ("http://127.0.0.1:4020/paid", "http://localhost:1/x", "https://shop.example/paid",
                     "https://api.example.com/x", "203.0.113.7", hosts["range_base"] + "/range/P1"):
            case = copy.deepcopy(self.good)
            self.seen(text)(case)
            self.assertEqual(A.problems(case), [], text)

    def test_a_case_of_each_source_is_admitted(self) -> None:
        self.assertEqual(self.good["source"], "own faulty build")
        for more in ({"source": "public issue", "source_url": "https://github.com/somebody/else/issues/1"},
                     {"source": "shared by its owner", "owner_yes": "2026-12-01"}):
            self.assertEqual(A.problems({**self.good, **more}), [], more)
        # every case there is, old and new, and each says where it comes from
        cases = B.all_cases()
        self.assertGreater(len(cases), 100)
        for name, case in cases.items():
            self.assertEqual(A.problems(case), [], name)

    def test_a_case_the_schema_refuses_is_refused(self) -> None:
        self.refused("the schema refuses it", lambda c: c.update(schema="x402-conformance.case/9"))
        self.refused("the schema refuses it", lambda c: c.update(source="a friend"))
        for whole in ([], "text", None):
            self.assertTrue(A.problems(whole))

    def test_a_public_issue_case_without_its_link_is_refused(self) -> None:
        self.refused("has no link to it", lambda c: c.update(source="public issue"))

    def test_a_case_holding_a_foreign_address_is_refused(self) -> None:
        evm, solana = "0x" + "ab" * 20, "9xQeWvG816bUx9EP" + "jHmaT23yvVM2ZWbrrpZb9PusVFin"
        self.refused("holds the address 0xabab", self.seen(f"paid to {evm}"))
        self.refused("holds the address 9xQeWvG8", self.seen(f"paid to {solana}"))

    def test_a_case_holding_a_key_is_refused(self) -> None:
        # built from parts, so that no scan of this repository meets a key's own form
        for key in ("-----BEGIN " + "PRIVATE KEY-----", "0x" + "c" * 64, "ghp" + "_" + "a" * 30,
                    "eyJ" + "a" * 20 + "." + "b" * 20 + ".c"):
            self.refused("holds a key or a signature", self.seen(f"it said {key} and stopped"))


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        build_ts()
        cls.cases = B.all_cases()

    def test_every_case_still_fails_the_check_it_names(self) -> None:
        self.assertEqual(B.replay(self.cases, "faulty"), [])

    def test_a_case_the_check_no_longer_fails_is_reported_by_name(self) -> None:
        def planted(name: str, faulty: str) -> dict[str, Any]:
            case = copy.deepcopy(self.cases[name])
            case["regression"]["faulty"] = faulty
            return {name: case}

        # a build that is right in the place of the faulty one: a double, a Python test and a TypeScript test
        for name, right in (("own/F3.json", "reference"), ("own/P2.json", self.cases["own/P2.json"]["regression"]["control"]),
                            ("own/C2.json", self.cases["own/C2.json"]["regression"]["control"])):
            found = B.replay(planted(name, right), "faulty")
            self.assertEqual(len(found), 1, found)
            self.assertTrue(found[0].startswith(f"{name}: {name[4:-5]} no longer fails on"), found)
        for name, gone in (("own/F3.json", "fault:nothing_of_that_name"), ("own/C2.json", "ts:no test has this title")):
            found = B.replay(planted(name, gone), "faulty")
            self.assertEqual(len(found), 1, found)
            self.assertTrue(found[0].startswith(f"{name}: "), found)

    def test_a_failure_that_another_case_saw_does_not_stand_for_this_one(self) -> None:
        """Two cases of one check in one test file: the tests of a file run together, and each case looks at its own."""
        for mine, other in (("own/R14.json", "2026-10-22-R14-x402-core.json"), ("own/R20.json", "2026-10-23-R20-express.json")):
            case = copy.deepcopy(self.cases[mine])
            case["regression"]["faulty"] = case["regression"]["control"]
            found = B.replay({mine: case, other: self.cases[other]}, "faulty")
            self.assertEqual(len(found), 1, found)
            self.assertTrue(found[0].startswith(f"{mine}: {mine[4:-5]} no longer fails on"), found)

    def test_files_that_run_side_by_side_answer_for_themselves_alone(self) -> None:
        """No file is run here: each answers late or early, one says no, and the replay names that one's cases."""
        node = {n: c for n, c in self.cases.items() if c["regression"]["control"].startswith("ts:")}
        titles = {n: c["regression"]["control"][3:] for n, c in node.items()}
        red = B.ts_file(titles["own/C2.json"])
        now, most, lock, asked = 0, 0, threading.Lock(), []

        def answers(file: str, wanted: list[str]) -> tuple[set[str], list[Any], str]:
            nonlocal now, most
            with lock:
                now, most = now + 1, max(most, now + 1)
                asked.append(file)
                late = len(asked) % 3
            time.sleep(0.01 * late)
            with lock:
                now -= 1
            return (set() if file == red else set(wanted)), [], f"the output of {file}"

        with unittest.mock.patch.object(B, "run_ts", answers):
            found = B.replay(node, "control")
        mine = sorted(n for n, t in titles.items() if B.ts_file(t) == red)
        self.assertEqual(sorted(x.split(":")[0] for x in found), mine)
        self.assertTrue(all(x.endswith(f"the output of {red}") for x in found), found)
        self.assertEqual(len(asked), len(set(asked)), "each file once")
        self.assertEqual(set(asked), {B.ts_file(t) for t in titles.values()}, "and none left out")
        self.assertEqual(most, B.SIDE_BY_SIDE)

    def test_the_passing_control_of_each_named_check_still_passes(self) -> None:
        self.assertEqual(B.replay(self.cases, "control"), [])


class Count(unittest.TestCase):
    def of(self, rel: str) -> None:
        cases = B.all_cases()
        own = sum(c["source"] == "own faulty build" for c in cases.values())
        text = (ROOT / rel).read_text(encoding="utf-8")
        said = text[text.index(B.BEGIN) + len(B.BEGIN):text.index(B.END)]
        self.assertEqual(said, f"The corpus holds {len(cases)} recorded failures, each run again by CI: {own} from faulty "
                               f"builds of my own, {len(cases) - own} from other people's stacks.")
        self.assertEqual(B.pages()[rel], text, "what the tool writes")

    def test_the_readme_count_is_the_number_of_cases(self) -> None:
        self.of("README.md")
        self.assertNotEqual(B.sentence(5, 1), B.sentence(6, 0), "the two kinds are never one number")

    def test_the_site_count_is_the_number_of_cases(self) -> None:
        self.of("docs/site/index.html")


if __name__ == "__main__":
    unittest.main()
