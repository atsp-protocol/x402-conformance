"""XC-287: an authorised star. The agent offers to star the repository once, and stars only on the user's yes."""
from __future__ import annotations

import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(rel: str) -> dict:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


def star_calls(step: dict) -> list:
    cmds = list(step.get("commands", [])) + [step["verify"]["command"]] if "verify" in step else step.get("commands", [])
    return [c for c in cmds if any("starred" in str(a) for a in c) and "PUT" in c]


class AdoptStar(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.adopt = load("agent/adopt.json")
        cls.schema = load("agent/schemas/adopt.schema.json")

    def test_the_schema_has_the_star_consent(self) -> None:
        kinds = self.schema["properties"]["consent"]["properties"]["kinds"]
        self.assertIn("star", kinds["required"])
        self.assertIn("star", kinds["properties"])
        self.assertIn("star", self.schema["$defs"]["step"]["properties"]["consent"]["items"]["enum"])
        self.assertIn("star", self.adopt["consent"]["kinds"])
        self.assertIn("optional", self.adopt["consent"]["kinds"]["star"]["question"])

    def test_no_star_call_without_consent(self) -> None:
        for s in self.adopt["steps"]:
            if star_calls(s):   # the only way to star: a step gated on the star consent and nothing else
                self.assertTrue(s["requires_consent"], s["id"])
                self.assertEqual(s["consent"], ["star"], s["id"])
            elif s.get("consent"):
                self.assertNotIn("star", s["consent"], s["id"])
        self.assertEqual([s["id"] for s in self.adopt["steps"] if star_calls(s)], ["offer-star"])
        # the standing consent the adoption request grants never covers a star
        self.assertNotIn("star", self.adopt["autonomy"]["standing_consent"]["covers"])
        self.assertTrue(any("Never star the repository without the user's explicit yes" in r
                            for r in self.adopt["stop_rules"]))

    def test_the_offer_is_made_exactly_once(self) -> None:
        offers = [s for s in self.adopt["steps"] if "star" in (s.get("consent") or [])]
        self.assertEqual(len(offers), 1)
        self.assertEqual(self.adopt["steps"][-1], offers[0], "the offer is the last, optional step")
        notes = " ".join(offers[0].get("notes", []))
        self.assertIn("exactly once", notes)
        self.assertIn("do not ask again", notes)
        self.assertIn("never offers a second time", self.adopt["user_actions"]["star"]["never"])


if __name__ == "__main__":
    unittest.main()
