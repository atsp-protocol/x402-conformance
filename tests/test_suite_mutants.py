"""XC-454: tools/suite_mutants.py, the wrong rules of the reference that no offline check sees."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import suite_mutants as S  # noqa: E402

SOURCE = (ROOT / S.SOURCE).read_text(encoding="utf-8")
WHY = "A sound reason of a few words."


class Mutants(unittest.TestCase):
    def test_a_survivor_without_a_reason_is_red(self) -> None:
        self.assertEqual(S.problems(["a", "b"], {"a": WHY, "b": WHY}), [])
        bad = S.problems(["a", "b"], {"a": WHY})
        self.assertEqual(len(bad), 1)
        self.assertIn("nobody has written why: b", bad[0])
        self.assertIn("this is no reason: a", S.problems(["a"], {"a": "fine"})[0])

    def test_a_reason_for_a_rule_that_is_caught_is_red(self) -> None:
        bad = S.problems(["a"], {"a": WHY, "gone": WHY})
        self.assertEqual(len(bad), 1)
        self.assertIn("caught or gone: gone", bad[0])

    def test_the_rules_f24_holds_are_made_wrong_and_caught(self) -> None:
        # the five rules of 23 December 2026, by name: they are among the changes, and none has a reason to stay
        named = [n for n, _ in S.mutants(SOURCE)]
        reasons = json.loads((ROOT / S.REASONS).read_text(encoding="utf-8"))["reasons"]
        for rule in ("signer", "signed_to", "signed_value", "signed_token", "signed_network", "transfer_to"):
            hits = [n for n in named if f'_holds("{rule}"' in n and "always False" in n or f"_holds('{rule}'" in n]
            self.assertTrue(hits, rule)
            for n in hits:
                self.assertNotIn(n, reasons)
        self.assertEqual([r for r in reasons if r not in named], [])

    def test_a_reference_that_is_red_measures_nothing(self) -> None:
        broken = SOURCE.replace("if value is None or not self._holds(", "if value is not None or not self._holds(", 1)
        self.assertNotEqual(broken, SOURCE)
        with self.assertRaisesRegex(SystemExit, "the unchanged reference is red"):
            S.measure(broken, 1)


if __name__ == "__main__":
    unittest.main()
