"""XC-461: a run that graded nothing ends with 2 and says why: a program reads the exit code first, and 0 told it that all
was well. The servers of this test are on 127.0.0.1."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}


def offer(network: str) -> str:
    doc = {"x402Version": 2, "error": "", "resource": {"url": "http://127.0.0.1/"},
           "accepts": [{"scheme": "exact", "network": network, "amount": "10000",
                        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                        "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "maxTimeoutSeconds": 60,
                        "extra": {"name": "USDC", "version": "2"}}]}
    return base64.b64encode(json.dumps(doc).encode()).decode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        at = self.path.split("?")[0]
        code, headers = {"/404": (404, {}), "/405": (405, {"allow": "POST"}), "/503": (503, {}),
                         "/test": (402, {"payment-required": offer("eip155:84532")})}.get(at, (404, {}))
        self.send_response(code)
        for k, v in {"content-type": "application/json", "content-length": "2", **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b"{}")


def run(*args: str) -> tuple[int, Any, str]:
    p = subprocess.run([sys.executable, "-m", "x402conf", *args], env=ENV, cwd=ROOT, capture_output=True, text=True,
                       timeout=120)
    try:
        doc = json.loads(p.stdout[p.stdout.index("{"):])
    except ValueError:
        doc = None
    return p.returncode, doc, p.stderr


class Exit(unittest.TestCase):
    server: ThreadingHTTPServer
    base: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    # each command that grades something, with an address that leaves it nothing to grade; the others say why no such
    # case can be made
    TABLE = (("resource", "/404"), ("resource", "/405"))
    NOT_HERE = {"live": "it asks a facilitator's /supported, and any status there is GRADED by S0",
                "facilitator": "an address that is no facilitator is GRADED, and fails S0"}

    def test_each_command_that_graded_nothing_ends_with_2_says_why_and_has_written_its_report(self) -> None:
        named = {c for c, _ in self.TABLE} | set(self.NOT_HERE) | {"report"}
        self.assertEqual(named, {"resource", "live", "facilitator", "report"})
        for why in self.NOT_HERE.values():
            self.assertIn("GRADED", why)
        for command, at in self.TABLE:
            for flags in ((), ("--fail-on-error",)):
                with self.subTest(command=command, at=at, flags=flags):
                    code, doc, err = run(command, self.base + at, *flags)
                    self.assertEqual(code, 2, err[-300:])
                    self.assertRegex(err, r"NOTHING WAS GRADED \(exit 2\): \S")
                    self.assertEqual(doc["verdict"], "not_graded", "the report is written all the same")
        # report reads results files: of a folder in which no check was graded it says the same, and writes what it was
        # asked for
        with tempfile.TemporaryDirectory() as d:
            _, doc, _ = run("resource", self.base + "/404")
            with open(os.path.join(d, "resource-402.json"), "w", encoding="utf-8") as f:
                json.dump(doc, f)
            for flags in ((), ("--fail-on-error",)):
                args = ["report", "--dir", d, "--junit", os.path.join(d, "j.xml"), *flags]
                r = subprocess.run([sys.executable, "-m", "x402conf", *args], env=ENV, cwd=ROOT, capture_output=True,
                                   text=True, timeout=60)
                self.assertEqual(r.returncode, 2, r.stderr[-300:])
                self.assertRegex(r.stderr, r"x402conf report: NOTHING WAS GRADED \(exit 2\): \S")
                self.assertTrue(os.path.getsize(os.path.join(d, "j.xml")) > 0, "the file it was asked for is written")
        # Node and Python say the same of the same address, each in the words the check itself gave
        node = os.path.join(ROOT, "ts", "dist", "src", "cli.js")
        # the pair is HELD, never passed over: without the built Node suite this fails and says what to do
        built = bool(shutil.which("node")) and os.path.exists(node)
        self.assertTrue(built, "the Node suite is not built: cd ts && npm ci && npm run build")
        for at in ("/404", "/405"):
            _, _, py = run("resource", self.base + at)
            asked = ["node", node, "resource", "--url", self.base + at]
            js = subprocess.run(asked, capture_output=True, text=True, timeout=60)
            why = [t.split("NOTHING WAS GRADED (exit 2): ", 1)[1].split("\n")[0] for t in (py, js.stderr)]
            self.assertEqual(why[0], why[1], at)
            self.assertEqual(why[0], "not a paid route at this time", at)
        # what a result SAYS goes before a bare status, whichever result says it
        self.assertEqual(cli.why_nothing([{"detail": {"status": 402}}, {"detail": {"note": "offers nothing to grade"}}]),
                         "offers nothing to grade")
        self.assertEqual(cli.why_nothing([{"detail": {"http": 405}}, {"detail": {}}]),
                         "the address answered 405, and no check applies to that answer")
        self.assertEqual((cli.why_nothing([]), cli.why_nothing([{"detail": {}}])), ("no check ran", "no result says why"))
        # and the two without a case: what the table says of them is what happens
        for command, at in (("live", "/404"),):
            code, doc, _ = run(command, self.base + at, "--fail-on-error")
            self.assertEqual((code, doc["verdict"]), (1, "fail"), command)

    def test_the_action_summary_follows_the_same_rule(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            _, doc, _ = run("resource", self.base + "/404")
            with open(os.path.join(d, "resource-402.json"), "w", encoding="utf-8") as f:
                json.dump(doc, f)
            env = {"X402C_DIR": d, "X402C_WANT_402": "true", "X402C_FAIL": "true"}
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                code = cli.action_summary(env)
            self.assertEqual(code, 2, said.getvalue())
            self.assertRegex(said.getvalue(), r"::error title=x402 Conformance::NOTHING WAS GRADED \(exit 2\): \S")
            # the caller who said that nothing shall fail the job keeps that: the line is there, the code is 0
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.action_summary({**env, "X402C_FAIL": "false"}), 0)
            # one graded check: as it was
            _, good, _ = run("resource", self.base + "/test")
            with open(os.path.join(d, "resource-402.json"), "w", encoding="utf-8") as f:
                json.dump(good, f)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.action_summary(env), 0)
            self.assertNotIn("NOTHING WAS GRADED", out.getvalue())

    def test_one_graded_check_keeps_the_exit_code_of_today(self) -> None:
        code, doc, err = run("resource", self.base + "/test")
        self.assertEqual((code, doc["verdict"]), (0, "pass"), err[-300:])
        self.assertNotIn("NOTHING WAS GRADED", err)
        # a failed check without --fail-on-error ends with 0 in every 2.x; with it, 1
        self.assertEqual(run("resource", self.base + "/503")[0], 0)
        self.assertEqual(run("resource", self.base + "/503", "--fail-on-error")[0], 1)


class Pages(unittest.TestCase):
    RULE = ("A run in which no check ended as pass or fail ends with 2 and says NOTHING WAS GRADED, with the reason; its "
            "report is written all the same, with verdict: not_graded. Which code wins: a failure first, with 1; then 3, "
            "where --fail-on-unsupported was given and a check is unsupported; then this 2.")

    @staticmethod
    def read(rel: str) -> str:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()

    def test_the_tables_the_help_and_the_note_say_it(self) -> None:
        flat = lambda t: " ".join(t.replace("`", "").split())  # noqa: E731
        for page in ("README.md", "ts/README.md", "docs/USING.md"):
            self.assertIn(self.RULE, flat(self.read(page)), page)
        order = "a failure goes first (1), then 3 where it was asked for, then this 2"
        py = subprocess.run([sys.executable, "-m", "x402conf", "--help"], env=ENV, cwd=ROOT, capture_output=True, text=True)
        self.assertIn("ends with 2 and says NOTHING WAS GRADED", flat(py.stdout))
        self.assertIn(order, flat(py.stdout).lower().replace("nothing was graded", "NOTHING WAS GRADED"))
        node = flat(self.read("ts/src/cli.ts"))
        said = ("A run in which no check ended as pass or fail ends with 2 and says NOTHING WAS GRADED, and its report is "
                "written")
        self.assertIn(said + " all the same; " + order, node)
        note = re.search(r"(?ms)^## [0-9.]+ [^\n]*\n(.*?)(?=^## |\Z)", self.read("CHANGELOG.md"))
        assert note is not None
        stricter = [flat(x) for x in re.findall(r"(?ms)^- Stricter:.*?(?=^- |\Z)", note.group(1))]
        self.assertEqual(len(stricter), 1)
        self.assertIn("XC-461", stricter[0])
        self.assertIn("A run that graded NOTHING ends with 2 and no longer with 0 (XC-461)", stricter[0])
        own = [flat(x) for x in re.findall(r"(?ms)^- XC-461:.*?(?=^- |\Z)", note.group(1))]
        self.assertEqual(len(own), 1)
        for part in ("ends with 2 and says NOTHING WAS GRADED", "a failure first, with 1; then 3", "THIS IS STRICTER",
                     "x402conf report", "the Action's last step"):
            self.assertIn(part, own[0])

    def test_every_grading_python_command_on_a_page_carries_fail_on_error(self) -> None:
        # live, resource and report end with 0 on a failed check unless they are told otherwise, in every 2.x: a page that hands
        # one of them out hands the flag out with it. facilitator ends with 1 by itself.
        left = ("docs/INTERDEPENDENCY.md", "docs/VV.md", "docs/COVERAGE.md", "docs/RELEASES.md", "docs/ROADMAP.md",
                "docs/TRACEABILITY.md")
        pages = ["README.md", "ts/README.md", "docs/site/llms.txt"]
        pages += sorted(os.path.join("docs", n) for n in os.listdir(os.path.join(ROOT, "docs")) if n.endswith(".md"))
        line = re.compile(r"^\s*(?:\$ )?(?:pipx run --spec x402-conformance )?(?:python3? -m )?x402conf "
                          r"(resource|live|report)\b.*$")
        seen, bare = 0, []
        for page in pages:
            if page in left:
                continue
            for n, text in enumerate(self.read(page).split("\n"), 1):
                if line.match(text) and "--help" not in text and "--list-checks" not in text:
                    seen += 1
                    bare += [] if "--fail-on-error" in text else [f"{page}:{n}"]
        self.assertGreaterEqual(seen, 15, "the finder still finds the commands")
        self.assertEqual(bare, [])
        self.assertIn("x402conf live https://<YOUR_FACILITATOR> --fail-on-error", self.read("README.md"), "its own")



class Walk(unittest.TestCase):
    """The walk of every check runs commands of which some grade nothing on purpose (a build that is refused before any
    call). Their exit code is 2 now: the walk takes it as a result where the report says so, and as nothing else."""

    def test_the_walk_takes_a_run_that_graded_nothing_as_a_result_and_a_usage_error_as_none(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import catalog_walk  # noqa: PLC0415

        def answering(code: int, report: dict[str, object] | None):  # type: ignore[no-untyped-def]
            def fake(run: list[str], **_: object) -> subprocess.CompletedProcess[str]:
                if report is not None:
                    with open(run[run.index("--out") + 1], "w", encoding="utf-8") as f:
                        json.dump(report, f)
                return subprocess.CompletedProcess(run, code, "", "x402conf-svm: said on stderr")
            return fake

        real = catalog_walk.subprocess.run
        self.addCleanup(setattr, catalog_walk.subprocess, "run", real)
        unsupported = {"check": "R11 a route's own price holds", "pass": False, "status": "unsupported", "detail": {}}
        nothing = {"verdict": "not_graded", "results": [unsupported]}
        catalog_walk.subprocess.run = answering(2, nothing)
        self.assertEqual(catalog_walk.command(["x402conf-svm", "probe"]), (set(), set()), "read, and graded as nothing")
        for code, report in ((2, None), (2, {"verdict": "pass", "results": []}), (3, nothing), (70, nothing)):
            catalog_walk.subprocess.run = answering(code, report)
            with self.assertRaises(SystemExit, msg=f"{code} {report}"):
                catalog_walk.command(["x402conf-svm", "probe"])
        for code in (0, 1):
            catalog_walk.subprocess.run = answering(code, nothing)
            self.assertEqual(catalog_walk.command(["x402conf-svm", "probe"]), (set(), set()), "read, and graded as nothing")


if __name__ == "__main__":
    unittest.main()
