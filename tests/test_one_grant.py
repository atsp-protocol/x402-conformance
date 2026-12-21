"""XC-289 as re-cut: the agent finishes the adoption up to the opened pull request; the merge and the listing are the
user's own acts. No step merges, no wording offers an agent a grant to merge, and the topic waits for the user's merge."""
from __future__ import annotations

import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRANT = re.compile(r"one[-_ ]grant|merge and listing in one go", re.I)
# Everything an agent reads about adoption. agent/catalog.json is left out: its "one grant" is a paid request's.
AGENT_TEXTS = ("agent/adopt.json", "agent/index.json", "agent/schemas/adopt.schema.json",
               "agent/templates/pull-request.md", "agent/templates/github-actions.yml", "AGENTS.md",
               "docs/site/llms.txt", "skills/x402-conformance/SKILL.md", "README.md", "ts/mcp/README.md",
               "ts/mcp/src/server.ts")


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
                yield s["id"], " ".join(c)

    def test_no_step_merges_in_any_form(self) -> None:
        for step, line in self.cmds():
            for word in ("pr merge", "--auto", "--admin", "--squash", "mergePullRequest", "enablePullRequestAutoMerge"):
                self.assertNotIn(word, line, step)
            self.assertIsNone(re.search(r"/pulls/\S+/merge|/merges\b|\bgit merge\b", line), step)

    def test_no_text_an_agent_reads_offers_a_grant_to_merge(self) -> None:
        for rel in AGENT_TEXTS:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                hits = [ln.strip()[:120] for ln in f if GRANT.search(ln)]
            self.assertEqual(hits, [], rel)

    def test_the_merge_and_the_listing_are_the_users_acts(self) -> None:
        self.assertNotIn("one_grant", self.adopt["autonomy"])
        self.assertNotIn("one-grant", self.adopt["consent"]["kinds"])
        self.assertIn("merge", self.adopt["autonomy"]["requires_human"])
        # the standing consent of an adoption request never covers merge or listing
        self.assertEqual(self.adopt["autonomy"]["standing_consent"]["covers"], ["repo-write", "ci-run"])
        merge = self.adopt["user_actions"]["merge"]
        self.assertEqual(merge["actor"], "user")
        self.assertIn("The agent never merges a pull request in any form", merge["agent_rule"])
        self.assertIn("Never merge a pull request", self.adopt["stop_rules"][0])
        self.assertIn("The merge is the user's own act", self.step["wait-for-the-users-merge"]["goal"])
        self.assertEqual(self.step["wait-for-the-users-merge"]["verify"]["expect"]["stdout_equals"], "MERGED")

    def test_the_topic_comes_only_after_the_users_merge(self) -> None:
        self.assertLess(self.ids.index("register-ci"), self.ids.index("wait-for-the-users-merge"))
        self.assertLess(self.ids.index("wait-for-the-users-merge"), self.ids.index("add-the-topic"))
        pre = " ".join(self.step["add-the-topic"]["preconditions"])
        self.assertIn("mergedBy is a user account (not a [bot], not the agent's own login)", pre)

    def test_the_pull_request_leaves_the_merge_to_the_user(self) -> None:
        body = self.adopt["templates"]["pull-request.md"]["content"]
        self.assertIn("The agent that opened this pull request does not merge it: the merge is yours.", body)
        self.assertNotIn("ONE_GRANT", json.dumps(self.adopt["placeholders"]))


if __name__ == "__main__":
    unittest.main()
