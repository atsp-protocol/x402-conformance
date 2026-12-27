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
        wants = {"resource-server": {"resource-url": KINDS["resource-server"], "start": "<START_COMMAND>",
                                     "all": "true"},
                 "resource-402": {"resources": PAID, "offline": "false"},
                 "facilitator-supported": {"facilitators": KINDS["facilitator-supported"], "offline": "false"},
                 "self-test": {"offline": "true"}}
        schema = json.loads((ROOT / "corpus/report.schema.json").read_text(encoding="utf-8"))
        # XC-470: the kinds grew by a paid tool's; a payment service's report and one of a POST route get a file too
        self.assertEqual({*wants, "client", "facilitator", "mcp-tool"}, set(schema["properties"]["kind"]["enum"]))
        service = CF.ci_file({**report("self-test"), "kind": "facilitator", "target": "http://127.0.0.1:4022"})[0]
        self.assertIn("x402conf facilitator --start '<FACILITATOR_COMMAND>' --url http://127.0.0.1:4022", service)
        with self.assertRaisesRegex(CF.NoFile, "a kind this command doesn't know"):
            CF.ci_file({**report("self-test"), "kind": "a kind nobody has"})
        # a buyer's run is no input of the Action: it's a command of its own, with the two options that change what it grades
        sol = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
        for options, flags in (({}, ""), ({"returns_response": True, "network": sol}, f" --network {sol} --returns-response"),
                               ({"network": "x; rm -rf /", "returns_response": "yes"}, "")):
            # the second kind is how such a run was written until 2.1.0
            for kind, more in (("client", {}), ("self-test", {"subject": "client"})):
                doc = {**report("self-test"), "kind": kind, "results": [{"check": "C1 x", "pass": True}], **more,
                       "provenance": {"run": {"options": options}}}
                (job,) = load(CF.ci_file(doc)[0])["jobs"].values()
                self.assertEqual(job["steps"][-1]["run"],
                                 f"npx -y x402-conformance-svm@2 client{flags} --start '<CLIENT_COMMAND>'")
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
                         ({"mode": "resource-advertised", "results": []}, "ADVERTISED.md")):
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
        # a route asked with POST: the command with its method, as either language writes the method down (XC-470)
        for doc in (of("resource-402", "P1", provenance={"run": {"options": {"method": "POST"}}}, evidence="x"),
                    report(evidence={"options": {"method": "POST"}}), {**two, "method": "POST"}):
            self.assertIn(" resource --url ", CF.ci_file(doc)[0])
            self.assertIn(" --method POST ", CF.ci_file(doc)[0])

    def test_a_shops_file_gives_again_what_its_run_was_given(self) -> None:
        """481 (e): the fresh job asks the same thing. A POST shop that was asked by GET there would be red for nothing."""
        def of(**options: Any) -> dict[str, Any]:
            return report("resource-server", provenance={"run": {"options": {"all": True, "started": True, **options}}})
        plain = step(CF.ci_file(of())[0])
        cases: tuple[tuple[dict[str, Any], dict[str, Any], str], ...] = (
            ({"facilitator_env": ["PAY_URL", "B2"]}, {"facilitator-env": "PAY_URL B2"},
             "--facilitator-env PAY_URL --facilitator-env B2 "),
            ({"facilitator_is": True, "let_out": True}, {"facilitator-is": "<PAYMENT_SERVICE_URL>", "let-out": "<LET_OUT>"},
             "--facilitator-is <PAYMENT_SERVICE_URL> --let-out <LET_OUT> "),
            ({"network": "eip155:84532", "offers": ["eip155:31337"]}, {"network": "eip155:84532", "offers": "eip155:31337"},
             "--network eip155:84532 --offers eip155:31337 "),
            ({"cheap": "http://127.0.0.1:4020/a", "expensive": "http://127.0.0.1:4020/b"},
             {"binding-cheap-url": "http://127.0.0.1:4020/a", "binding-expensive-url": "http://127.0.0.1:4020/b"},
             "--cheap http://127.0.0.1:4020/a --expensive http://127.0.0.1:4020/b "),
            ({"one_route": True, "pays_for_a_time": True}, {"one-route": "true", "pays-for-a-time": "true"},
             "--pays-for-a-time --one-route "),
            ({"private_goods": True, "sign_in_opens_the_path": True},
             {"private-goods": "true", "sign-in-opens-the-path": "true"}, "--private-goods --sign-in-opens-the-path "),
            ({"goods_from": "120"}, {"goods-from": 120}, "--goods-from 120 "))
        inputs = load((ROOT / "action.yml").read_text(encoding="utf-8"))["inputs"]
        for options, given, flags in cases:
            with self.subTest(options=options):
                text, left = CF.ci_file(of(**options))
                self.assertEqual(step(text), {**plain, **given})
                self.assertLessEqual(set(given), set(inputs), "inputs the Action has")
                self.assertEqual("one paid route alone?" in text, not {"one_route", "cheap"} & set(options))
                self.assertIn(f"--start \"$X402_START\" --all {flags}--out", CF.ci_file(of(**options), gitlab=True)[0])
                for name in ("PAYMENT_SERVICE_URL", "LET_OUT"):
                    self.assertEqual(name in left, f"<{name}>" in str(given))
                    self.assertEqual(f"#   {name}: " in text, name in left, "its head says how it is found")
        # a report may come from anybody: what has not its form is named, and never taken over
        for options, flag in (({"facilitator_env": ["A; curl x"]}, "--facilitator-env"),
                              ({"facilitator_env": "A\nB: c"}, "--facilitator-env"),
                              ({"network": "eip155:8453"}, "--network"), ({"offers": ["eip155:1 --x"]}, "--offers"),
                              ({"offers": []}, "--offers"), ({"cheap": "http://127.0.0.1/a$(x)"}, "--cheap"),
                              ({"cheap": "https://a.example/x"}, "--cheap"), ({"one_route": "true"}, "--one-route"),
                              ({"goods_from": "12;x"}, "--goods-from"),
                              ({"executed": "http://127.0.0.1/${{ secrets.X }}"}, "--executed"),
                              ({"location_is_the_goods": True}, "--location-is-the-goods"),
                              ({"by_query": "x"}, "--by-query")):
            for gitlab in (False, True):
                with self.subTest(options=options, gitlab=gitlab):
                    text = CF.ci_file(of(**options), gitlab=gitlab)[0]
                    self.assertEqual([x.strip() for x in text.splitlines() if "not taken over from your run" in x],
                                     [CF.DATA["shop"]["left_out"]["gitlab" if gitlab else "github"].strip() + " " + flag])
                    for part in ("curl", "8453", "$(x)", "a.example", "secrets", "eip155:1 "):
                        self.assertNotIn(part, text)
                    if not gitlab:
                        self.assertEqual(step(text), plain)
        # a shop asked by POST is handed the same, beside its method and its body
        posted = step(CF.ci_file(of(method="POST", body=True, facilitator_env=["PAY_URL"], one_route=True))[0])
        self.assertEqual({k: posted[k] for k in ("resource-method", "resource-body", "facilitator-env", "one-route", "all")},
                         {"resource-method": "POST", "resource-body": "<BODY_FILE>", "facilitator-env": "PAY_URL",
                          "one-route": "true", "all": "true"})
        with self.assertRaisesRegex(CF.NoFile, "--all --facilitator-env PAY_URL --one-route # not taken over .*: --executed$"):
            CF.ci_file(of(method="POST", body=True, facilitator_env=["PAY_URL"], one_route=True, executed="x"), gitlab=True)
        self.assertEqual(CF.ci_file(of(network="auto"))[0], CF.ci_file(of())[0])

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
        # XC-464: the file asks for every check that fits a shop, and the stock example fails some of the long ones
        for example, fault, want in (("hardened-server", "", 0), ("server", "", 1), ("server", "serve_on_any_settle", 1)):
            with self.subTest(example=example, fault=fault), tempfile.TemporaryDirectory() as tmp:
                text = CF.ci_file(report("resource-server", "http://127.0.0.1:4731/paid"))[0]
                serve = f"env PORT=4731 EXAMPLE_FAULT={fault} node {ROOT}/ts/dist/example/{example}.js"
                for name, value in (("DEFAULT_BRANCH", "main"), ("INSTALL_COMMAND", "true"), ("START_COMMAND", serve)):
                    text = text.replace(f"<{name}>", value)
                code, said = self.run_steps(load(text), Path(tmp), str(node))
                self.assertEqual(code, want, said)

    def run_steps(self, doc: dict[str, Any], tmp: Path, node: str) -> tuple[int, str]:
        """The code of the file's steps in order, and what they said; the suite's Action from action.yml, with the Node that
        is here and no download."""
        action = load((ROOT / "action.yml").read_text(encoding="utf-8"))
        (tmp / "x402c-node/bin").mkdir(parents=True)
        os.symlink(node, tmp / "x402c-node/bin/node")
        env = {**os.environ, "RUNNER_TEMP": str(tmp), "GITHUB_ACTION_PATH": str(ROOT),
               "PAY_TO_SOLANA": "2tTRG2oR3k7qkSNHqb7WjJAuFrKuL74ZAnodD6wtoz5N",   # an address for the example server
               "GITHUB_STEP_SUMMARY": str(tmp / "summary.md")}
        (job,) = doc["jobs"].values()
        for s in job["steps"]:
            if "run" in s:
                subprocess.run(["bash", "-e", "-c", s["run"]], cwd=tmp, check=True, env=env)
            elif s["uses"] == ACTION:
                given = {k: str(v.get("default") or "") for k, v in action["inputs"].items()} | s["with"] | {"offline": "false"}
                ctx = {"inputs": given, "github": {"action_path": str(ROOT), "token": ""}}
                said = ""
                for a in action["runs"]["steps"]:
                    named = str(a.get("name"))
                    if not named.startswith(("Python 3.10+", "Resource-server checks", "SARIF and JUnit", "Summary")):
                        continue
                    self.assertEqual(value(a["if"], ctx) if "if" in a else "true", "true", named)
                    more = {k: filled(v, ctx) for k, v in (a.get("env") or {}).items()}
                    p = subprocess.run(["bash", "-eo", "pipefail", "-c", a["run"]], cwd=tmp, env={**env, **more},
                                       capture_output=True, text=True, timeout=120)
                    said += f"\n== {named}: rc {p.returncode}\n{p.stderr[:600]}\n...\n{p.stderr[-1500:]}"
                    if named == "Summary":
                        last = (tmp / "summary.md").read_text(encoding="utf-8").strip().splitlines()[-1]
                        self.assertEqual(last, cli.CI_LINE)
                        return p.returncode, said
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
        rep = cli.make_report("self-test", "x", [{"check": "C1 x", "pass": True, "severity": "error", "detail": {}}])
        self.assertEqual(cli.funnel_footer(rep).splitlines()[-1], cli.CI_NONE)
        posted = cli.make_report("resource-402", PAID, [], options={"method": "POST"})   # it has a file since XC-470
        self.assertEqual(cli.funnel_footer(posted).splitlines()[-1], cli.CI_LINE)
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
                                                "X402_START": "<START_COMMAND>"}),
                           ("resource-402", {"X402_RESOURCES": PAID})):
            doc = load(CF.ci_file(report(kind), gitlab=True)[0])
            self.assertEqual(doc["x402-conformance"]["variables"], want)
            (from_,) = doc["include"]
            self.assertIn(from_["remote"], shown, "the address the GitLab template itself gives")
            for name in want:
                self.assertIn(name, shown)
        # XC-464: the server's start command is run again after each end, so the install is no part of it
        job = load(CF.ci_file(report("resource-server"), gitlab=True)[0])["x402-conformance"]
        self.assertEqual(job["before_script"], ["<INSTALL_COMMAND>"])
        self.assertIn(' --start "$X402_START" --all ', job["script"][-1])
        for kind in ("facilitator-supported", "self-test"):
            with self.assertRaisesRegex(CF.NoFile, "GitLab template has no such run"):
                CF.ci_file(report(kind), gitlab=True)


if __name__ == "__main__":
    unittest.main()
