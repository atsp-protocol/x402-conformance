"""XC-370: every placeholder of agent/adopt.json says how its value is found and what a right one looks like."""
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

# at least one value each that an agent might fill in and that is wrong
WRONG = {
    "PAID_URL": ["shop.example/paid", "https://shop.example/paid and more", "file:///etc/hosts"],
    "LOCAL_PAID_URL": ["https://shop.example/paid", "http://127.0.0.1.evil.example/paid", "http://localhost:4020"],
    "START_COMMAND": ["", "node server.js\nrm x", "FOO: bar node x", "node x # y", '"node x"', "[node]"],
    "INSTALL_COMMAND": ["", " npm ci", "npm ci\nnpm test"],
    "CI_START_COMMAND": ["", "node server.js\nrm x", "URL: https://x402.org node x"],
    "BRANCH": ["-f", "a b", "a..b", "x.lock", "a/", "a:b", "a\n"],
    "LISTING_BRANCH": ["--force", "a b", "a//b"],
    "PR_BODY_FILE": ["", "--fill", "a b.md", "dir/"],
    "RUN_ID": ["", "0", "12a", "https://github.com/a/b/actions/runs/1"],
    "PR_NUMBER": ["#123", "", "-1"],
    "LISTING_PR_NUMBER": ["#124", "https://github.com/a/b/pull/124"],
    "DEFAULT_BRANCH": ["", "refs heads", "a, b", "main]", "-main"],
    "OWNER_REPO": ["example", "https://github.com/example/example-pay", "a/b/c"],
    "REPO_URL": ["example/example-pay", "http://github.com/a/b", "ssh://github.com/a/b.git"],
    "ROW_SLUG": ["Example--Pay", "example/pay", "-x", "a" * 64],
    "SERVER_PATH": ["/srv/app", "../other", "a/../../b", ""],
    "RUNTIME": ["go", "Node", "node 20"],
    "PORT": ["0", "65536", "4020/tcp", ""],
    "ROUTE": ["paid", "https://shop.example/paid", "/a b", "/a#b"],
    "PROJECT_NAME": ["", " Example", "a\nb", "<PROJECT_NAME>"],
    "TYPE": ["server", "sdk", "merchant"],
    "LANGUAGES": ["", "TypeScript,Go", "Go,"],
    "CHAIN_FAMILIES": ["", "EVM,SVM"],
    "NETWORKS": ["base-sepolia", "84532", "eip155:84532,eip155:8453"],
    "ENVIRONMENTS": ["mainnet", "testnet, mainnet-only", ""],
    "TESTNET_ENDPOINT": ["http://sandbox.example.com/paid", "none", ""],
    "VERSION_OR_COMMIT": ["latest", "", "2"],
    "CONTACT": ["@example", "a@example.com", "", "a" * 40],
}


class Placeholders(unittest.TestCase):
    def setUp(self) -> None:
        self.adopt = json.loads((ROOT / "agent/adopt.json").read_text(encoding="utf-8"))
        self.declared = self.adopt["placeholders"]
        self.schema = json.loads((ROOT / "agent/schemas/adopt.schema.json").read_text(encoding="utf-8"))

    def test_every_placeholder_has_a_resolver_of_a_known_kind_and_a_check(self) -> None:
        steps = {s["id"]: s for s in self.adopt["steps"]}
        needs = {"command": {"command", "reads"}, "step": {"step", "reads"}, "rule": {"rule"}, "ask": {"question", "when"}}
        self.assertEqual({o["properties"]["kind"]["const"] for o in
                          self.schema["properties"]["placeholders"]["additionalProperties"]["properties"]["resolve"]["oneOf"]},
                         set(needs))
        for name, entry in self.declared.items():
            how = entry["resolve"]
            self.assertEqual(set(how) - {"kind"}, needs[how["kind"]], name)
            for said in how.values():
                self.assertTrue(said, name)
            self.assertEqual(set(entry["check"]), {"pattern"}, name)
            if how["kind"] == "step":
                self.assertIn(name, steps[how["step"]]["produces"])
            if how["kind"] == "command":
                self.assertTrue(all(isinstance(arg, str) for arg in how["command"]), name)
            for word in re.findall(r"[A-Z]+(?:_[A-Z]+)+", how.get("rule", "")):   # a rule leans on declared values only
                self.assertIn(word, self.declared, name)
        for step in steps.values():   # and what a step produces is resolved by that step
            for name in step["produces"]:
                self.assertEqual(self.declared[name]["resolve"].get("step"), step["id"], name)

    def test_every_example_passes_its_own_check_and_a_planted_wrong_value_fails_it(self) -> None:
        self.assertEqual(set(WRONG), set(self.declared))
        for name, entry in self.declared.items():
            pattern = re.compile(entry["check"]["pattern"])
            self.assertTrue(pattern.fullmatch(entry["example"]), name)
            for wrong in (*WRONG[name], f"<{name}>", entry["example"] + "\n"):
                self.assertFalse(pattern.fullmatch(wrong), f"{name}: {wrong!r}")
        # what a rule or the form names as a value passes too
        for name, right in {"TESTNET_ENDPOINT": "_No response_", "VERSION_OR_COMMIT": "f" * 40,
                            "BRANCH": "add-x402-conformance-2",
                            "SERVER_PATH": "apps/api", "START_COMMAND": "npm start", "PORT": "65535",
                            "ROUTE": "/paid?city=Bern", "DEFAULT_BRANCH": "release/2.x"}.items():
            self.assertTrue(agent_surface.passes(name, right), f"{name}: {right!r}")
        form = (ROOT / ".github/ISSUE_TEMPLATE/matrix-row.yml").read_text(encoding="utf-8")
        for kind in json.loads("[" + re.search(r'options: \[("facilitator[^\]]*)\]', form).group(1) + "]"):
            self.assertTrue(agent_surface.passes("TYPE", kind), kind)

    def test_every_placeholder_in_use_is_declared_and_none_is_declared_unused(self) -> None:
        text = json.dumps([[s["commands"], s["writes"], s["verify"]] for s in self.adopt["steps"]])
        text += "".join(t["content"] for t in self.adopt["templates"].values())
        used = set(re.findall(r"<([A-Z][A-Z0-9_]*)>", text))
        self.assertEqual(used, set(self.declared))
        self.assertEqual(used, set(agent_surface.RESOLVE))
        gone = dict(agent_surface.RESOLVE)
        del gone["PORT"]
        real, agent_surface.RESOLVE = agent_surface.RESOLVE, gone
        try:   # the generator, which CI runs with --check, refuses a table that leaves one out
            with self.assertRaisesRegex(SystemExit, "PORT: no resolve and no check"):
                agent_surface.build(str(ROOT))
        finally:
            agent_surface.RESOLVE = real

    def test_a_resolver_that_asks_the_user_is_covered_by_the_rule_on_when_to_ask(self) -> None:
        asked = {name: e["resolve"] for name, e in self.declared.items() if e["resolve"]["kind"] == "ask"}
        self.assertEqual(set(asked), {"PAID_URL"}, "one more would be a new question to the user")
        for name, how in asked.items():
            self.assertEqual(how["when"], self.adopt["autonomy"]["ask_only_when"], name)
        # the step that uses it already needed the user's word before this task
        step = next(s for s in self.adopt["steps"] if s["id"] == "check-your-paid-route")
        self.assertEqual(step["preconditions"], ["The user gave a paid URL they are allowed to test."])
        self.assertEqual(self.declared["PAID_URL"]["used_by"], ["step:check-your-paid-route"])

    def test_the_workflow_file_of_the_last_release_still_validates_against_the_schema(self) -> None:
        tag = json.loads((ROOT / "matrix/queue/suite.json").read_text(encoding="utf-8"))["tag"]
        last = json.loads(subprocess.check_output(["git", "-C", str(ROOT), "show", f"{tag}:agent/adopt.json"], text=True))
        validator = Validator(self.schema)
        self.assertEqual(validator.validate(last), [])
        self.assertEqual(validator.validate(self.adopt), [])
        self.declared["PORT"]["resolve"] = {"kind": "guess"}
        self.assertNotEqual(validator.validate(self.adopt), [])


if __name__ == "__main__":
    unittest.main()
