"""XC-453: where R37 stands, and what the changelog says about it."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(*p: str) -> str:
    return ROOT.joinpath(*p).read_text(encoding="utf-8")


class OwnTerms(unittest.TestCase):
    def test_the_catalogue_the_fixes_the_proposal_and_the_corpus_hold_r37(self) -> None:
        r37 = next(c for c in json.loads(read("agent", "catalog.json"))["checks"] if c["id"] == "R37")
        self.assertEqual(r37["profile"], "security-profile")
        self.assertIn("no sentence says that the server holds it against its own offer", r37["basis"])
        fix = " ".join(read("docs", "FIXES.md").split("\n## R37\n", 1)[1].split("\n## ", 1)[0].split())
        self.assertIn("never the one from the payment", fix)
        proposal = " ".join(read("docs", "proposals", "checks", "R37.md").split())
        for text in (fix, proposal):
            self.assertIn("https://github.com/x402-foundation/x402/issues/4161", text)
            self.assertNotIn("MUST match", text)
        self.assertIn("no reading of a MUST", proposal)
        self.assertEqual(json.loads(read("corpus", "cases", "own", "R37.json"))["failed_ids"], ["R37"])

    def test_the_changelog_says_that_a_green_run_can_turn_red(self) -> None:
        note = ROOT / "changes" / "xc-453.md"   # the release moves it into the changelog
        text = " ".join((note.read_text(encoding="utf-8") if note.exists() else read("CHANGELOG.md")).split())
        self.assertIn("XC-453: R37 is new", text)
        self.assertIn("so a run that was green can turn red, rightly", text)


if __name__ == "__main__":
    unittest.main()
