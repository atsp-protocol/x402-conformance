"""XC-373: every CI system and stack the docs name goes green from our template the first time.

Table holds the table, the workflow, the one issue and the small projects, and starts nothing. Runs starts the containers of
every row (Docker is needed: a missing one fails, never skips), so CI runs it and a laptop need not."""
from __future__ import annotations

import copy
import http.server
import json
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import first_time as FT  # noqa: E402

FIXTURES = ROOT / "docs/ci/fixtures"
R = [{"check": f"R{n} x", "pass": True, "detail": {}} for n in range(11)]
R0_RED = {"results": [{"check": "R0 x", "pass": False, "detail": {"status": 200}}]}


def bad_words(name: str, text: str) -> list[str]:
    """What no fixture may hold. A lock file's packages come from the npm registry and nowhere else."""
    out = []
    if name.endswith("package-lock.json"):
        hosts = {re.sub(r"^https?://([^/]+).*", r"\1", str(p["resolved"])) for p in json.loads(text)["packages"].values()
                 if "resolved" in p}
        return [f"a package from {h}" for h in sorted(hosts - {"registry.npmjs.org"})]
    for host in re.findall(r"(?i)\b(?:https?|wss?)://([^/\s\"'`:<>]+)", text):
        if host not in ("127.0.0.1", "localhost"):
            out.append(f"the address of {host}")
    if re.search(r"(?i)\b(0x)?[0-9a-f]{64}\b", text) and "sha256:" not in text:
        out.append("64 hex digits, the shape of a private key")
    if re.search(r"\b[1-9A-HJ-NP-Za-km-z]{86,88}\b", text):
        out.append("the shape of a Solana secret key")
    named = r"(?i:(secret|private_?key|api_?key|mnemonic|password)\s*[:=]\s*['\"]\w)"
    if re.search(r"-----BEGIN|\bsk_(live|test)_|\bgh[pousr]_\w{20}|" + named, text):
        out.append("a key or a secret")
    return out


class Table(unittest.TestCase):
    def test_every_ci_system_and_stack_the_docs_name_has_a_row_and_every_row_is_named_in_the_docs(self) -> None:
        self.assertEqual(FT.problems(ROOT), [])
        doc = FT.table(ROOT)
        text = FT.pages(ROOT, doc)
        for name in {r["name"] for r in doc["rows"].values()}:   # both ways: a pattern that sees nothing, or all, is found
            less = copy.deepcopy(doc)
            less["rows"] = {k: r for k, r in doc["rows"].items() if r["name"] != name}
            self.assertEqual(FT.name_problems(less, text), [f"{name}: the docs name it and it has no row"])
            gone = re.sub(doc["looked_for"]["names"][name], "", text)
            self.assertEqual(FT.name_problems(doc, gone), [f"{name}: it has a row and the docs don't name it"])
        self.assertEqual(FT.name_problems(doc, text + "\nand on Fastify"), ["Fastify: the docs name it and it has no row"])
        self.assertEqual(FT.named_in(doc["looked_for"]["names"], "Next: the origin, once drone-like"), set())
        self.assertEqual({r["how"] for r in doc["rows"].values()}, set(FT.HOW))
        with_kit = {r["name"]: r["project"] for r in doc["rows"].values() if r["project"].startswith("kits/")}
        self.assertEqual(with_kit, {"Express": "kits/express", "Hono": "kits/hono", "FastAPI": "kits/fastapi",
                                    "Flask": "kits/python"})
        for r in doc["images"].values():
            self.assertRegex(r["image"], r"@sha256:[0-9a-f]{64}$|^ghcr\.io/atsp-protocol/x402-conformance:2$")
        import yaml
        for key, r in doc["rows"].items():                       # the language a template sets up is the container's own
            if r["how"] == "template" and "gitlab" not in key:
                steps = [s for j in yaml.safe_load(FT.filled(ROOT, r))["jobs"].values() for s in j.get("steps", [])]
                for used in {str(s.get("uses", "")).split("@")[0] for s in steps} & set(FT.SETUPS):
                    self.assertEqual(r["image"], {"node": "node", "python": "python", "go": "go"}[used.rsplit("-", 1)[1]], key)
        self.assertTrue(FT.line_of((ROOT / "docs/USING.md").read_text(encoding="utf-8")))

    def test_the_workflow_runs_every_row_weekly_and_on_a_change_with_contents_read_and_issues_write_only(self) -> None:
        import yaml
        text = (ROOT / ".github/workflows/first-time.yml").read_text(encoding="utf-8")
        w = yaml.safe_load(text)
        on = w[True]                                                       # YAML reads the key `on` as true
        self.assertRegex(on["schedule"][0]["cron"], r"^\d+ \d+ \* \* \d$")
        for event in ("push", "pull_request"):
            for path in ("agent/templates/**", "docs/ci/**", "kits/**", "ts/ci/**"):
                self.assertIn(path, on[event]["paths"], event)
        for r in FT.table(ROOT)["rows"].values():                          # no template or project outside the watched paths
            for rel in (r["template"], r["project"]):
                watched = any(rel.startswith(p[:-2]) if p.endswith("/**") else rel == p for p in on["push"]["paths"])
                self.assertTrue(watched, rel)
        self.assertEqual(on["push"]["paths"], on["pull_request"]["paths"])
        self.assertEqual(w["permissions"], {"contents": "read", "issues": "write"})
        self.assertEqual([j for j, v in w["jobs"].items() if "permissions" in v], [])
        runs = [s["run"] for s in w["jobs"]["first-time"]["steps"] if "run" in s]
        self.assertEqual([r for r in runs if "first_time.py" in r], ['python3 tools/first_time.py --suite "$SUITE" $ISSUE'])
        self.assertNotIn("--row", text)
        self.assertEqual(set(re.findall(r"secrets\.(\w+)", text)), {"GITHUB_TOKEN"})

    def test_a_red_run_opens_one_issue_and_never_a_second_while_it_is_open(self) -> None:
        issues: list[dict[str, Any]] = []
        seen: list[str] = []

        class GitHub(http.server.BaseHTTPRequestHandler):
            def answer(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
                seen.append(f"{self.command} {self.path.split('?')[0]}")
                out: Any = {}
                if self.command == "GET":
                    out = [i for i in issues if i["state"] == "open"]
                elif self.path.endswith("/issues"):
                    issues.append({**body, "number": len(issues) + 1, "state": "open"})
                elif self.command == "PATCH":
                    issues[int(self.path.rsplit("/", 1)[1]) - 1].update(body)
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = answer

            def log_message(self, *a: Any) -> None:
                return None

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api = FT.Issues("o/r", "t", f"http://127.0.0.1:{server.server_address[1]}")
        row = {"row": "hono", "planted": False, "result": "red", "why": "R3 failed", "seconds": 1}
        red, ok = ({"suite": "x", "ok": v, "runs": [row]} for v in (False, True))
        self.assertEqual([api.record(x) for x in (ok, red, red, ok, red)],
                         ["nothing to do", "opened", "commented", "closed", "opened"])
        self.assertEqual([i["state"] for i in issues], ["closed", "open"])
        self.assertEqual({tuple(i["labels"]) for i in issues}, {(FT.LABEL,)})
        self.assertIn("NOT OK: hono, as written: red: R3 failed", issues[0]["body"])
        self.assertTrue(all(s.split(" ")[1].startswith("/repos/o/r/issues") for s in seen))

    def test_no_fixture_holds_a_key_a_secret_or_the_address_of_a_live_service(self) -> None:
        made = {"node_modules", "__pycache__", ".next"}
        files = [p for p in FIXTURES.rglob("*") if p.is_file() and not made & set(p.parts)]
        self.assertGreater(len(files), 8)
        for p in [*files, ROOT / FT.TABLE]:
            self.assertEqual(bad_words(p.name, p.read_text(encoding="utf-8")), [], str(p.relative_to(ROOT)))
        server = (FIXTURES / "node/server.js").read_text(encoding="utf-8")
        for planted in ('fetch("https://api.example.com/x")', "const k = '" + "ab" * 32 + "'", 'api_key = "abc"', "5" * 88):
            self.assertNotEqual(bad_words("server.js", server + planted), [], planted[:20])
        lock = json.loads((FIXTURES / "node/package-lock.json").read_text(encoding="utf-8"))
        lock["packages"]["node_modules/x"] = {"resolved": "https://elsewhere.example/x.tgz"}
        self.assertNotEqual(bad_words("package-lock.json", json.dumps(lock)), [])


class Verdicts(unittest.TestCase):
    """An error is never a caught fault, and a run that graded nothing is never green."""
    row = {"fault": {"plant": "front", "check": "R0"}}

    def says(self, *a: Any) -> str:
        return FT.verdict(self.row, *a)[0]

    def test_a_run_is_green_only_when_every_check_was_graded_and_passed(self) -> None:
        self.assertEqual(self.says(False, 0, "", {"results": R}, ""), "green")
        self.assertEqual(self.says(False, 0, "", {"results": R[:4]}, ""), "error")
        self.assertEqual(self.says(False, 0, "", {"results": []}, ""), "error")
        self.assertEqual(self.says(False, 1, "Install", None, ""), "error")
        self.assertEqual(self.says(False, 1, "Summary", {"results": R}, ""), "error")
        self.assertEqual(self.says(False, 1, "Summary", {"results": [*R[1:], {"check": "R0 x", "pass": False}]}, ""), "red")

    def test_a_planted_run_is_red_only_for_its_own_reason(self) -> None:
        self.assertEqual(self.says(True, 1, "Summary", R0_RED, FT.PLANTED), "red")
        self.assertEqual(self.says(True, 1, "Summary", R0_RED, ""), "error")              # the app never asked for money
        self.assertEqual(self.says(True, 0, "", {"results": R}, FT.PLANTED), "green")              # the fault wasn't seen
        self.assertEqual(self.says(True, 1, "Install", None, FT.PLANTED), "error")
        other = {"results": [{"check": "R3 x", "pass": False, "detail": {}}]}
        self.assertEqual(self.says(True, 1, "Summary", other, FT.PLANTED), "error")
        gone = {"results": [{"check": "R0 x", "pass": False, "detail": {"status": 500}}]}
        self.assertEqual(self.says(True, 1, "Summary", gone, FT.PLANTED), "error")
        stopped = {"results": [{"check": "RX probe", "pass": False, "detail": {"error": "no answer within 60 s"}}]}
        self.assertEqual(self.says(True, 1, "Summary", stopped, FT.PLANTED), "error")

    def test_an_expression_or_a_step_it_does_not_know_stops_the_row(self) -> None:
        ctx = {"inputs": {"a": "x", "b": ""}, "steps": {}, "github": {"event_name": "push"}}
        for text, want in (("inputs.a != ''", True), ("inputs.b != '' || inputs.a == 'x'", True),
                           ("always() && inputs.b == 'x'", False), ("inputs.a == 'x' && steps.s.outputs.o != ''", False),
                           ("!(inputs.a == 'x')", False)):
            self.assertEqual(FT.expression(text, ctx), want, text)
        self.assertEqual(FT.interpolate("${{ inputs.b != '' || inputs.a != '' }}/${{ inputs.a }}", ctx), "true/x")
        for text in ("inputs.c", "hashFiles('x')", "inputs.a > 'x'", "env.HOME", "inputs.a =="):
            with self.assertRaises(FT.RowError, msg=text):
                FT.expression(text, ctx)
        for step in ({"run": "x", "continue-on-error": True}, {"name": "x"}, {"run": "x", "uses": "y"}):
            with self.assertRaises(FT.RowError):
                FT.Run.known(step)

    def test_a_release_in_flight_installs_the_checkout_and_everything_else_runs_as_written(self) -> None:
        own = re.search(r'(?m)^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert own
        install, asked = "python -m pip install x402-conformance==", []

        def on_pypi(there: bool) -> Any:
            return lambda version: bool(asked.append(version)) or there
        flight = f"echo a\n{install}{own[1]}\necho b"
        self.assertEqual(FT.in_flight(flight, on_pypi(False)), f"echo a\n{FT.STAND_IN}\necho b")
        self.assertEqual(FT.in_flight(flight, on_pypi(True)), flight, "once PyPI has it, it is installed from there")
        self.assertEqual(asked, [own[1]] * 2)
        for as_written in (f"{install}1.8.0", f"{install}{own[1]}.1", f"{install}{own[1]} && echo b", "npm ci", ""):
            self.assertEqual(FT.in_flight(as_written, on_pypi(False)), as_written)
        self.assertEqual(len(asked), 2, "PyPI is asked for this checkout's own pin and nothing else")

    def test_only_the_run_on_this_checkout_has_that_exception_and_it_says_so(self) -> None:
        ran: list[str] = []

        class Quiet(FT.Run):
            def shell(self, script: str, *rest: Any, **more: Any) -> int:
                ran.append(script)
                return 0

            def setup(self, *a: Any) -> None:
                pass

            def start_front(self) -> None:
                pass
        with mock.patch.object(FT, "docker", return_value=subprocess.CompletedProcess([], 0, "", "")):
            for tree, there in ((True, False), (True, True), (False, False)):   # the weekly run is the last: it never has it
                ran.clear()
                with mock.patch.object(FT, "pypi_has", return_value=there):
                    r = Quiet(ROOT, FT.table(), "github-offline", False, {"tree": tree, "action": str(ROOT)})
                    self.assertEqual(r.github(), (0, ""))
                self.assertEqual("/tmp/tree" in ran[0], tree and not there)
                self.assertEqual("this checkout's own" in r.note, tree and not there)
                r.clear()

    def test_a_cut_network_is_believed_only_when_the_probe_says_so(self) -> None:
        from unittest import mock
        r = FT.Run.__new__(FT.Run)
        r.main = "x"
        for said, holds in (("cut", True), ("open", False), ("", False), ("Traceback", False)):
            r.online = True
            with mock.patch.object(FT, "docker", lambda *a, said=said, **k: mock.Mock(stdout=said + "\n", returncode=1)):
                if holds:
                    r.net(False)
                else:
                    with self.assertRaises(FT.RowError, msg=said):
                        r.net(False)

    def test_every_expression_of_the_action_is_known(self) -> None:
        import yaml
        doc = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
        ctx = {"inputs": {k: "" for k in doc["inputs"]}, "steps": {},
               "github": dict.fromkeys(("action_path", "event_name", "token", "action_repository", "action_ref"), "")}
        for step in doc["runs"]["steps"]:
            FT.Run.known(step)
            FT.expression(str(step.get("if", "success()")), ctx)
            for v in [*(step.get("env") or {}).values(), step.get("run", "")]:
                FT.interpolate(v, ctx)


class Runs(unittest.TestCase):
    maxDiff = None
    res: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        """Every row, as written and with its planted fault, in ONE run for both tests: the image is built, the others are
        fetched and four rows stand side by side once and not twice. The unittest discovery of CI has a time limit."""
        cls.res = FT.run(ROOT, planted=(False, True))

    def rows(self, planted: bool, want: str) -> None:
        runs = [d for d in self.res["runs"] if d["planted"] is planted]
        self.assertEqual({d["row"] for d in runs}, set(FT.table(ROOT)["rows"]))
        self.assertEqual([d for d in runs if d["result"] != want], [], FT.report(self.res))

    def test_each_fixture_goes_green_from_its_template_with_only_its_placeholders_filled(self) -> None:
        self.rows(False, "green")

    def test_the_same_fixture_with_a_planted_fault_goes_red(self) -> None:
        self.rows(True, "red")


if __name__ == "__main__":
    unittest.main()
