"""XC-378: every step of agent/adopt.json says what it needs, what it uses, what it leaves, what consent it takes and what to
do when it fails, an empty one as empty."""
import copy
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import agent_surface  # noqa: E402
from x402conf.discovery import Validator  # noqa: E402

FIVE = ("preconditions", "produces", "consumes", "consent", "on_failure")


def last_release() -> dict:
    """The workflow file of the release that matrix/queue/suite.json names, from git."""
    tag = json.loads((ROOT / "matrix/queue/suite.json").read_text(encoding="utf-8"))["tag"]
    return json.loads(subprocess.check_output(["git", "-C", str(ROOT), "show", f"{tag}:agent/adopt.json"], text=True))


class Steps(unittest.TestCase):
    def setUp(self) -> None:
        self.adopt = json.loads((ROOT / "agent/adopt.json").read_text(encoding="utf-8"))
        self.steps = self.adopt["steps"]
        self.templates = {name: t["content"] for name, t in self.adopt["templates"].items()}
        self.schema = json.loads((ROOT / "agent/schemas/adopt.schema.json").read_text(encoding="utf-8"))

    def problems(self, steps: list) -> list:
        return agent_surface.step_problems(steps, self.templates)

    def test_every_step_carries_preconditions_produces_consumes_consent_and_on_failure(self) -> None:
        for step in self.steps:
            for member in FIVE:
                self.assertIn(member, step, step["id"])
            self.assertTrue(step["on_failure"].strip(), step["id"])
        self.assertEqual(self.problems(self.steps), [])
        described = self.schema["$defs"]["step"]
        for member in FIVE:
            self.assertTrue(described["properties"][member]["description"], member)
            self.assertNotIn(member, described["required"], "a file that was valid before stays valid")

    def test_a_step_that_consumes_something_names_an_earlier_step_that_produces_it(self) -> None:
        seen: set = set()
        for step in self.steps:
            self.assertLessEqual(set(step["consumes"]), seen, step["id"])
            # and what it uses of an earlier step it says, in its commands and in the files it writes
            text = json.dumps([step["commands"], step["verify"], step["writes"]])
            text += "".join(self.templates[w["template"]] for w in step["writes"])
            self.assertEqual(set(re.findall(r"<([A-Z][A-Z0-9_]*)>", text)) & seen, set(step["consumes"]), step["id"])
            seen |= set(step["produces"])
        self.assertLessEqual(seen, set(self.adopt["placeholders"]))
        late = copy.deepcopy(self.steps)
        late[0]["consumes"] = ["PR_NUMBER"]   # a later step produces it
        self.assertEqual(self.problems(late), ["inspect-project: consumes PR_NUMBER, which no earlier step produces"])
        silent = copy.deepcopy(self.steps)
        next(s for s in silent if s["id"] == "listed")["consumes"] = []
        self.assertEqual(self.problems(silent), ["listed: uses OWNER_REPO of inspect-project and does not say so in consumes"])

    def test_a_planted_step_without_one_of_the_five_members_fails_the_check_of_our_own_file(self) -> None:
        for member in FIVE:
            planted = copy.deepcopy(self.steps)
            del planted[1][member]
            found = self.problems(planted)
            self.assertEqual(len(found), 1, found)
            self.assertIn(f"run-the-demo: no {member}", found[0])
        # and the generator, which CI runs with --check, refuses to write such a file
        real = agent_surface._steps
        broken = real()
        del broken[1]["on_failure"]
        agent_surface._steps = lambda: broken
        try:
            with self.assertRaisesRegex(SystemExit, "run-the-demo: no on_failure"):
                agent_surface.build(str(ROOT))
        finally:
            agent_surface._steps = real

    def test_no_existing_member_of_any_step_changed_its_meaning(self) -> None:
        now = {s["id"]: s for s in self.steps}
        for before in last_release()["steps"]:
            for member in (*FIVE, "requires_consent"):
                if member in before:
                    self.assertEqual(now[before["id"]][member], before[member], f"{before['id']}: {member}")

    def test_requires_consent_is_true_exactly_where_consent_is_not_empty(self) -> None:
        self.assertEqual([s["id"] for s in self.steps if s["requires_consent"]], [s["id"] for s in self.steps if s["consent"]])
        self.assertEqual(sum(s["requires_consent"] for s in self.steps), 4)
        planted = copy.deepcopy(self.steps)
        planted[0]["requires_consent"] = True
        self.assertEqual(self.problems(planted), ["inspect-project: requires_consent and consent disagree"])
        # an empty list is no consent, for the schema too; our own validator reads no "if", so its "then" is asked directly
        rule = self.schema["$defs"]["step"]
        self.assertEqual(rule["if"], {"properties": {"requires_consent": {"const": True}}})
        self.assertNotEqual(Validator(rule["then"]).validate(planted[0]), [])
        for step in self.steps:
            if step["requires_consent"]:
                self.assertEqual(Validator(rule["then"]).validate(step), [], step["id"])

    def test_the_workflow_file_of_the_last_release_still_validates_against_the_schema(self) -> None:
        self.assertEqual(Validator(self.schema).validate(last_release()), [])
        self.assertEqual(Validator(self.schema).validate(self.adopt), [])


if __name__ == "__main__":
    unittest.main()
