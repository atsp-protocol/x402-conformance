"""XC-458: "seen before" is not "paid": the fix texts, the examples and the change note say it, in the same words."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOUR = ("R2", "R14", "R18", "R20b")


def one_line(text: str) -> str:
    return re.sub(r"\s*\n(?://)?\s*", " ", text)


def section(check: str) -> str:
    text = (ROOT / "docs/FIXES.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {check}\n(.*?)(?=^## )", text, re.S | re.M)
    assert m, check
    return one_line(m[1])


class Texts(unittest.TestCase):
    def test_the_four_fix_texts_say_the_rule_and_none_says_serve_on_the_word(self) -> None:
        rules = set()
        for check in FOUR:
            m = re.search(r'\*\*"Seen before" is not "paid"\.\*\* .*? text it came with\.', section(check))
            self.assertIsNotNone(m, check)
            rules.add(m[0])  # type: ignore[index]
        self.assertEqual(len(rules), 1, "the same words in all four")
        rule = rules.pop()
        for part in ("`duplicate_settlement`", "a nonce that is already used", "the transfer to your own address",
                     "409, name the payment", "no new offer", "One transfer buys one thing", "never by the path or the text"):
            self.assertIn(part, rule)
        pages = [p for p in (ROOT / "docs").glob("*.md") if p.name not in ("VV.md", "RELEASES.md")]
        pages += [ROOT / "README.md", ROOT / "ts/README.md"]
        for page in pages:
            text = one_line(page.read_text(encoding="utf-8"))
            for wrong in (r"`duplicate_settlement`[^.]{0,120}(?:went through|completed|serve the content|: serve)",
                          r"(?:serve|deliver)s?[^.]{0,40} on (?:the word |a |the )?`?duplicate"):
                self.assertIsNone(re.search(wrong, text), f"{page.name}: {wrong}")

    def test_the_change_note_and_the_examples_say_it(self) -> None:
        note = ROOT / "changes/xc-458.md"
        note = note if note.is_file() else ROOT / "CHANGELOG.md"   # a release takes the notes into it
        said = one_line(note.read_text(encoding="utf-8"))
        for part in ("XC-458", "OUR ADVICE WAS WRONG", '"duplicate" is not "paid"', "The mistake was mine",
                     "takes the new one"):
            self.assertIn(part, said)
        crash = one_line((ROOT / "ts/example/crash-server.ts").read_text(encoding="utf-8"))
        self.assertIn("AND IS NO MODEL (XC-458)", crash)
        hardened = one_line((ROOT / "ts/example/hardened-server.ts").read_text(encoding="utf-8"))
        self.assertIn("THE RECORD LIES IN A FILE", hardened)
        self.assertIn("With a look-up of the transfer that is a condition and no advice", hardened)
        self.assertNotIn("our own earlier settle went through", hardened)
        look = one_line((ROOT / "ts/example/find-transfer.ts").read_text(encoding="utf-8"))
        self.assertIn("a payer can cancel an authorization", look)


if __name__ == "__main__":
    unittest.main()
