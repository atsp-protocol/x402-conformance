"""XC-470: a report of a paid MCP tool, of a payment service and of a route asked with POST gets a CI file that runs the
same command; Python writes what Node writes."""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from typing import Any

import yaml

from x402conf import ci_file as CF

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MCP, SHOP, SERVICE = "http://127.0.0.1:4021/mcp", "https://api.example.com/v1/report", "http://127.0.0.1:4022"


def report(kind: str, target: str, check: str, options: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
    return {"schema": "x402-conformance.report/1", "kind": kind, "target": target,
            "results": [{"check": f"{check} x", "pass": True}], "provenance": {"run": {"options": options or {}}}, **more}


CASES: list[tuple[str, dict[str, Any], str]] = [
    ("a paid tool", report("mcp-tool", MCP, "X2", {"tool": "forecast", "paid": True, "started": True}, mode="mcp-paid"),
     f"npx -y x402-conformance-svm@2 mcp --paid --url {MCP} --tool forecast --start '<START_COMMAND>'"),
    ("the same, with arguments and no initialize",
     report("mcp-tool", MCP, "X2", {"tool": "forecast", "paid": True, "arguments": True, "no_initialize": True}),
     f"npx -y x402-conformance-svm@2 mcp --paid --url {MCP} --tool forecast --no-initialize --arguments '<ARGUMENTS>' "
     "--start '<START_COMMAND>'"),
    ("an unpaid look at a tool on this machine", report("mcp-tool", MCP, "X1", {"tool": "forecast"}, mode="mcp-unpaid"),
     f"npx -y x402-conformance-svm@2 mcp --url {MCP} --tool forecast"),
    ("an unpaid look at a tool at its address", report("mcp-tool", "https://t.example.com/mcp", "X1", {"tool": "forecast"}),
     "npx -y x402-conformance-svm@2 mcp --url https://t.example.com/mcp --tool forecast --operator-permission '<PERMISSION>'"),
    ("a paid tool as 2.1.0 wrote it", report("resource-402", MCP, "X2", mode="mcp-paid", mcp_tool="forecast"),
     f"npx -y x402-conformance-svm@2 mcp --paid --url {MCP} --tool forecast --start '<START_COMMAND>'"),
    ("a payment service", report("facilitator", SERVICE, "F1"),
     f"pipx run --spec 'x402-conformance==2.*' x402conf facilitator --start '<FACILITATOR_COMMAND>' --url {SERVICE}"),
    ("a route asked with POST", report("resource-402", SHOP, "P1", {"method": "POST", "body": True}),
     f"npx -y x402-conformance-svm@2 resource --url {SHOP} --method POST --body <BODY_FILE> "
     "--operator-permission '<PERMISSION>'"),
]
# a shop started on this machine whose paid route takes another method than GET: the Action has a place for both
ROUTE = "http://127.0.0.1:4020/report"
PROBED = [report("resource-server", ROUTE, "R0", {"method": "POST", "body": True, "all": True, "started": True}),
          report("resource-server", ROUTE, "R0", {"method": "put"}),
          report("resource-server", ROUTE + "?key=1", "R0", {"method": "POST"})]
# what a stranger could write into a report: none of it gets into a file that runs in somebody's CI
HOSTILE = [report("mcp-tool", MCP, "X2", {"tool": "x; rm -rf ~", "paid": True}),
           report("mcp-tool", MCP + "$(id)", "X2", {"tool": "t", "paid": True}),
           report("facilitator", SERVICE + "/`id`", "F1"), report("resource-402", SHOP, "P1", {"method": "POST; id"}),
           report("resource-server", ROUTE, "R0", {"method": "POST\n; id"}),
           report("mcp-tool", MCP, "X2", {"tool": "a\nb", "paid": True, "arguments": "$(id)"})]


def python(doc: Any, gitlab: bool) -> Any:
    try:
        return list(CF.ci_file(doc, gitlab=gitlab))
    except CF.NoFile as e:
        return str(e)


class Files(unittest.TestCase):
    def test_python_writes_what_node_writes(self) -> None:
        several = {"mode": "resource-unpaid", "method": "POST", "results": [{"target": SHOP}, {"target": SHOP + "/2"}]}
        cases = [[doc, gitlab] for doc in [*(d for _, d, _ in CASES), *PROBED, *HOSTILE, several] for gitlab in (False, True)]
        script = ("const [m, c] = process.argv.slice(1); const { ciFile, NoFile } = await import(m);"
                  "const one = ([d, gitlab]) => { try { const r = ciFile(d, { gitlab }); return [r.text, r.left]; }"
                  " catch (e) { if (!(e instanceof NoFile)) throw e; return e.message; } };"
                  "console.log(JSON.stringify(JSON.parse(c).map(one)));")
        module = "file://" + os.path.join(ROOT, "ts", "dist", "src", "ci-file.js")
        p = subprocess.run(["node", "--input-type=module", "-e", script, module, json.dumps(cases)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        for (doc, gitlab), node in zip(cases, json.loads(p.stdout), strict=True):
            self.assertEqual(python(doc, gitlab), node, (doc.get("kind"), gitlab))
        text, left = CF.ci_file(several)   # one command, one address: the first of two is not taken for both
        self.assertNotIn(SHOP, text)
        self.assertIn("PAID_URL", left)
        for name, doc, command in CASES:
            with self.subTest(name):
                text, left = CF.ci_file(doc)
                (job,) = yaml.safe_load(text)["jobs"].values()
                self.assertIn(command, job["steps"][-1]["run"])
                self.assertEqual([n for n in left if f"<{n}>" not in text], [])
                with self.assertRaisesRegex(CF.NoFile, "Put the command itself into a job of your own: ") as no:
                    CF.ci_file(doc, gitlab=True)
                self.assertTrue(str(no.exception).endswith(command), str(no.exception))
        for doc in HOSTILE:
            said = str(python(doc, False)) + str(python(doc, True))
            for bad in ("rm -rf", "$(id)", "`id`", "; id", "a\nb", "a\\nb"):
                self.assertNotIn(bad, said)

    def test_a_probe_with_another_method_than_get_gets_the_action_with_that_method(self) -> None:
        def given(text: str) -> dict[str, str]:
            (job,) = yaml.safe_load(text)["jobs"].values()
            return dict(job["steps"][-1]["with"])

        both, no_body, no_address = PROBED
        text, left = CF.ci_file(both)
        self.assertEqual(given(text), {"resource-url": ROUTE, "resource-method": "POST", "resource-body": "<BODY_FILE>",
                                       "start": "<START_COMMAND>", "all": "true"})
        self.assertEqual(left, ["DEFAULT_BRANCH", "INSTALL_COMMAND", "START_COMMAND", "BODY_FILE"])
        with open(os.path.join(ROOT, "action.yml"), encoding="utf-8") as f:
            self.assertLessEqual(set(given(text)), set(yaml.safe_load(f)["inputs"]))
        self.assertEqual(given(CF.ci_file(no_body)[0]), {"resource-url": ROUTE, "resource-method": "PUT",
                                                         "start": "<START_COMMAND>", "all": "true"})
        text, left = CF.ci_file(no_address)
        self.assertIn("LOCAL_ROUTE_URL", left)
        self.assertNotIn("GET", text, "nobody is told to give a GET route")
        # a GET shop's file is the one of before, whether its report names the method or not
        get = CF.ci_file(report("resource-server", ROUTE, "R0"))
        self.assertEqual(CF.ci_file(report("resource-server", ROUTE, "R0", {"method": "GET"})), get)
        self.assertNotIn("resource-method", get[0])
        # GitLab's template has no place for a method: the command itself
        for doc, flags in ((both, " --method POST --body <BODY_FILE>"), (no_body, " --method PUT")):
            with self.assertRaises(CF.NoFile) as no:
                CF.ci_file(doc, gitlab=True)
            self.assertTrue(str(no.exception).endswith(
                f"npx -y x402-conformance-svm@2 probe --resource {ROUTE}{flags} --start '<START_COMMAND>' --all"), no.exception)

    def test_only_the_tests_that_held_the_old_kinds_changed(self) -> None:
        # the kinds of before give the files of before: the templates that stood are the ones that stand
        self.assertEqual(list(CF.DATA["templates"]["github"])[:5],
                         ["resource-server", "resource-402", "facilitator-supported", "self-test", "client"])
        self.assertEqual(list(CF.DATA["templates"]["gitlab"]), ["resource-server", "resource-402"])
        for kind in ("resource-server", "resource-402", "facilitator-supported", "self-test", "client"):
            self.assertNotIn("<COMMAND_LINE>", CF.DATA["templates"]["github"][kind])


if __name__ == "__main__":
    unittest.main()
