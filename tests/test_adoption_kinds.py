"""XC-470: the second version of the adoption workflow names the kind of a project by rules that a program follows, and the
kit has a project of each kind with its exact end state."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import adopt_runner as R  # noqa: E402
import agent_surface as AS  # noqa: E402
from x402conf import ci_file as CF  # noqa: E402
from x402conf.discovery import Validator  # noqa: E402

ADDED = ".github/workflows/x402-conformance.yml"
# each kind, its fixture, and a report as the suite's own command writes one for the run of its CI file
KINDS: dict[str, tuple[str, dict[str, Any]]] = {
    "seller-get": ("node-server", {"kind": "resource-server", "target": "http://127.0.0.1:4020/paid", "check": "R0"}),
    "seller-post": ("post-seller", {"kind": "resource-server", "target": "http://127.0.0.1:4020/report", "check": "R0",
                                    "options": {"method": "POST", "body": True}}),
    "mcp-tool": ("mcp-tool", {"kind": "mcp-tool", "target": "http://127.0.0.1:4021/mcp", "check": "X2",
                              "options": {"tool": "forecast", "paid": True, "arguments": True}}),
    "buyer": ("buyer", {"kind": "client", "target": "client", "check": "C1"}),
    "payment-service": ("payment-service", {"kind": "facilitator", "target": "http://127.0.0.1:4022", "check": "F1"}),
}
FIVE = ("a seller asked with GET", "a seller asked with POST", "a paid MCP tool", "a buyer", "a payment service")
# agent/adopt.json as 2.1.0 gave it out, with the word RELEASE where the number of the release stands
FIRST_SHA256 = "9c4afad127845e613d437ab09e7b1e1a550f0cd0dc63d9853d21cca44af9d743"
NUMBER = re.compile(r'^    "version": "[^"\n]+",$', re.M)
SELLS_GET = 'const x402 = 1;\nconst routes = { "GET /paid": { price: "$0.001" } };\n'
SELLS_POST = 'const x402 = 1;\nconst routes = { "POST /ask": { price: "$0.001" } };\n'
BUYS = 'import { wrapFetchWithPayment } from "@x402/fetch";\nconst pay = wrapFetchWithPayment(fetch, client);\n'
SERVES = 'app.post("/verify", check);\napp.post("/settle", settle);\n'
TOOL = 'import { createPaymentWrapper } from "@x402/mcp";\nconst paid = createPaymentWrapper(server, {});\n'


def load(rel: str) -> Any:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def held(text: str) -> tuple[int, str]:
    """How often the release is named in the place where the number stands, and the digest of all the rest."""
    said, n = NUMBER.subn('    "version": "RELEASE",', text)
    return n, hashlib.sha256(said.encode()).hexdigest()


class Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="adopt-kinds-")
        self.addCleanup(tmp.cleanup)
        self.tmp, self.count = Path(tmp.name), 0
        self.workflow = load("agent/adopt-2.json")

    def walked(self, name: str, workflow: Any = None) -> tuple[Path, R.Walk]:
        self.count += 1
        where = self.tmp / f"{name}-{self.count}"
        return where, R.reference(workflow or self.workflow, name, where)

    def named(self, files: dict[str, str], **answers: str) -> str:
        """The kind that the file's rules give a project of these files, or why the walk ends before it has one."""
        self.count += 1
        where = self.tmp / f"case-{self.count}"
        R.prepare("nothing-to-adopt", where)
        for path, text in files.items():
            (where / "project" / path).parent.mkdir(parents=True, exist_ok=True)
            (where / "project" / path).write_text(text, encoding="utf-8")
        for argv in (["add", "-A"], ["commit", "-q", "-m", "more"]):
            subprocess.run([str(where / "bin/git"), *argv], cwd=where / "project", check=True, capture_output=True)
        try:
            return R.Walk(self.workflow, where, answers).name_kind()
        except R.Ends as e:
            return str(e)


class Kit(Case):
    def test_each_kind_has_a_fixture_and_the_runner_reaches_its_end_state(self) -> None:
        self.assertEqual([k["id"] for k in self.workflow["kinds"]["known"]], list(KINDS))
        for kind, (name, asked) in KINDS.items():
            with self.subTest(kind=kind):
                where, walk = self.walked(name)
                want = R.expected_state(name, R.SECOND_FORMAT)
                self.assertEqual((walk.kind or {}).get("id"), kind)
                self.assertEqual(R.end_state(where), want)
                self.assertEqual(R.verify(where, R.SECOND_FORMAT), [])
                self.assertEqual((len(want["pull_requests"]), want["waiting_for_the_user"]), (1, ["merge"]))
                self.assertEqual((list(want["files_added"]), want["listed"], want["starred"]), ([ADDED], False, False))
                # its own step ran the checks, and no other kind's did
                own = {s for k in self.workflow["kinds"]["known"] if k["id"] == kind for s in k["steps"]}
                others = {s for k in self.workflow["kinds"]["known"] for s in k["steps"]} - own
                for step in self.workflow["steps"]:
                    if step["id"] in others and step["path"] == "ci":
                        self.assertFalse([a for a in walk.ran if self.asked_by(step, a)], step["id"])
                self.assertTrue([a for s in self.workflow["steps"] if s["id"] in own for a in walk.ran if self.asked_by(s, a)])
                # the workflow file is the one `ci-file` writes for a run of this kind, but for its first line
                added = subprocess.check_output(["git", "--git-dir", str(where / "origin.git"), "show",
                                                 f"add-x402-conformance:{ADDED}"], text=True)
                doc = {"schema": "x402-conformance.report/1", "kind": asked["kind"], "target": asked["target"],
                       "results": [{"check": f"{asked['check']} x", "pass": True}],
                       "provenance": {"run": {"options": asked.get("options", {})}}}
                text, left = CF.ci_file(doc)
                for placeholder in left:
                    text = re.sub(rf"^#   {placeholder}: .*\n", "", text, flags=re.M)
                    text = text.replace(f"<{placeholder}>", walk.values.get({"START_COMMAND": "TOOL_START_COMMAND"}.get(
                        placeholder, placeholder) if kind == "mcp-tool" else placeholder, "?"))
                text = text.replace("# Before you commit it, put your own value in place of each of these:\n", "")
                self.assertEqual(added.split("\n", 1)[1], text.split("\n", 1)[1])
                (job,) = yaml.safe_load(added)["jobs"].values()
                self.assertTrue(all(isinstance(s.get("run", s.get("uses")), str) for s in job["steps"]))
        # by the rules of the file and not by a name: the same projects under names that say nothing
        plain = self.tmp / "plain"
        for i, (name, _) in enumerate(KINDS.values()):
            shutil.copytree(R.FIXTURES / name, plain / f"project-{i}")
            for path in (p for p in (plain / f"project-{i}").rglob("*") if p.is_file()):
                path.write_text(path.read_text(encoding="utf-8").replace(name, f"project-{i}"), encoding="utf-8")
        with mock.patch.object(R, "FIXTURES", plain):
            self.assertEqual([(self.walked(f"project-{i}")[1].kind or {}).get("id") for i in range(len(KINDS))], list(KINDS))

    @staticmethod
    def asked_by(step: Any, ran: list[str]) -> bool:
        """Whether this is one of the step's commands with its values in it."""
        return any(len(c) == len(ran) and any("<" in w for w in c)
                   and all(w == r or "<" in w for w, r in zip(c, ran, strict=True)) for c in step["commands"])

    def test_a_project_of_no_kind_changes_nothing_and_names_the_kinds(self) -> None:
        where, walk = self.walked("nothing-to-adopt")
        state = R.end_state(where)
        self.assertIsNone(walk.kind)
        self.assertEqual(state, R.expected_state("nothing-to-adopt", R.SECOND_FORMAT))
        self.assertEqual([state[k] for k in ("branches", "files_added", "files_changed", "pull_requests",
                                             "waiting_for_the_user", "default_branch_moved")], [[], {}, [], [], [], False])
        for kind in FIVE:
            self.assertIn(kind, state["reason"])
        self.assertIn("nothing to adopt", state["reason"])
        self.assertEqual(state["reason"], self.workflow["kinds"]["none"])
        self.assertFalse([a for a in walk.ran if a[0] != "git"], "nothing but the project's own files was read")

    def test_the_first_version_is_byte_for_byte_what_it_was(self) -> None:
        text = (ROOT / "agent/adopt.json").read_text(encoding="utf-8")
        self.assertEqual(held(text), (1, FIRST_SHA256))
        self.assertEqual(AS.build(str(ROOT))["agent/adopt.json"], text)
        self.assertNotIn("kinds", json.loads(text))
        self.assertNotEqual(held(text.replace("merge", "Merge", 1))[1], FIRST_SHA256)
        self.assertNotEqual(held(text + "\n")[1], FIRST_SHA256)


class Rules(Case):
    def test_each_rule_finds_what_a_project_registers(self) -> None:
        for kind, files in {
            "seller-get": ({"shop.ts": SELLS_GET}, {"app/data/route.ts": "// x402\nexport const GET = withX402(handler, "
            "terms);\n"},
                           {"shop.js": 'import "x402";\napp.get("/paid", paymentMiddleware(terms), serve);\n'},
                           {"shop.py": 'from x402 import RouteConfig\nroutes = {\n  "GET /paid": RouteConfig(accepts=[])}\n'},
                           {"sell.mjs": 'import "@x402/core/server";\nconst t = new Till(s, { [`GET ${route}`]: config });\n'},
                           {"sell.py": 'from x402.http import Till\ntill = Till(server, {f"GET {route}": config})\n'},
                           {"main.go": 'import "x402"\nr := http.RoutesConfig{\n  "GET /paid": {\n'}),
            "seller-post": ({"shop.ts": SELLS_POST},),
            "mcp-tool": ({"tool.ts": TOOL}, {"tool.py": "from x402.mcp import create_payment_wrapper\n"
                                                        "paid = create_payment_wrapper(server, accepts=[])\n"},
                         {"tool.js": 'const said = meta["x402/payment"];\n'
                                     'return { isError: true, structuredContent: terms };\n'}),
            "buyer": ({"buy.ts": BUYS}, {"buy.py": "from x402.http.clients import x402_requests\ns = x402_requests(client)\n"}),
            "payment-service": ({"service.ts": SERVES}, {
                "a.py": "\n".join(["# x402", '@app.post("/verify")', ""]), "b.py": 'x = "/settle"\n',
                "c.py": "\n".join(['@app.post("/verify")', '@app.post("/settle")', ""])},
                                {"raw.js": 'if (url === "/verify") check();\nelse if (url === "/settle") settle();\n'}),
        }.items():
            for project in files:
                with self.subTest(kind=kind, files=project):
                    self.assertEqual(self.named(project), kind)

    def test_a_project_of_two_kinds_and_one_that_no_rule_knows(self) -> None:
        self.assertEqual(self.named({"a.js": SELLS_GET, "b.js": SELLS_POST}), "seller-get")
        for sells, kind in ((SELLS_GET, "seller-get"), (SELLS_POST, "seller-post"), (TOOL, "mcp-tool"),
                            (SERVES, "payment-service")):
            self.assertEqual(self.named({"a.js": sells, "buy-once.js": BUYS}), kind)
        question = self.workflow["kinds"]["unclear"]["question"]
        for files in ({"a.js": SELLS_GET, "b.js": SERVES}, {"a.js": TOOL, "b.js": SELLS_POST},
                      {"a.js": 'app.use(x402Paywall({ "/paid": terms }));\n'},     # a route without its method
                      {"tests/a.js": SELLS_GET}, {"a.test.js": BUYS}, {"examples/shop.py": SELLS_GET}):
            with self.subTest(files=files):
                self.assertIn(question, self.named(files))
                self.assertEqual(self.named(files, KIND="seller-post"), "seller-post")
        with self.assertRaisesRegex(SystemExit, "no kind"):
            self.named({"a.js": SELLS_GET}, KIND="shop")
        # a bridge that pays for its caller signs, and hands on isError: true: that look alone makes no buyer give way
        answers = 'const paid = meta["x402/payment"];\nreturn { isError: true, structuredContent: terms };\n'
        self.assertIn(question, self.named({"bridge.js": BUYS + answers}))
        self.assertIn(question, self.named({"a.js": BUYS, "b.js": answers}))
        self.assertEqual(self.named({"a.js": answers}), "mcp-tool")
        self.assertEqual(self.named({"a.js": TOOL + answers, "b.js": BUYS}), "mcp-tool")
        # what only looks like one of them
        for files in ({"a.js": 'const routes = { "GET /paid": { free: true } };\n'}, {"a.js": 'app.post("/verify", mail);\n'}):
            self.assertEqual(self.named(files), self.workflow["kinds"]["none"])
        self.assertIn(question, self.named({"a.js": 'const x402 = 1;\nconsole.log(`GET ${url}: ${status}`);\n'}))
        shop_that_asks = SELLS_GET + 'await client.post("/verify", p);\nawait fetch(`${base}/settle`, p);\n'
        self.assertEqual(self.named({"a.js": shop_that_asks}), "seller-get")

    def test_the_runner_goes_by_what_the_file_says(self) -> None:
        other = copy.deepcopy(self.workflow)
        for kind in other["kinds"]["known"]:
            if kind["id"] == "buyer":
                kind["looks"][0]["command"] = ["git", "grep", "-q", "no such word anywhere"]
        where, walk = self.walked("buyer", other)
        self.assertIsNone(walk.kind)
        self.assertIn(self.workflow["kinds"]["unclear"]["question"], R.end_state(where)["reason"])

    def test_the_file_fits_its_schema_and_what_it_adds_is_safe(self) -> None:
        schema, kinds = load("agent/schemas/adopt-2.schema.json"), self.workflow["kinds"]
        self.assertEqual(Validator(schema).validate(self.workflow), [])
        self.assertNotIn("kinds", schema["required"], "a file written before stays valid")
        steps = {s["id"]: s for s in self.workflow["steps"]}
        self.assertEqual(self.workflow["steps"][0]["id"], "name-the-kind")
        for kind in kinds["known"]:
            self.assertLessEqual(set(kind["steps"]), set(steps))
            for old, new in kind["templates"].items():
                self.assertIn(old, self.workflow["templates"])
                self.assertIn(new, self.workflow["templates"])
        for look in (*(x for k in kinds["known"] for x in k["looks"]), kinds["unclear"]["look"]):
            self.assertEqual(look["command"][:3], ["git", "grep", "-q"], "it only reads")
            self.assertFalse({"-O", "--open-files-in-pager", "--no-index"} & set(look["command"]))
        for step in self.workflow["steps"]:
            for command in (*step["commands"], step["verify"]["command"]):
                for word in command:
                    self.assertNotRegex(re.sub(r"<[A-Z][A-Z0-9_]*>", "X", word), r"[;|`<>\n]|&&|\$\(", step["id"])
        for name, template in self.workflow["templates"].items():
            if name.startswith("ci-"):
                doc = yaml.safe_load(template["content"])
                self.assertEqual(doc["permissions"], {"contents": "read"})
                for word in ("secrets.", "${{", "id-token", "write"):
                    self.assertNotIn(word, template["content"])
            if name.startswith("pull-request"):
                self.assertIn("merge", template["content"], name)
                if "listing" not in name:
                    self.assertTrue(template["content"].startswith("**This pull request adds a check to your CI. It does not"))
                    self.assertIn("does not merge it: the merge is yours.", template["content"], name)

    def test_a_value_that_would_leave_its_quotes_is_refused(self) -> None:
        wrong = {
            "TOOL_START_COMMAND": ["", "node 'a.js'", "a\nb", "echo a: b", "node a.js # x", "${{ secrets.A }}"],
            "CLIENT_COMMAND": ["", "node -e 'x'", "node a.js\nrm x"], "FACILITATOR_COMMAND": ["", "sh -c 'x'"],
            "ARGUMENTS": ["", "[]", "city", '{"a": 1}', "{\"a\":\"it's\"}", '{"a":"$' + '{{ x }}"}'],
            "BODY_FILE": ["", "/etc/body.json", "../body.json", "a/../b.json", "body.txt", "a b.json", "-x.json"],
            "LOCAL_POST_URL": ["https://a.example/x", "http://127.0.0.1.evil.example/x"],
            "LOCAL_MCP_URL": ["https://a.example/mcp", "http://127.0.0.1:4021/$(id)", "http://127.0.0.1:4021"],
            "LOCAL_FACILITATOR_URL": ["https://a.example", "http://127.0.0.1:4022/x y"],
            "TOOL_NAME": ["", "a b", "--tool", "a;b"],
            "MERGE_COMMIT": ["abc", ""],
        }
        self.assertEqual(set(wrong), set(self.workflow["placeholders"]) - set(load("agent/adopt.json")["placeholders"]))
        for name, values in wrong.items():
            entry = self.workflow["placeholders"][name]
            pattern = re.compile(entry["check"]["pattern"])
            self.assertTrue(pattern.fullmatch(entry["example"]), name)
            for value in (*values, f"<{name}>"):
                self.assertFalse(pattern.fullmatch(value), f"{name}: {value!r}")


if __name__ == "__main__":
    unittest.main()
