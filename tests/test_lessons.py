"""XC-494: the page of our own faults. Its file is complete, names nobody else, and each entry's test is in the tree."""
from __future__ import annotations

import copy
import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import lessons  # noqa: E402

DATA: dict[str, Any] = json.loads((ROOT / lessons.DATA).read_text(encoding="utf-8"))
CLAIMED = set(json.loads((ROOT / "vv" / "claims.json").read_text(encoding="utf-8"))["done"])
IDS = lessons.catalogue(ROOT)
# What the first twelve are, by a word of each: the faults of 23 and 24 December 2026.
FIRST = {"L1": "duplicate_settlement", "L2": "look-up", "L3": "Six fix texts", "L4": "restart", "L5": "R18", "L6": "C11",
         "L7": "by chance", "L8": "POST", "L9": "schema", "L10": "deprecated", "L11": "Start here", "L12": "test file"}


def planted(**change: Any) -> list[str]:
    """The problems of the real file with one entry changed."""
    data = copy.deepcopy(DATA)
    data["entries"][0].update(change)
    return lessons.problems(ROOT, data, IDS, CLAIMED | {e["mend"]["task"] for e in DATA["entries"]})


class Page(unittest.TestCase):
    def test_the_page_is_made_from_the_file_and_a_stale_one_is_refused(self) -> None:
        page = (ROOT / lessons.PAGE).read_text(encoding="utf-8")
        self.assertEqual(page, lessons.page(DATA))
        other = copy.deepcopy(DATA)
        other["entries"][0]["lesson"] = "another sentence"
        self.assertNotEqual(page, lessons.page(other))


class Entries(unittest.TestCase):
    def test_every_entry_says_what_was_wrong_how_it_was_found_the_mend_and_the_test(self) -> None:
        self.assertEqual(planted(), [])
        for member in lessons.MEMBERS:
            self.assertTrue(planted(**{member: ""}), f"an entry without {member} is refused")
        self.assertTrue(planted(day="24 December"))
        self.assertTrue(planted(found={"how": "read", "kind": "luck"}))
        self.assertTrue(planted(steps="how to do it"), "an unknown member")

    def test_the_test_an_entry_names_is_there_and_its_mend_is_claimed(self) -> None:
        said = lessons.problems(ROOT, DATA, IDS, CLAIMED)
        self.assertEqual([p for p in said if "is not claimed" not in p], [], "a fault of the list, and no missing claim")
        self.assertEqual(said, [])
        first = DATA["entries"][0]["tests"][0]
        for test in ({**first, "name": "no such test"}, {**first, "file": "ts/test/none.test.ts"},
                     {**first, "file": "../x.py"}):
            self.assertTrue(planted(tests=[test]), test)
        self.assertTrue(any("not claimed" in p for p in lessons.problems(ROOT, DATA, IDS, set())))
        self.assertEqual(planted(mend={"state": "open", "task": "XC-99999"}), [], "an open fault names its task")

    def test_the_first_twelve_are_there_and_none_can_be_left_out(self) -> None:
        by = {e["id"]: e for e in DATA["entries"]}
        for at, word in FIRST.items():
            self.assertIn(word, json.dumps(by[at], ensure_ascii=False), at)
        for n in range(12):
            short = {**DATA, "entries": DATA["entries"][:n] + DATA["entries"][n + 1:]}
            self.assertTrue(any("without a gap" in p for p in lessons.problems(ROOT, short, IDS, CLAIMED)), n + 1)

    def test_an_entry_is_withdrawn_and_never_taken_away(self) -> None:
        self.assertEqual(planted(withdrawn="It was no fault: the text was right."), [])
        data = copy.deepcopy(DATA)
        data["entries"][2]["withdrawn"] = "It was no fault: the text was right."
        page = lessons.page(data)
        self.assertIn("**Withdrawn.** It was no fault", page)
        self.assertEqual(len(re.findall(r"^## L\d+:", page, re.M)), len(DATA["entries"]))


class Names(unittest.TestCase):
    def test_a_planted_name_host_advisory_or_private_check_is_refused(self) -> None:
        for words in ("It was seen at shop.example.dev.", "Reported by @somebody.", "The fault of somebody/their-shop.",
                      "See GHSA-aaaa-bbbb-cccc.", "See https://api.shop.io/paid.", "The check R99 passed it.",
                      "CVE-2026-12345"):
            self.assertTrue(planted(wrong=words), words)
        for words in ("/settle or /verify was asked.", "See github.com/x402-foundation/x402.",
                      "R18 and F14a passed ts/src/retry.ts.",
                      "A 402 at the first try, e.g. in CI/CD."):
            self.assertEqual(planted(wrong=words), [], words)
        yes = "https://github.com/somebody/their-shop/issues/1"
        self.assertEqual(planted(wrong="The fault of somebody/their-shop.", public_yes=yes), [])


class Pages(unittest.TestCase):
    def test_the_first_pages_name_the_lessons_and_the_notes_have_their_place(self) -> None:
        link = "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/LESSONS.md"
        readme = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(link in line for line in readme[30:]))
        self.assertFalse(any(link in line for line in readme[:30]), "the first thirty lines hold other signed links")
        for page in ("docs/site/llms.txt", "agent/index.json"):
            self.assertIn(link, (ROOT / page).read_text(encoding="utf-8"), page)
        releases = (ROOT / "docs" / "RELEASES.md").read_text(encoding="utf-8")
        newest = re.split(r"^## ", releases, flags=re.M)[1]
        said = re.search(r"\[Lessons\]\(LESSONS\.md\): L(\d+) to L(\d+)", newest)
        self.assertIsNotNone(said, "the newest release's notes name the entries added since the last one")
        assert said
        self.assertEqual(int(said.group(2)), len(DATA["entries"]))


if __name__ == "__main__":
    unittest.main()
