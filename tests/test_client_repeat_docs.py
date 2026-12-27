"""XC-490: what C11 counts, said the same in the fix text, the catalogue, the register of false alarms and the change note."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from x402conf.fix_texts import FIX_TEXTS

ROOT = Path(__file__).resolve().parent.parent
ONCE = "the same payment sent again counts once"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split())


class Pages(unittest.TestCase):
    def test_the_fix_text_the_catalogue_and_the_note_say_what_counts(self) -> None:
        fix = flat(read("docs/FIXES.md").split("## C11\n", 1)[1].split("\n## ", 1)[0])
        ts = re.search(r'^  "C11": "(.*)",$', read("ts/src/fix-texts.ts"), re.M)
        listed = next(c for c in json.loads(read("agent/catalog.json"))["checks"] if c["id"] == "C11")
        row = next(x for x in read("docs/FALSE-POSITIVES.md").splitlines() if "XC-490" in x and "| C11 |" in x)
        note = re.search(r"^- XC-490: (.*?)(?=^- |^#)", read("CHANGELOG.md"), re.S | re.M)
        assert ts and note
        for where, text in (("docs/FIXES.md", fix), ("Python", FIX_TEXTS["C11"]), ("TypeScript", ts[1]),
                            ("agent/catalog.json", flat(listed["fix"]["text"])), ("the change note", flat(note[1]))):
            self.assertIn(ONCE, text, where)
        self.assertIn("The same payment sent again counts once", row)
        self.assertIn("a buyer that resends its one payment", row, "its sound project")
        self.assertTrue(note[1].startswith("False alarms:"))

    def test_the_title_and_the_failing_sentence_are_those_of_2_2_0(self) -> None:
        code = read("ts/src/client-repeat.ts")
        self.assertIn('"C11 client: it stops paying a seller that answers 402 to every paid request (at most two payments '
                      'for one call)"', code)
        self.assertIn('`the client paid ${payments}${stopped ? " times or more" : " times"} for one call `\n'
                      "    + `to a seller that answered 402 each time; it should stop after ${MAX_PAYMENTS}`", code)


if __name__ == "__main__":
    unittest.main()
