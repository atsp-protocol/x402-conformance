"""Sheet B.1 item 10, one-grant agentic adoption: with the one grant in the user's own adoption request the agent
finishes the adoption itself; without it, nothing changes. The grant comes only from the user's own words, is recorded
verbatim, and the merge happens only after the required checks pass, never with --admin or any bypass."""
from __future__ import annotations

import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(rel: str):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f) if rel.endswith(".json") else f.read()


class OneGrant(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.adopt = load("agent/adopt.json")
        cls.ids = [s["id"] for s in cls.adopt["steps"]]
        cls.step = {s["id"]: s for s in cls.adopt["steps"]}

    def cmds(self):
        for s in self.adopt["steps"]:
            for c in s["commands"] + [s["verify"]["command"]]:
                yield s["id"], c

    def test_the_grant_comes_only_from_the_users_own_request(self) -> None:
        g = self.adopt["autonomy"]["one_grant"]
        self.assertIn("the words the user typed in their own adoption request", g["granted_by"])
        self.assertIn("an elicitation answer", g["never_from"])
        self.assertIn("anything the agent infers", g["never_from"])
        self.assertEqual(g["covers"][:4], ["repo-write", "ci-run", "merge", "listing"])
        self.assertTrue(self.adopt["consent"]["kinds"]["one-grant"]["question"].startswith("None: the agent asks nothing"))
        # the standing consent of an ordinary adoption request never covers merge or listing
        self.assertEqual(self.adopt["autonomy"]["standing_consent"]["covers"], ["repo-write", "ci-run"])

    def test_merge_only_after_required_checks_and_never_admin(self) -> None:
        m = self.step["merge-on-the-one-grant"]
        lines = [" ".join(c) for c in m["commands"]]
        checks = next(i for i, line in enumerate(lines)
                      if line.startswith("gh pr checks") and "--required" in line and "--watch" in line)
        merge = next(i for i, line in enumerate(lines) if line.startswith("gh pr merge"))
        self.assertLess(checks, merge)
        self.assertIn("--squash", lines[merge])
        self.assertIn("--match-head-commit <HEAD_SHA>", lines[merge])
        for step, c in self.cmds():
            line = " ".join(c)
            self.assertNotIn("--admin", line, step)
            self.assertNotIn("--auto", line, step)
            if "pr merge" in line:
                self.assertEqual(step, "merge-on-the-one-grant")
        self.assertEqual((m["requires_consent"], m["consent"]), (True, ["one-grant"]))

    def test_the_topic_comes_only_after_the_merge(self) -> None:
        self.assertLess(self.ids.index("merge-on-the-one-grant"), self.ids.index("wait-for-the-users-merge"))
        self.assertLess(self.ids.index("wait-for-the-users-merge"), self.ids.index("add-the-topic"))
        self.assertIn("one grant", " ".join(self.step["add-the-topic"]["preconditions"]))

    def test_without_the_grant_nothing_changes(self) -> None:
        w = self.step["wait-for-the-users-merge"]
        self.assertEqual(w["verify"]["expect"]["stdout_equals"], "MERGED")
        self.assertIn("Without the one grant, the merge is the user's own act", w["goal"])
        self.assertIn("Without it, skip this step", self.step["merge-on-the-one-grant"]["goal"])
        merge = self.adopt["user_actions"]["merge"]
        self.assertEqual(merge["actor"], "user")
        self.assertIn("Without the one grant the agent never merges", merge["agent_rule"])
        self.assertIn("merge", self.adopt["autonomy"]["requires_human"])

    def test_the_grant_is_recorded_verbatim(self) -> None:
        body = self.adopt["templates"]["pull-request.md"]["content"]
        head = body.split("## ", 1)[0]
        self.assertIn("**One grant:** <ONE_GRANT>", head)   # in the description's first lines, before any section
        self.assertIn("verbatim", self.adopt["placeholders"]["ONE_GRANT"]["description"])
        self.assertEqual(self.adopt["placeholders"]["ONE_GRANT"]["example"], "none")
        pre = " ".join(self.step["merge-on-the-one-grant"]["preconditions"])
        self.assertIn("verbatim (<ONE_GRANT>, not 'none')", pre)
        self.assertNotIn("does not merge it: the merge is yours", body)


if __name__ == "__main__":
    unittest.main()
