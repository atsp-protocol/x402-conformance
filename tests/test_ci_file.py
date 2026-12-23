"""XC-375: from a report of a run to the file that repeats the same kind of run in the project's own CI."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from x402conf import ci_file as CF
from x402conf import cli

ROOT = Path(__file__).resolve().parents[1]
ACTION = "atsp-protocol/x402-conformance@v2"
PAID = "https://api.example.com/v1/report"
KINDS = {"resource-server": "http://127.0.0.1:4020/paid", "resource-402": PAID,
         "facilitator-supported": "https://facilitator.example.com", "self-test": "reference"}

FAMILY = {"resource-server": "R", "resource-402": "P", "facilitator-supported": "S", "self-test": "F"}


def report(kind: str = "resource-402", target: str | None = None, **more: Any) -> dict[str, Any]:
    return {"schema": "x402-conformance.report/1", "kind": kind, "via": "cli-py",
            "target": KINDS[kind] if target is None else target,
            "results": [
        {"check": f"{FAMILY[kind]}4 crumb-of-a-check", "pass": False, "status": "fail", "severity": "error",
         "detail": {"error": "crumb-of-a-finding"}},
        {"check": f"{FAMILY[kind]}1 crumb", "pass": True, "status": "pass", "severity": "error", "detail": {}}],
        "summary": {"checks": 2, "failed": 1, "failed_ids": ["P4"]}, **more}


def load(text: str) -> dict[str, Any]:
    import yaml
    doc = yaml.safe_load(text)
    assert isinstance(doc, dict)
    return doc


def value(expression: str, ctx: dict[str, dict[str, str]]) -> str:
    """The few expressions action.yml uses: one member, or comparisons of members with a text, joined by ||. Others raise."""
    if m := re.fullmatch(r"(inputs|github)\.([\w-]+)", expression):
        return ctx[m[1]][m[2]]
    out = False
    for part in expression.split(" || "):
        m = re.fullmatch(r"(inputs|github)\.([\w-]+) (==|!=) '([^']*)'", part)
        if not m:
            raise AssertionError(f"this test doesn't know the expression {expression!r}")
        out = out or (ctx[m[1]][m[2]] == m[4]) == (m[3] == "==")
    return "true" if out else "false"


def filled(text: Any, ctx: dict[str, dict[str, str]]) -> str:
    return re.sub(r"\$\{\{ (.*?) \}\}", lambda m: value(m[1], ctx), str(text))


def step(text: str) -> dict[str, str]:
    """What the file hands to the suite's Action."""
    (job,) = load(text)["jobs"].values()
    (given,) = (s["with"] for s in job["steps"] if s.get("uses") == ACTION)
    return dict(given)


class CiFile(unittest.TestCase):
    def test_a_report_of_a_run_becomes_a_workflow_that_repeats_the_same_kind_of_run(self) -> None:
        wants = {"resource-server": {"resource-url": KINDS["resource-server"], "start": "<START_COMMAND>"},
                 "resource-402": {"resources": PAID, "offline": "false"},
                 "facilitator-supported": {"facilitators": KINDS["facilitator-supported"], "offline": "false"},
                 "self-test": {"offline": "true"}}
        schema = json.loads((ROOT / "corpus/report.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(set(wants), set(schema["properties"]["kind"]["enum"]))
        for kind, given in wants.items():
            with self.subTest(kind=kind):
                self.assertEqual(step(CF.ci_file(report(kind))[0]), given)
        # what the commands print is read as well: several addresses, and the suite's own self-test
        two = {"mode": "resource-GET-only", "results": [{"target": PAID}, {"target": PAID + "/2"}, {"target": PAID}]}
        self.assertEqual(step(CF.ci_file(two)[0])["resources"], f"{PAID} {PAID}/2")
        live = {"mode": "live-GET-only", "results": [{"target": "https://f.example"}]}
        self.assertEqual(step(CF.ci_file(live)[0])["facilitators"], "https://f.example")
        self.assertEqual(step(CF.ci_file({"results": {"reference": []}})[0]), {"offline": "true"})
        # and what is no such run gives no file
        for doc, why in (([], "no report"), ({}, "no report"), ({**report(), "kind": "x"}, "kind"),
                         ({"mode": "resource-advertised", "results": []}, "ADVERTISED.md"),
                         (report(evidence={"options": {"method": "POST"}}), "another method"),
                         ({**two, "method": "POST"}, "another method")):
            with self.assertRaisesRegex(CF.NoFile, why):
                CF.ci_file(doc)

        # the report of another run gets none: its file would show a green tick that says nothing about what the report is of
        def of(kind: str, *checks: str, **more: Any) -> dict[str, Any]:
            return {**report(kind), "results": [{"check": f"{c} x", "pass": True} for c in checks], **more}

        others = {"a client": of("self-test", "C1", "C12"), "a client that crashed": of("self-test", subject="client"),
                  "a discovery API": of("facilitator-supported", "D1"), "an agent": of("resource-402", "G1"),
                  "an MCP tool": of("resource-402", "P3", "X1"), "the demo": of("self-test", "R1"),
                  "upto": of("resource-server", "U1")}
        for name, doc in others.items():
            for gitlab in (False, True):
                with self.subTest(name=name), self.assertRaises(CF.NoFile):
                    CF.ci_file(doc, gitlab=gitlab)
        CF.ci_file(report("self-test", PAID))   # a self-test names no address, whatever its report says
        for doc in (of("resource-402", "P1", "R16a", "R24"), of("self-test", "F1", "S5"), of("resource-server", "R0", "R11a")):
            CF.ci_file(doc)
        with self.assertRaisesRegex(CF.NoFile, "another method"):   # as the Node command writes it down
            CF.ci_file(of("resource-402", "P1", provenance={"run": {"options": {"method": "POST"}}}, evidence="x"))

    def test_the_file_passes_the_templates_own_rules_and_its_steps_run_green_on_the_fixture(self) -> None:
        template = (ROOT / "agent/templates/github-actions.yml").read_text(encoding="utf-8")
        first = CF.DATA["templates"]["github"]["resource-server"]
        self.assertEqual(first.split("\n", 1)[1], template.split("\n", 1)[1],
                         "the adoption workflow's own template, but for its first line")
        ts = (ROOT / "ts/src/ci-file-data.ts").read_text(encoding="utf-8")
        self.assertEqual(json.loads(ts[ts.index("= {") + 2:].rstrip().rstrip(";")), CF.DATA)
        inputs, base = load((ROOT / "action.yml").read_text(encoding="utf-8"))["inputs"], load(template)
        for kind in KINDS:
            text = CF.ci_file(report(kind))[0]
            doc = load(text)
            for same in ("name", True, "permissions"):
                self.assertEqual(doc[same], base[same])
            self.assertEqual(doc["permissions"], {"contents": "read"})
            for word in ("secrets.", "${{", "id-token", "write"):
                self.assertNotIn(word, text)
            self.assertLessEqual(set(step(text)), set(inputs), "inputs the Action has")
        node = shutil.which("node")
        self.assertTrue(node and (ROOT / "ts/dist/example/server.js").exists(), "node and the built suite are needed")
        for fault, want in (("", 0), ("serve_on_any_settle", 1)):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                text = CF.ci_file(report("resource-server", "http://127.0.0.1:4731/paid"))[0]
                serve = f"env PORT=4731 EXAMPLE_FAULT={fault} node {ROOT}/ts/dist/example/server.js"
                for name, value in (("DEFAULT_BRANCH", "main"), ("INSTALL_COMMAND", "true"), ("START_COMMAND", serve)):
                    text = text.replace(f"<{name}>", value)
                self.assertEqual(self.run_steps(load(text), Path(tmp), str(node)), want)

    def run_steps(self, doc: dict[str, Any], tmp: Path, node: str) -> int:
        """The file's steps in order; the suite's Action from action.yml, with the Node that is here and no download."""
        action = load((ROOT / "action.yml").read_text(encoding="utf-8"))
        (tmp / "x402c-node/bin").mkdir(parents=True)
        os.symlink(node, tmp / "x402c-node/bin/node")
        env = {**os.environ, "RUNNER_TEMP": str(tmp), "GITHUB_ACTION_PATH": str(ROOT),
               "GITHUB_STEP_SUMMARY": str(tmp / "summary.md")}
        (job,) = doc["jobs"].values()
        for s in job["steps"]:
            if "run" in s:
                subprocess.run(["bash", "-e", "-c", s["run"]], cwd=tmp, check=True, env=env)
            elif s["uses"] == ACTION:
                given = {k: str(v.get("default") or "") for k, v in action["inputs"].items()} | s["with"] | {"offline": "false"}
                ctx = {"inputs": given, "github": {"action_path": str(ROOT), "token": ""}}
                for a in action["runs"]["steps"]:
                    named = str(a.get("name"))
                    if not named.startswith(("Python 3.10+", "Resource-server checks", "SARIF and JUnit", "Summary")):
                        continue
                    self.assertEqual(value(a["if"], ctx) if "if" in a else "true", "true", named)
                    more = {k: filled(v, ctx) for k, v in (a.get("env") or {}).items()}
                    p = subprocess.run(["bash", "-eo", "pipefail", "-c", a["run"]], cwd=tmp, env={**env, **more},
                                       capture_output=True, text=True, timeout=120)
                    if named == "Summary":
                        last = (tmp / "summary.md").read_text(encoding="utf-8").strip().splitlines()[-1]
                        self.assertEqual(last, cli.CI_LINE)
                        return p.returncode
                    self.assertEqual(p.returncode, 0, p.stderr[-800:])
            else:
                self.assertEqual(s["uses"], "actions/checkout@v4")
        self.fail("the Action's summary step was not reached")

    def test_what_the_report_cannot_know_is_left_as_a_named_placeholder_with_its_rule(self) -> None:
        declared = json.loads((ROOT / "agent/adopt.json").read_text(encoding="utf-8"))["placeholders"]
        for name in ("INSTALL_COMMAND", "START_COMMAND", "LOCAL_PAID_URL"):
            self.assertEqual(CF.DATA["rules"][name], declared[name]["resolve"]["rule"], "the rule of the adoption workflow")
        for kind, want in (("resource-server", ["DEFAULT_BRANCH", "INSTALL_COMMAND", "START_COMMAND"]),
                           ("resource-402", ["DEFAULT_BRANCH"]), ("self-test", ["DEFAULT_BRANCH"])):
            text, left = CF.ci_file(report(kind))
            self.assertEqual(left, want)
            for name in left:
                self.assertIn(f"#   {name}: {CF.DATA['rules'][name]}\n", text)
                self.assertIn(f"<{name}>", text)
        # an address the CI can't reach, one that may hold a key, and one that is no plain address stay out
        for bad in ("http://127.0.0.1:4020/paid", "https://localhost/paid",
                    "https://127.0.0.1/paid", PAID + "?key=crumb",
                    PAID + "#crumb",
                    "https://user:crumb@a.example/", "ftp://a.example/", "https://a.example/$(crumb)", "https://a.example/`crumb`",
                    "https://a.example/ --crumb", "https://a.example/\ncrumb: 1", "https://a.example/${{ crumb }}",
                    "https://a.example/<crumb>",
                    "https://a.example/a\"crumb", "https://a.example/a'crumb", "https://a.example/a;crumb",
                    "https://a.example/*crumb", "https://a.example/v2/crumb4567890123456789/quote",
                    "https://a.example/0x209693Bc6afc0C5328bA36FaF03C514EF312287Ccrumb1", ""):
            for gitlab in (False, True):
                text, left = CF.ci_file(report("resource-402", bad), gitlab=gitlab)
                self.assertIn("PAID_URL", left, bad)
                self.assertNotIn("crumb", text)
        for good in (PAID + "/quarterly-report-2026-12-23-final", PAID + "/0x209693Bc6afc0C5328bA36FaF03C514EF312287C/quote"):
            self.assertEqual(step(CF.ci_file(report("resource-402", good))[0])["resources"], good)
        mixed = {"mode": "resource-GET-only", "results": [{"target": PAID}, {"target": PAID + "?key=crumb"}]}
        self.assertIn("PAID_URL", CF.ci_file(mixed)[1], "one that can't be taken is not left out in silence")
        for bad in ("https://a.example/paid", "http://127.0.0.1:4020/paid?x=crumb", "http://127.evil.example/crumb"):
            self.assertIn("LOCAL_PAID_URL", CF.ci_file(report("resource-server", bad))[1])

    def test_nothing_of_the_reports_results_is_in_the_file(self) -> None:
        for kind in KINDS:
            for gitlab in (False, True):
                if gitlab and kind not in CF.DATA["templates"]["gitlab"]:
                    continue
                bad = report(kind, links={"x": "crumb"}, error="crumb", version="crumb", run_at="crumb",
                             buyer_facts={"x": "crumb"}, evidence={"options": {"crumb": "crumb"}, "target": "crumb"})
                text = CF.ci_file(bad, gitlab=gitlab)[0]
                self.assertNotIn("crumb", text)
                self.assertNotRegex(text, r"\b[PRSF]\d|\bfail")
                self.assertEqual(text, CF.ci_file({**bad, "results": [], "summary": {}}, gitlab=gitlab)[0])

    def test_every_report_a_person_reads_ends_with_the_one_line_and_a_json_report_carries_the_pointer_and_stays_one_document(  # noqa: E501
            self) -> None:
        for failed in (True, False):
            checks = [{"check": "P1 x", "pass": not failed, "severity": "error", "detail": {}}]
            rep = cli.make_report("resource-402", PAID, checks)
            self.assertEqual(cli.funnel_footer(rep).splitlines()[-1], cli.CI_LINE)
            self.assertEqual(rep["links"]["ci_file"], cli.LINKS["ci_file"])
        # a run no file repeats says that in the same place, and leads nobody to a refusal
        for rep in (cli.make_report("self-test", "x", [{"check": "C1 x", "pass": True, "severity": "error", "detail": {}}]),
                    cli.make_report("resource-402", PAID, [], options={"method": "POST"})):
            self.assertEqual(cli.funnel_footer(rep).splitlines()[-1], cli.CI_NONE)
        self.assertIn(f'CI_NONE = "{cli.CI_NONE}"', (ROOT / "ts/src/report.ts").read_text(encoding="utf-8"))
        self.assertIn("x402conf ci-file --from", cli.CI_LINE)
        for rel in ("ts/src/report.ts", "ts/src/corpus.ts"):
            self.assertIn("CI_LINE", (ROOT / rel).read_text(encoding="utf-8"))
        self.assertIn(f'CI_LINE = "{cli.CI_LINE}"', (ROOT / "ts/src/report.ts").read_text(encoding="utf-8"))
        # the pointer leads to a section that is there and names the command
        path, anchor = cli.LINKS["ci_file"].split("/blob/main/", 1)[1].split("#")
        page = (ROOT / path).read_text(encoding="utf-8")
        heading = next(x for x in page.splitlines() if x.startswith("## ") and x[3:].lower().replace(" ", "-") == anchor)
        self.assertIn("ci-file --from", page.split(heading + "\n", 1)[1].split("\n## ", 1)[0])
        # a run on a server of our own: one JSON document on stdout, the line last on stderr; and that output gives a file
        server, base = cli._demo_server(None)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(["resource", base + "/paid"])
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["links"]["ci_file"], cli.LINKS["ci_file"])
        self.assertIn(cli.CI_LINE, err.getvalue().splitlines())
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "r.json")
            Path(path).write_text(out.getvalue(), encoding="utf-8")
            text, said = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(text), contextlib.redirect_stderr(said):
                self.assertEqual(cli.main(["ci-file", "--from", path]), 0)
            self.assertEqual(step(text.getvalue()), {"resources": "<PAID_URL>", "offline": "false"})
            self.assertIn("still to fill in: DEFAULT_BRANCH, PAID_URL", said.getvalue())
            for raw in ("{", "[]", "[" * 100_000, ""):
                Path(path).write_text(raw, encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()) as none, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual((cli.main(["ci-file", "--from", path]), none.getvalue()), (2, ""), raw[:9])

    def test_gitlab_gives_the_gitlab_job_from_the_same_report(self) -> None:
        shown = (ROOT / "ts/ci/gitlab/x402-conformance.gitlab-ci.yml").read_text(encoding="utf-8")
        for kind, want in (("resource-server", {"X402_RESOURCE_URL": KINDS["resource-server"],
                                                "X402_START": "<INSTALL_COMMAND> && <START_COMMAND>"}),
                           ("resource-402", {"X402_RESOURCES": PAID})):
            doc = load(CF.ci_file(report(kind), gitlab=True)[0])
            self.assertEqual(doc["x402-conformance"]["variables"], want)
            (from_,) = doc["include"]
            self.assertIn(from_["remote"], shown, "the address the GitLab template itself gives")
            for name in want:
                self.assertIn(name, shown)
        for kind in ("facilitator-supported", "self-test"):
            with self.assertRaisesRegex(CF.NoFile, "GitLab template has no such run"):
                CF.ci_file(report(kind), gitlab=True)


if __name__ == "__main__":
    unittest.main()
