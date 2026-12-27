"""A warning is seen. A seller whose payTo is the zero address got its warning deep in the detail of P4, and the screen said
'All checks passed. Add the badge to your README': an agent that reads the last lines ships a shop whose money is lost.
Now each warning of a run stands in one line on stderr BEFORE the closing line, with its check's id; the report has a
member `warnings` at its top; and while one stands, the closing line counts it and offers no badge. No verdict and no exit
code moves by it. The commands themselves are run here, the Python one and the Node one, against a seller of this test."""
from __future__ import annotations

import ast
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import cli
from x402conf import harness as H
from x402conf import mock as M
from x402conf.discovery import Validator
from x402conf.fix_page import fix_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}
NODE = os.path.join(ROOT, "ts", "dist", "src", "cli.js")
ZERO = "0x0000000000000000000000000000000000000000"
SOUND = "0x789Df09f16803E86c01b6DF944eDB852504a1510"
SENTENCE = (f'payTo "{ZERO}" is the zero address of eip155:84532, so a payment to it fails or is lost. The spec allows a role '
            "word such as merchant there, so it was not graded as a failure; a stock client cannot pay to it")
COUNTED = "No badge: 1 warning stands (P4), in its line above."
BADGE = "All checks passed. Add the badge to your README"


def offer(pay_to: str) -> str:
    doc = {"x402Version": 2, "error": "", "resource": {"url": "http://127.0.0.1/"},
           "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": pay_to, "maxTimeoutSeconds": 60,
                        "extra": {"name": "USDC", "version": "2"}}]}
    return base64.b64encode(json.dumps(doc).encode()).decode()


class Seller(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        pay_to = {"/zero": ZERO, "/sound": SOUND}.get(self.path.split("?")[0])
        self.send_response(402 if pay_to else 404)
        for k, v in {"content-type": "application/json", "content-length": "2",
                     **({"payment-required": offer(pay_to)} if pay_to else {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b"{}")


class Said:
    """What one command said of one address: its exit code, its report with the members in the order of the file, and
    the lines of stderr."""

    def __init__(self, code: int, text: str, err: str) -> None:
        self.code = code
        self.pairs: list[tuple[str, Any]] = json.loads(text[text.index("{"):], object_pairs_hook=list)
        self.doc: dict[str, Any] = json.loads(text[text.index("{"):])
        self.lines = err.splitlines()

    def at(self, start: str) -> int:
        """The place of the one line of stderr that begins so."""
        found = [i for i, line in enumerate(self.lines) if line.startswith(start)]
        assert len(found) == 1, (start, self.lines)
        return found[0]


def python(url: str) -> Said:
    p = subprocess.run([sys.executable, "-m", "x402conf", "resource", url], env=ENV, cwd=ROOT, capture_output=True,
                       text=True, timeout=120)
    return Said(p.returncode, p.stdout, p.stderr)


def node(url: str) -> Said:
    # the pair is HELD, never passed over: without the built Node suite this fails and says what to do
    assert shutil.which("node") and os.path.exists(NODE), "the Node suite is not built: cd ts && npm ci && npm run build"
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "report.json")
        p = subprocess.run(["node", NODE, "resource", "--url", url, "--out", out], cwd=ROOT, capture_output=True, text=True,
                           timeout=120)
        with open(out, encoding="utf-8") as f:
            return Said(p.returncode, f.read(), p.stderr)


class Served(unittest.TestCase):
    server: ThreadingHTTPServer
    base: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Seller)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()


class Seen(Served):
    def test_a_warning_stands_before_the_closing_line_and_at_the_top_of_the_report(self) -> None:
        for name, said in (("python", python(self.base + "/zero")), ("node", node(self.base + "/zero"))):
            with self.subTest(command=name):
                # on the screen: one line with the check's id, and it comes BEFORE the closing line
                self.assertLess(said.at(f"WARNING P4: {SENTENCE}"), said.at("No badge: "))
                self.assertEqual(said.lines[said.at("WARNING P4: ")], f"WARNING P4: {SENTENCE}")
                # in the report: the member at its top, the FIRST one, with the check's id and the suite's own sentence
                self.assertEqual(said.pairs[0][0], "warnings", [k for k, _ in said.pairs][:4])
                self.assertEqual([(w["check"], w["warning"]) for w in said.doc["warnings"]], [("P4", SENTENCE)])
                # and nothing else moved: a warning stays a warning
                self.assertEqual((said.code, said.doc["verdict"]), (0, "pass"))
        # the Python command takes one address or many: each warning says which address; its other members stand by the
        # alphabet as they did
        whole = python(self.base + "/zero")
        self.assertEqual(whole.doc["warnings"][0]["target"], self.base + "/zero")
        rest = [k for k, _ in whole.pairs[1:]]
        self.assertEqual(rest, sorted(rest))
        # the text that puts the member first is the same document, whatever it holds
        quoted = [{"check": "P4", "warning": 'a "quoted" one'}]
        for doc in ({"b": 1, "a": {"z": 1, "y": [1, 2]}, "warnings": quoted, "results": []},
                    {"warnings": [{"check": "P4", "warning": "alone"}]}, {"b": 1, "a": 2}, {"warnings": [], "a": 1}):
            text = cli.whole_text(doc)
            self.assertEqual(json.loads(text), {k: v for k, v in doc.items() if k != "warnings" or v})
            if doc.get("warnings"):
                self.assertEqual(json.loads(text, object_pairs_hook=list)[0][0], "warnings")
            else:
                self.assertEqual(text, json.dumps({k: v for k, v in doc.items() if k != "warnings"}, indent=1, sort_keys=True))

    def test_no_badge_is_offered_while_a_warning_stands(self) -> None:
        for name, said in (("python", python(self.base + "/zero")), ("node", node(self.base + "/zero"))):
            with self.subTest(command=name):
                closing = said.lines[said.at("No badge: ")]
                self.assertTrue(closing.startswith(COUNTED), closing)
                self.assertIn("A warning fails no run", closing)
                self.assertEqual([line for line in said.lines if "Add the badge" in line or "All checks passed" in line], [])
        # the closing line counts the warnings whatever else it says, and each shape of a warning is one
        failed = {"check": "P5 x", "pass": False}
        lint = {"check": "P13 a lint", "pass": False, "severity": "warning", "detail": {"problems": ["a first problem", "b"]}}
        aside = {"check": "P1 x", "pass": False, "status": "not_applicable", "detail": {"warning": "not a paid route"}}
        told = {"check": "X2 x", "pass": True, "detail": {"warnings": ["a  sentence\nin two lines", {"warning": "one more"}]}}
        note = {"check": "P11 x", "pass": True, "detail": {"note": "a note is no warning"}}
        report = cli.make_report("resource-402", "http://127.0.0.1:1/paid", [failed, lint, aside, told, note], via="cli-py")
        self.assertEqual([(w["check"], w["warning"]) for w in report["warnings"]],
                         [("P13", "a first problem"), ("P1", "not a paid route"), ("X2", "a sentence in two lines"),
                          ("X2", "one more")])
        footer = cli.funnel_footer(report).splitlines()
        share = next(i for i, line in enumerate(footer) if line.startswith("Share this failure"))
        self.assertEqual(footer[share - 4:share], ["WARNING P13: a first problem", "WARNING P1: not a paid route",
                                                   "WARNING X2: a sentence in two lines", "WARNING X2: one more"])
        # 'beside it' are the warnings of OTHER checks than the failed ones; a failed check that is itself of warning
        # severity (P13 here) is said as what it is, once
        itself = " P13 is of warning severity: it fails no run, and its line stands above."
        self.assertTrue(footer[share].endswith(" Beside it: 3 warnings stand (P1, X2), each in its line above." + itself),
                        footer[share])
        alone = cli.make_report("resource-402", "http://127.0.0.1:1/paid", [{"check": "P1 x", "pass": True}, lint],
                                via="cli-py")
        # a run whose one failed check is of warning severity failed nothing: no failure to share, one warning that stands
        footer = cli.funnel_footer(alone)
        self.assertNotIn("Share this failure", footer)
        self.assertIn("No badge: 1 warning stands (P13), in its line above. A warning fails no run", footer)
        unsupported = {"check": "P2 x", "pass": False, "status": "unsupported"}
        short = cli.make_report("resource-402", "http://127.0.0.1:1/paid", [{"check": "P1 x", "pass": True}, unsupported, told],
                                via="cli-py")
        self.assertIn("No badge: 1 check(s) unsupported, so the run is not a full pass. And 2 warnings stand (X2), each in its "
                      "line above.", cli.funnel_footer(short).splitlines())
        # a check that was not graded warns of nothing, and neither does a deprecated one
        idle = {"check": "P10 x", "pass": False, "status": "not_run", "severity": "warning", "detail": {"problems": ["p"]}}
        retired = {"check": "R15 x", "pass": True, "detail": {"warnings": ["of a deprecated check"]}}
        self.assertEqual(cli.warnings_of([idle, retired, note]), [])

    def test_python_and_node_say_the_same(self) -> None:
        py, js = python(self.base + "/zero"), node(self.base + "/zero")
        both = [[(w["check"], w["warning"]) for w in said.doc["warnings"]] for said in (py, js)]
        self.assertEqual(both[0], both[1])
        for start in ("WARNING P4: ", "No badge: "):
            self.assertEqual(py.lines[py.at(start)], js.lines[js.at(start)], start)
        self.assertEqual((py.code, py.doc["verdict"]), (js.code, js.doc["verdict"]))

    def test_a_run_without_a_warning_ends_as_today(self) -> None:
        for name, said in (("python", python(self.base + "/sound")), ("node", node(self.base + "/sound"))):
            with self.subTest(command=name):
                self.assertEqual([line for line in said.lines if line.startswith("WARNING")], [])
                self.assertTrue(said.lines[said.at("All checks passed")].startswith(BADGE))
                self.assertEqual([line for line in said.lines if line.startswith("No badge")], [])
                self.assertNotIn("warnings", said.doc, "the member is there when a warning stands, and absent when none does")
                self.assertEqual((said.code, said.doc["verdict"]), (0, "pass"))


class Action(Served):
    def test_the_summary_shows_them_first(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            folder, summary = os.path.join(d, "x402-conformance"), os.path.join(d, "summary.md")
            os.makedirs(folder)
            p = subprocess.run([sys.executable, "-m", "x402conf", "resource", self.base + "/zero", self.base + "/sound"],
                               env=ENV, cwd=ROOT, capture_output=True, text=True, timeout=120)
            with open(os.path.join(folder, "resource-402.json"), "w", encoding="utf-8") as f:
                f.write(p.stdout[p.stdout.index("{"):])
            env = {"X402C_DIR": folder, "X402C_WANT_402": "true", "GITHUB_STEP_SUMMARY": summary}
            code = cli.action_summary(env)
            with open(summary, encoding="utf-8") as f:
                lines = f.read().splitlines()
            with open(os.path.join(folder, "pr-comment.md"), encoding="utf-8") as f:
                comment = f.read()
            with open(os.path.join(folder, "badge.json"), encoding="utf-8") as f:
                badge = json.load(f)
        self.assertEqual((code, lines[0]), (0, "## x402 Conformance: pass"), "a warning fails no job")
        counted = next(i for i, line in enumerate(lines) if line.startswith("**1 warning stands (P4).**"))
        named = lines.index(f"- **P4** on {self.base}/zero: {SENTENCE}")
        table = lines.index("| target | check | result |")
        self.assertLess(counted, named)
        self.assertLess(named, table, "the warnings stand above the table")
        self.assertEqual([line for line in lines if line.startswith("- **P4** on")], [lines[named]], "the sound one has none")
        self.assertIn(f"- **P4** on {self.base}/zero: {SENTENCE}", comment)
        # no passing badge is written while a warning stands: the file says what stands, and the summary says so
        self.assertEqual((badge["message"], badge["color"]), ("1 warning", "yellow"), badge)
        self.assertIn("No passing badge is written while a warning stands: badge.json says \"1 warning\". A badge that a page "
                      "of yours already shows from an earlier run stays as it is until you publish this file.", lines)

    def test_a_summary_without_a_warning_is_as_it_was(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            folder, summary = os.path.join(d, "x402-conformance"), os.path.join(d, "summary.md")
            os.makedirs(folder)
            p = subprocess.run([sys.executable, "-m", "x402conf", "resource", self.base + "/sound"], env=ENV, cwd=ROOT,
                               capture_output=True, text=True, timeout=120)
            with open(os.path.join(folder, "resource-402.json"), "w", encoding="utf-8") as f:
                f.write(p.stdout[p.stdout.index("{"):])
            cli.action_summary({"X402C_DIR": folder, "X402C_WANT_402": "true", "GITHUB_STEP_SUMMARY": summary})
            with open(summary, encoding="utf-8") as f:
                lines = f.read().splitlines()
            with open(os.path.join(folder, "badge.json"), encoding="utf-8") as f:
                badge = json.load(f)
        self.assertEqual(badge["color"], "brightgreen")
        self.assertTrue(badge["message"].startswith("pass "), badge)
        self.assertEqual([line for line in lines if "badge" in line.lower()], [], "the badge is as it was: nothing is said")
        self.assertEqual(lines[:3], ["## x402 Conformance: pass", "", "| target | check | result |"])
        self.assertEqual([line for line in lines if "stands" in line or "stand (" in line or line.startswith("- **")], [])


    def test_a_run_that_graded_nothing_gets_a_badge_file_that_says_so(self) -> None:
        # an address that is no paid route: nothing is graded, the closing line says "no check passed", and one warning
        # stands (P1's). The file said "pass 0/0" in green, and then "1 warning": it says what the line says.
        for path in ("/gone", "/zero"):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as d:
                folder, out = os.path.join(d, "x402-conformance"), os.path.join(d, "badge.json")
                os.makedirs(folder)
                p = subprocess.run([sys.executable, "-m", "x402conf", "resource", self.base + path], env=ENV, cwd=ROOT,
                                   capture_output=True, text=True, timeout=120)
                with open(os.path.join(folder, "resource-402.json"), "w", encoding="utf-8") as f:
                    f.write(p.stdout[p.stdout.index("{"):])
                subprocess.run([sys.executable, "-m", "x402conf", "report", "--dir", folder, "--badge", out], env=ENV, cwd=ROOT,
                               capture_output=True, text=True, timeout=120)
                with open(out, encoding="utf-8") as f:
                    badge = json.load(f)
                want = ("nothing graded", "lightgrey") if path == "/gone" else ("1 warning", "yellow")
                self.assertEqual((badge["message"], badge["color"]), want, p.stderr[-300:])


def command(*args: str, before: str = "") -> subprocess.CompletedProcess[str]:
    """One command of the Python suite as a process of its own; `before` is run in it first."""
    code = f"import sys\nfrom x402conf import cli, harness as H, mock as M\n{before}\nsys.exit(cli.main(sys.argv[1:]))"
    return subprocess.run([sys.executable, "-c", code, *args], env=ENV, cwd=ROOT, capture_output=True, text=True, timeout=300)


class Report(Served):
    """`x402conf report`: what it prints, and the two files that other programs read."""

    def made(self, *paths: str, server: Mapping[str, Any] | None = None) -> tuple[Said, dict[str, Any], ET.Element]:
        """(what `report` said, its SARIF run, its JUnit root) of a folder with the results of these addresses."""
        with tempfile.TemporaryDirectory() as d:
            if paths:
                p = command("resource", *(self.base + x for x in paths))
                with open(os.path.join(d, "resource-402.json"), "w", encoding="utf-8") as f:
                    f.write(p.stdout)
            if server is not None:
                with open(os.path.join(d, "resource-server.json"), "w", encoding="utf-8") as f:
                    json.dump(server, f)
            s, j = os.path.join(d, "x.sarif"), os.path.join(d, "junit.xml")
            r = command("report", "--dir", d, "--sarif", s, "--junit", j, "--fail-on-error")
            with open(s, encoding="utf-8") as f:
                return Said(r.returncode, r.stdout, r.stderr), json.load(f)["runs"][0], ET.parse(j).getroot()

    def test_a_passed_check_with_a_warning_is_in_every_output(self) -> None:
        said, sarif, junit = self.made("/zero")
        self.assertEqual(said.lines[said.at("WARNING P4: ")], f"WARNING P4: {SENTENCE}")
        self.assertLess(said.at("WARNING P4: "), said.at("x402conf report: 1 warning stands (P4), in its line above."))
        self.assertEqual(said.pairs[0][0], "warnings")
        self.assertEqual(said.doc["warnings"], [{"check": "P4", "warning": SENTENCE, "target": self.base + "/zero"}])
        self.assertEqual((said.code, said.doc["failed"]), (0, 0), "a warning fails no run")
        (one,) = sarif["results"]
        self.assertEqual((one["ruleId"], one["level"]), ("P4", "warning"))
        self.assertEqual(sarif["tool"]["driver"]["rules"][one["ruleIndex"]]["id"], "P4")
        self.assertIn(SENTENCE, one["message"]["text"])
        self.assertIn(self.base + "/zero", one["message"]["text"])
        self.assertIn(fix_url("P4"), one["message"]["text"])
        self.assertNotIn("failed", one["message"]["text"].replace(SENTENCE, ""))
        (case,) = (c for c in junit.iter("testcase") if c.get("classname") == "x402.P4")
        self.assertEqual([(x.tag, x.text) for x in case], [("system-out", f"WARNING P4: {SENTENCE}")], "it stays passed")
        self.assertEqual([x.get("skipped") for x in junit], ["0"])
        self.assertEqual(junit.get("failures"), "0")

    def test_without_a_warning_the_outputs_are_as_they_were(self) -> None:
        said, sarif, junit = self.made("/sound")
        self.assertEqual((said.lines, list(said.doc)), ([], ["checks", "failed", "failed_ids"]))
        self.assertEqual((sarif["results"], list(junit.iter("system-out"))), ([], []))

    def test_each_address_keeps_its_own(self) -> None:
        said, sarif, _ = self.made("/zero", "/zero?again", "/gone")
        self.assertEqual([(w["check"], w["target"]) for w in said.doc["warnings"]],
                         [("P4", self.base + "/zero"), ("P4", self.base + "/zero?again"), ("P1", self.base + "/gone")])
        self.assertIn(f"WARNING P4: {SENTENCE} [{self.base}/zero?again]", said.lines)
        prints = [r["partialFingerprints"]["x402ConformanceCheck/v1"] for r in sarif["results"]]
        self.assertEqual((len(prints), len(set(prints))), (3, 3))

    def test_what_failed_is_told_once_and_a_warning_beside_it_as_well(self) -> None:
        lint = {"check": "R33 a refused order", "pass": False, "severity": "warning",
                "detail": {"error": "told by the failure"}}
        beside = {"check": "R1 a paid request", "pass": False,
                  "detail": {"warnings": ["first <one> & more", "a \x00\x1b[0m two"]}}
        idle = {"check": "R3 a slow answer", "pass": False, "status": "unsupported", "severity": "warning",
                "detail": {"error": "e"}}
        quiet = {"check": "R2 a second payment", "pass": False, "status": "unsupported",
                 "detail": {"warning": "told all the same"}}
        said, sarif, junit = self.made(server={"resource": "http://127.0.0.1:1/paid", "results": [lint, beside, idle, quiet]})
        self.assertEqual(said.code, 1, "R1 failed, and it is no warning")
        self.assertEqual([(w["check"], w["warning"]) for w in said.doc["warnings"]],
                         [("R33", "told by the failure"), ("R1", "first <one> & more"), ("R1", "a \x00\x1b[0m two"),
                          ("R2", "told all the same")])
        self.assertEqual([(r["ruleId"], r["level"]) for r in sarif["results"]],
                         [("R33", "warning"), ("R1", "error"), ("R1", "warning"), ("R1", "warning"), ("R3", "error"),
                          ("R2", "error"), ("R2", "warning")])
        prints = [r["partialFingerprints"]["x402ConformanceCheck/v1"] for r in sarif["results"]]
        self.assertEqual(len(set(prints)), len(prints), "a failure and the warnings beside it are not one finding")
        cases = {str(c.get("classname")): [(x.tag, x.text) for x in c] for c in junit.iter("testcase")}
        self.assertEqual([t for t, _ in cases["x402.R1"]], ["failure", "system-out"])
        self.assertEqual(cases["x402.R1"][1][1], "WARNING R1: first <one> & more\nWARNING R1: a \\u0000\\u001b[0m two")
        self.assertEqual([t for t, _ in cases["x402.R33"]], ["skipped"], "it is there as what it is, once")

    def test_a_failed_check_of_warning_severity_stays_what_it_was_in_both_files(self) -> None:
        late = {"check": "P12 the first 402", "pass": False, "severity": "warning", "detail": {"ms": 10001}}
        rows = {"results": [{"target": "http://127.0.0.1:1/paid", "checks": [late]}]}
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "live.json"), "w", encoding="utf-8") as f:
                json.dump(rows, f)
            r = cli.collect(d)
            (one,) = cli.sarif(r, d)["runs"][0]["results"]
            (case,) = ET.fromstring(cli.junit(r).encode()).iter("testcase")
            said = command("report", "--dir", d)
        self.assertEqual((one["level"], " failed. Detail: " in one["message"]["text"]), ("warning", True))
        self.assertEqual([x.tag for x in case], ["skipped"])
        self.assertIn("WARNING P12: the first 402: this did not hold", said.stderr.splitlines())


class Commands(Served):
    """The other commands of the Python suite that print a run's results."""

    # a first run in which one check of warning severity fails, and two of the doubles instead of all of them
    LATE = ("H.CHALLENGE_MAX_MS = -1; H.GUARD_FAULTS = {}; "
            "M.FAULTS = {k: M.FAULTS[k] for k in ('reference', 'accept_dust')}")
    P12 = "WARNING P12: the first 402 arrives within 10 seconds (no rule in the pinned spec: a warning): this did not hold"

    def test_demo(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = command("demo", "--dir", d, before=self.LATE)
            with open(os.path.join(d, "resource-402.json"), encoding="utf-8") as f:
                kept = json.load(f, object_pairs_hook=list)
            with open(os.path.join(d, "live.json"), encoding="utf-8") as f:
                self.assertNotIn("warnings", json.load(f))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([x for x in p.stderr.splitlines() if x.startswith("WARNING")], [self.P12])
        self.assertIn("x402conf demo: 1 warning stands (P12), in its line above. A warning fails no run.", p.stderr)
        self.assertEqual(kept[0][0], "warnings")
        self.assertEqual(dict(kept[0][1][0])["check"], "P12")
        js = command("demo", "--json", before=self.LATE)
        said = Said(js.returncode, js.stdout, js.stderr)
        self.assertEqual((said.code, said.pairs[0][0]), (0, "warnings"))
        self.assertEqual([f"WARNING {w['check']}: {w['warning']}" for w in said.doc["warnings"]], [self.P12])
        self.assertIn(self.P12, said.lines)
        # and none, where none stands
        ok = command("demo", "--json", before=self.LATE.replace("H.CHALLENGE_MAX_MS = -1; ", ""))
        self.assertEqual((ok.returncode, ok.stderr, "warnings" in json.loads(ok.stdout)), (0, "", False))

    def watch(self, path: str, *more: str) -> tuple[Said, str, str]:
        with tempfile.TemporaryDirectory() as d:
            state, text = os.path.join(d, "state.json"), os.path.join(d, "said.md")
            p = command("watch", "--url", self.base + path, "--state", state, "--text", text, *more)
            with open(state, encoding="utf-8") as f, open(text, encoding="utf-8") as g:
                return Said(p.returncode, p.stdout, p.stderr), f.read(), g.read()

    def test_watch(self) -> None:
        said, state, text = self.watch("/zero")
        self.assertEqual(said.lines[said.at("WARNING P4: ")], f"WARNING P4: {SENTENCE}", "the words of `resource`")
        self.assertLess(said.at("WARNING P4: "), said.at("x402conf watch: every graded check passes"))
        self.assertEqual((said.pairs[0][0], said.doc["warnings"]), ("warnings", [{"check": "P4", "warning": SENTENCE}]))
        self.assertEqual((said.code, said.doc["all_pass"], said.doc["events"]), (0, True, []), "a warning is no event")
        self.assertIn(f"- `WARNING P4: {SENTENCE}`", text.splitlines())
        self.assertNotIn("WARNING", state)
        # an address that is no paid route: the warning that `resource` gives there
        said, _, _ = self.watch("/gone")
        self.assertEqual((said.code, said.doc["warnings"]), (3, [{"check": "P1", "warning": H.P1_NOT_A_PAID_ROUTE}]))
        said.at("WARNING P1: ")
        said, _, text = self.watch("/sound")
        self.assertNotIn("warnings", said.doc)
        self.assertNotIn("WARNING", text + "\n".join(said.lines))

    def test_what_a_seller_wrote_is_in_no_warning_of_watch(self) -> None:
        plain = {"scheme": "exact", "network": "eip155:84532", "amount": "10000", "payTo": SOUND, "maxTimeoutSeconds": 60,
                 "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "extra": {"name": "USDC", "version": "2"}}

        def warned(offer: Mapping[str, Any], **more: Any) -> Iterator[str]:
            doc = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/"}, "accepts": [{**plain, **offer}], **more}
            head = {"payment-required": base64.b64encode(json.dumps(doc).encode()).decode()}
            for w in cli.warnings_of(H.check_402({"status": 402, "headers": head, "body": b"{}"})):
                yield w["warning"]

        dead = "1nc1nerator11111111111111111111111111111111"
        kept: list[Mapping[str, Any]] = [
            {"payTo": ZERO}, {"payTo": "0x" + "0" * 36 + "dEaD"}, {"payTo": "merchant"}, {"amount": "0"},
            {"maxAmountRequired": "7"}, {"payTo": ZERO, "network": "eip155:1329"},
            {"network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "payTo": dead}]
        for offer in kept:
            sentences = list(warned(offer))
            self.assertTrue(sentences, offer)
            for sentence in sentences:
                self.assertEqual(cli.public_warning(sentence), sentence, "a plain value stands as every command says it")
        lint = {"extensions": {"bazaar": {"info": {"@zqwombat crumb`": {"bodyFields": 1}}, "schema": {}}}}
        for sentence in (*warned({"payTo": '@zqwombat "crumb` '}), *warned({}, **lint),
                         *warned({"payTo": ZERO, "network": "eip155:@zqwombat crumb`"}),
                         *warned({"payTo": ZERO, "network": 'eip155:"\\q @zqwombat crumb`"'})):
            self.assertIn("crumb", sentence)
            shown = cli.public_warning(sentence)
            for word in ("crumb", "zqwombat", "`"):
                self.assertNotIn(word, shown)

    def test_offline_and_devnet_never_hold_one(self) -> None:
        """Both print a run and take no address of the caller's into a warning: there is none to show. The offline run is
        the same each time; its planted faults are caught on purpose, and what a fault says is no word about the suite's
        user. A devnet result has no severity of its own, and no warning in its detail."""
        self.assertEqual(cli.warnings_of(H.check_safety(M.Reference(), M.vectors())), [])
        with open(os.path.join(ROOT, "src", "x402conf", "devnet", "runner.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "result"]
        self.assertEqual(len(calls), 6, "F1 to F6")
        for call in calls:
            self.assertEqual((len(call.args), call.keywords), (3, []), "no severity is given: each one is an error")
            detail = call.args[2]
            assert isinstance(detail, ast.Dict)
            names = {k.value for k in detail.keys if isinstance(k, ast.Constant)}
            self.assertEqual(len(names), len(detail.keys), "each member is named here, and none comes from an answer")
            self.assertFalse(names & {"warning", "warnings", "problems", "error"})


class Schema(Served):
    def test_each_address_of_a_resource_run_is_a_report_of_the_schema(self) -> None:
        """What corpus/report.schema.json requires stands in the entry of each address, with its warnings. The document around
        them is one report as well since XC-465: it names both addresses, and holds the report of each."""
        with open(os.path.join(ROOT, "corpus", "report.schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        doc = json.loads(command("resource", self.base + "/zero", self.base + "/sound").stdout)
        self.assertEqual([r["target"] for r in doc["results"]], [self.base + "/zero", self.base + "/sound"])
        for r in doc["results"]:
            self.assertEqual(list(Validator(schema).validate(r)), [])
            self.assertEqual([m for m in schema["required"] if m not in r], [])
            self.assertEqual((r["schema"], r["kind"], r["summary"]["failed"]), ("x402-conformance.report/1", "resource-402", 0))
        self.assertEqual([w["check"] for w in doc["results"][0]["warnings"]], ["P4"])
        self.assertEqual((doc["schema"], doc["targets"]), ("x402-conformance.report/1", [r["target"] for r in doc["results"]]))


if __name__ == "__main__":
    unittest.main()
