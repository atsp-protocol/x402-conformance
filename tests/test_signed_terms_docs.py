"""XC-454: where F24 stands, and what the changelog says about the passes given before it."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(*p: str) -> str:
    return ROOT.joinpath(*p).read_text(encoding="utf-8")


class Docs(unittest.TestCase):
    def test_the_catalogue_the_fixes_the_proposal_and_the_corpus_hold_f24(self) -> None:
        f24 = next(c for c in json.loads(read("agent", "catalog.json"))["checks"] if c["id"] == "F24")
        self.assertEqual((f24["profile"], len(f24["faulty_builds"])), ("normative", 6))
        fix = read("docs", "FIXES.md").split("\n## F24\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("only the signature binds the payer", " ".join(fix.split()))
        proposal = read("docs", "proposals", "checks", "F24.md")
        for heading in ("## Reading of the specification", "## The reproduced failure", "## Where to object"):
            self.assertIn(heading, proposal)
        self.assertEqual(json.loads(read("corpus", "cases", "own", "F24.json"))["failed_ids"], ["F24"])

    def test_the_changelog_says_what_a_pass_did_not_say(self) -> None:
        note = ROOT / "changes" / "xc-454.md"   # the release moves it into the changelog
        text = " ".join((note.read_text(encoding="utf-8") if note.exists() else read("CHANGELOG.md")).split())
        self.assertRegex(text, r"XC-454: F24 is new, so a facilitator that passed can fail, rightly")
        self.assertIn("WHAT A PASS DID NOT SAY UNTIL 2.1.0: no offline check looked at what is signed", text)
        self.assertTrue(re.search(r"a pass said less than it seemed to", text))


if __name__ == "__main__":
    unittest.main()
