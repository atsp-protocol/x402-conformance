"""XC-452: what is published about somebody who gave their code under a written agreement. The words are the owner's, signed."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMISE = (
    "If you gave me your code under a written agreement, I publish nothing about faults in it without your written "
    "yes, whether you mend them or not. If you don't mend them, I don't list you and never say that you passed. A "
    "fault in software that others use goes to its makers first, by the rule above. The kind of fault may become a "
    "public check after 90 days, with nothing that points to you. This holds unless the law obliges me to say more.")
NINETY = ("For a security finding, I publish only after a fix or 90 days after the report, whichever comes first.")


def text(name: str) -> str:
    return re.sub(r"\s+", " ", (ROOT / name).read_text(encoding="utf-8"))


class Promise(unittest.TestCase):
    def test_both_files_say_it(self) -> None:
        security, governance = (ROOT / "SECURITY.md").read_text(encoding="utf-8"), text("GOVERNANCE.md")
        self.assertIn(PROMISE, text("SECURITY.md"))
        heading = re.search(r"^## (.*)\n+If you gave me your code", security, re.M)
        assert heading, "the promise has a heading of its own"
        anchor = re.sub(r"[^a-z0-9 -]", "", heading.group(1).lower()).replace(" ", "-")
        self.assertIn(f"(SECURITY.md#{anchor})", governance, "GOVERNANCE.md points to that heading")
        self.assertIn("nothing about its faults without their written yes", governance)

    def test_the_ninety_days_stand_word_for_word(self) -> None:
        security = text("SECURITY.md")
        self.assertIn(NINETY, security)
        self.assertLess(security.index(NINETY), security.index(PROMISE), "'the rule above' stands above it")


if __name__ == "__main__":
    unittest.main()
