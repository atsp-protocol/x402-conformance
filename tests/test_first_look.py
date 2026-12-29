"""What somebody meets at the first look: the demo, its files, its count, an option in the wrong place, a shallow clone."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from tests import scratch
from tests.our_files import our_files
from tests.ports import free_port
from tests.test_offline import demo_run, plain_demo_into

from x402conf import cli
from x402conf import evidence as E
from x402conf import post_alone as A

ROOT = Path(__file__).resolve().parent.parent
BEHIND = "an option goes behind the command it belongs to. Write:"


def said(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.run_command(list(args))
        except SystemExit as e:
            code = int(e.code or 0)
    return code, out.getvalue(), err.getvalue()


def problems(doc: dict[str, Any]) -> list[str]:
    """What `evidence verify` finds in a report of this checkout, but for what is so of every checkout: it is no release."""
    return [x for x in E.verify(doc)[0] if not x.startswith("source_commit: not built from release")]


def moved_on() -> list[str]:
    """Between two releases the catalogue may move while the version stays. Then a report of this checkout isn't one of that
    release and verify has to say so; where it hasn't moved, verify may not. Read from the release's tag, by git alone."""
    tag = subprocess.run(["git", "-C", str(ROOT), "show", f"refs/tags/v{cli.__version__}:agent/catalog.json"],
                         capture_output=True, check=False)
    here = hashlib.sha256((ROOT / "agent" / "catalog.json").read_bytes()).hexdigest()
    if tag.returncode or hashlib.sha256(tag.stdout).hexdigest() == here:   # no tag: a shallow clone, nothing to hold it against
        return []
    return [f"catalogue_sha256: not the catalogue of release {cli.__version__}"]


def rows(report: str) -> list[dict[str, Any]]:
    """The checks of a report, whichever program wrote it: `checks` at the top, or below each address in `results`."""
    doc = json.loads(report)
    found: list[dict[str, Any]] = doc["checks"] if "checks" in doc else [c for r in doc["results"] for c in r["checks"]]
    return found


def ids(text: str) -> set[str]:
    """The checks that a line names: F1-F15 is fifteen of them."""
    found: set[str] = set()
    for family, first, last, one in re.findall(r"\b([SPF])(\d+)-[SPF](\d+)\b|\b([SPF]\d+a?)\b", text):
        found |= {one} if one else {f"{family}{n}" for n in range(int(first), int(last) + 1)}
    return found


class Demo(unittest.TestCase):
    def test_the_two_pages_name_the_checks_that_the_demo_runs(self) -> None:
        runs = {i for i in cli.S.CATALOG if cli.RUNS["demo"](i)}
        guide, readme = (next(x for x in (ROOT / p).read_text(encoding="utf-8").splitlines()
                              if x.startswith("pipx run") and " demo " in x) for p in ("docs/GUIDE.md", "README.md"))
        self.assertEqual(ids(guide.split("#", 1)[1]), runs)
        self.assertEqual(ids(readme.split("#", 1)[1]), {i for i in runs if i[0] in "SP" and i != "S5"},
                         "it names the mock's, and the rest in words")

    def test_it_writes_no_file_unless_it_is_asked_as_the_two_pages_say(self) -> None:
        ts = ["node", str(ROOT / "ts/dist/src/cli.js"), "demo"]
        py = [sys.executable, "-m", "x402conf", "demo"]
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        for run, written in ((ts, []), (py, []), ([*ts, "--out", "r.json"], ["r.json"]), ([*py, "--dir", "d"], ["d"])):
            with self.subTest(run[2:]), tempfile.TemporaryDirectory() as d:
                subprocess.run(run, cwd=d, env=env, check=True, capture_output=True, timeout=120)
                self.assertEqual(sorted(os.listdir(d)), written)
        for page in ("README.md", "docs/GUIDE.md"):
            self.assertRegex((ROOT / page).read_text(encoding="utf-8"),
                             r"writes no file\. `--json` prints .*`--out FILE`.*`--dir DIR`")

    def test_each_file_that_it_writes_says_what_produced_it(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            plain_demo_into(d)
            for name in ("live.json", "resource-402.json", "offline.json"):
                doc = json.loads(Path(d, name).read_text(encoding="utf-8"))
                self.assertEqual(len(E.blocks(doc)), 1, name)
                self.assertEqual(problems(doc), moved_on(), name)
            ran = E.blocks(doc)[0]["checks"]
            self.assertEqual(set(ran), {i for i in cli.S.CATALOG if cli.RUNS["offline"](i)})

    def test_the_closing_line_the_junit_file_and_the_badge_say_one_number(self) -> None:
        for fault in (None, "no_402"):
            _, out, _, d = demo_run(fault)
            passed, of = map(int, re.search(r"^(\d+)/(\d+) checks pass", out, re.M).groups())  # type: ignore[union-attr]
            with tempfile.TemporaryDirectory() as to:
                junit, badge = os.path.join(to, "j.xml"), os.path.join(to, "b.json")
                said("report", "--dir", d, "--junit", junit, "--badge", badge)
                suites = ET.parse(junit).getroot()
                self.assertEqual(len(list(suites.iter("testcase"))), of, fault)
                self.assertEqual(of - len(list(suites.iter("failure"))), passed, fault)
                if fault is None:
                    self.assertEqual(json.loads(Path(badge).read_text(encoding="utf-8"))["message"], f"pass {passed}/{of}")


class DemoReport(unittest.TestCase):
    def test_the_report_that_either_demo_prints_is_taken_by_evidence_verify(self) -> None:
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        for run in (["node", str(ROOT / "ts/dist/src/cli.js")], [sys.executable, "-m", "x402conf"]):
            with self.subTest(run[0]):
                r = subprocess.run([*run, "demo", "--json"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr[-400:])
                doc = json.loads(r.stdout)
                self.assertEqual(doc["schema"], "x402-conformance.report/1")
                self.assertTrue(doc["summary"])
                self.assertEqual(len(E.blocks(doc)), 1)
                self.assertEqual(problems(doc), moved_on())


class Table(unittest.TestCase):
    """The guide's table of what `x402conf resource` grades: each row says what runs on loopback show, or it is red."""

    V2 = {"scheme": "exact", "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "amount": "10000", "maxTimeoutSeconds": 60,
          "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "payTo": cli.DEMO_FEE_PAYER,
          "extra": {"feePayer": cli.DEMO_FEE_PAYER}}
    USDC = {"scheme": "exact", "network": "eip155:84532", "amount": "10000", "maxTimeoutSeconds": 60,
            "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
            "extra": {"name": "USDC", "version": "2"}}
    # the options that add no check: a new option of the command stands here or in the table
    ADD_NONE = frozenset("""--help --json --list-checks --timeout --known-faults --fail-on-warning
        --fail-on-unsupported --fail-on-error --openapi --url
        --out --min-interval --max-requests --start --facilitator-env --offers --log --share""".split())

    def setUp(self) -> None:
        outer = self

        class Shop(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def answer(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                base = f"http://{self.headers['Host']}"
                offers = [outer.USDC if self.path == "/evm" else outer.V2]
                terms: dict[str, Any] = {"x402Version": 2, "error": "pay", "accepts": offers,
                                         "resource": {"url": base + self.path}}
                if self.path == "/bazaar":
                    info = {"input": {"type": "http", "method": "GET"}}
                    terms["extensions"] = {"bazaar": {"info": info, "schema": {"type": "object"}}}
                status, body = 402, b"{}"
                headers = {"PAYMENT-REQUIRED": base64.b64encode(json.dumps(terms).encode()).decode()}
                if self.path == "/v1":
                    old = {k: v for k, v in outer.V2.items() if k != "amount"}
                    old |= {"maxAmountRequired": "10000", "network": "solana-devnet", "resource": base + "/v1",
                            "description": "x", "mimeType": "text/plain"}
                    body, headers = json.dumps({"x402Version": 1, "error": "pay", "accepts": [old]}).encode(), {}
                if self.path == "/free":
                    status, headers = 200, {}
                if self.path == "/.well-known/x402":
                    status, headers, body = 200, {}, json.dumps({"version": 1, "resources": [base + "/paid"]}).encode()
                self.send_response(status)
                for k, v in {"Content-Type": "application/json", "Content-Length": str(len(body)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            do_GET = do_POST = do_HEAD = answer  # noqa: N815
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def graded(self, *args: str) -> set[str]:
        _, out, err = said("resource", *args)
        self.assertTrue(out, err)
        return {c["check"].split()[0] for r in json.loads(out)["results"] for c in r.get("checks", [])}

    def test_each_row_is_what_a_run_shows(self) -> None:
        guide = (ROOT / "docs/GUIDE.md").read_text(encoding="utf-8").split("Which of them `x402conf resource` grades", 1)[1]
        table = guide.split("No other option adds", 1)[0]
        rows = [(a.strip(), b.strip()) for a, b in re.findall(r"^\| (.+?) \| (.+?) \|$", table, re.M)][1:]
        with tempfile.TemporaryDirectory() as d:
            body, mine = Path(d, "body.json"), Path(d, "mine.json")
            body.write_text('{"q": 1}', encoding="utf-8")
            row = {"url": self.base + "/paid", "source": "generated",
                   **{k: self.V2[k] for k in ("network", "asset", "amount", "payTo")}}
            mine.write_text(json.dumps({"schema": "x402-conformance.advertised/1", "origins": [self.base], "rows": [row]}),
                            encoding="utf-8")
            paid = self.base + "/paid"
            runs: dict[str, list[tuple[str, ...]]] = {
                "a 402 with": [(paid,)], "a 402 of version 1": [(self.base + "/v1",)],
                "another status": [(self.base + "/free",), ("http://127.0.0.1:1/paid",)],
                "the 402 carries": [(self.base + "/bazaar",)], "the 402 has an EVM": [(self.base + "/evm",)],
                "`--method POST": [(paid, "--method", "POST", "--body", str(body))],
                "`--well-known`": [(paid, "--well-known"), (paid, "--well-known-url", self.base + "/.well-known/x402")],
                "`--unpaid-head`": [(paid, "--unpaid-head")],
                "`--malformed-header`": [(paid, "--malformed-header")],
                "`--advertised": [("--advertised", str(mine))]}
            usual = self.graded(paid)
            self.assertEqual(len(rows), len(runs), rows)
            named: set[str] = set()
            for what, checks in rows:
                with self.subTest(what):
                    mine_now = [r for k, r in runs.items() if what.startswith(k)]
                    self.assertEqual(len(mine_now), 1, "a row without a run of its own")
                    want = set(re.findall(r"[PR]\d+a?", checks))
                    named |= want
                    for args in mine_now[0]:
                        self.assertEqual(self.graded(*args), want | (usual if checks.startswith("also") else set()), args)
        self.assertEqual(named, {i for i in cli.S.CATALOG if cli.RUNS["resource"](i)}, "each check has its row")
        options = set(re.findall(r"(--[a-z-]+)", said("resource", "--help")[1].split("positional arguments")[0]))
        in_the_table = set(re.findall(r"--[a-z-]+", " ".join(what for what, _ in rows)))
        self.assertEqual(options, (self.ADD_NONE - {"--help"}) | in_the_table, "a new option: does it add a check?")


class Pages(unittest.TestCase):
    def test_every_page_that_shows_the_demo_or_the_self_test_names_what_it_runs(self) -> None:
        seen = []
        for page in our_files(ROOT, {"evidence", "walks"}):
            if page.suffix != ".md":
                continue
            for line in page.read_text(encoding="utf-8").splitlines():
                m = re.match(r"pipx run --spec x402-conformance x402conf (demo|offline) +#(.*)", line)
                if m:
                    seen.append((str(page.relative_to(ROOT)), m[1]))
                    runs = {i for i in cli.S.CATALOG if cli.RUNS[m[1]](i)}
                    mock = {i for i in runs if i[0] in "SP" and i != "S5"}   # the self-test in words, without its ids
                    self.assertIn(ids(m[2]), [runs, mock] if m[1] == "demo" else [runs], line)
        self.assertLessEqual({(p, "demo") for p in ("README.md", "docs/GUIDE.md", "docs/RUN-IT-YOURSELF.md", "docs/USING.md")}
                             | {("docs/USING.md", "offline")}, set(seen))


class TwoLives(unittest.TestCase):
    """`live` asks a payment service in Python and a paid route in TypeScript. Neither changes; both say so."""
    KINDS: Any = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}], "extensions": [], "signers": {}}

    @contextlib.contextmanager
    def address(self, answers: dict[str, tuple[int, dict[str, str], bytes]]) -> Iterator[tuple[str, list[str]]]:
        asked: list[str] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                asked.append(f"{self.command} {self.path}")
                status, headers, body = answers.get(self.path, (404, {}, b"{}"))
                self.send_response(status)
                for k, v in {"content-type": "application/json", "content-length": str(len(body)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            do_HEAD = do_GET

            def log_message(self, *_: Any) -> None:
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{srv.server_address[1]}", asked
        finally:
            srv.shutdown()
            srv.server_close()

    def ts(self, *args: str) -> tuple[int, str, str]:
        r = subprocess.run(["node", str(ROOT / "ts/dist/src/cli.js"), *args], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def test_the_guides_sentence_is_what_each_live_runs(self) -> None:
        guide = (ROOT / "docs/GUIDE.md").read_text(encoding="utf-8").splitlines()
        line = next(x for x in guide if x.startswith("**One word, two"))
        python, typescript = line.split("`x402conf-svm live`")

        def named(text: str) -> set[str]:
            return ids(text) | set(re.findall(r"\bR\d+a?\b", text))
        lists = [{c["id"] for c in json.loads(out)["checks"]} for out in (said("live", "--list-checks")[1],
                                                                         self.ts("live", "--list-checks")[1])]
        self.assertEqual([named(python), named(typescript)], lists)
        self.assertFalse(lists[0] & lists[1])
        self.assertIn("x402conf-svm live", " ".join(said("live", "--help")[1].split()))
        self.assertIn("x402conf live", self.ts("--help")[1])

    def test_typescripts_live_and_both_resource_name_the_other_command_at_a_payment_service(self) -> None:
        body = json.dumps(self.KINDS).encode()
        with self.address({"/supported": (200, {}, body), "/paid": (200, {}, b'{"kinds":"none"}')}) as (at, asked):
            for how, run in (("ts live", lambda u: self.ts("live", "--url", u)),
                             ("ts resource", lambda u: self.ts("resource", u)),
                             ("py resource", lambda u: said("resource", u))):
                with self.subTest(how):
                    asked.clear()
                    _, out, err = run(at + "/supported")
                    self.assertEqual(asked, ["GET /supported"], "no request more")
                    p1 = next(c for c in rows(out) if c["check"].startswith("P1 "))
                    self.assertFalse(p1["pass"])
                    self.assertEqual(p1["detail"]["other_command"], A.A_PAYMENT_SERVICE)
                    self.assertIn(A.A_PAYMENT_SERVICE, err)
                    self.assertNotIn(A.A_PAYMENT_SERVICE, run(at + "/paid")[1])
            # the address without /supported: live alone asks whether it is one
            _, out, err = self.ts("live", "--url", at)
            for text in (rows(out)[0]["detail"]["other_command"], err):
                self.assertIn("`x402conf live FACILITATOR_URL`", text)

    def test_pythons_live_names_the_other_command_at_a_paid_route(self) -> None:
        offer = base64.b64encode(json.dumps({"x402Version": 2, "accepts": []}).encode()).decode()
        answers = {"/a/supported": (402, {"payment-required": offer}, b"{}"), "/b/supported": (402, {}, b'{"accepts":[]}'),
                   "/c/supported": (200, {}, b'{"x402Version":1,"accepts":[]}'), "/e/supported": (200, {}, b"<p>hello</p>"),
                   "/f/supported": (500, {}, b"{}"), "/g/supported": (429, {}, b"{}"),
                   "/h/supported": (200, {}, json.dumps(self.KINDS).encode())}
        want = {"a": A.A_PAID_ROUTE, "b": A.A_PAID_ROUTE, "c": A.A_PAID_ROUTE, "d": A.LIVE_ASKS_A_SERVICE,
                "e": A.LIVE_ASKS_A_SERVICE, "f": None, "g": None, "h": None}
        with self.address(answers) as (at, asked):
            for path, hint in want.items():
                with self.subTest(path):
                    asked.clear()
                    code, out, err = said("live", f"{at}/{path}")
                    self.assertEqual((code, asked), (0, [f"GET /{path}/supported"]))
                    self.assertEqual(rows(out)[0]["detail"].get("other_command"), hint)
                    self.assertEqual(err.count("x402conf resource URL"), 1 if hint else 0, err)

    def test_each_report_holds_its_run_where_the_page_says_and_verify_takes_it(self) -> None:
        page = (ROOT / "docs/RESULT-BUNDLE.md").read_text(encoding="utf-8")
        table = {k: v for k, v in re.findall(r"^\| ([^|]+) \| ([^|]+) \|$", page, re.M) if "x402conf" in k}
        offer = base64.b64encode(json.dumps({"x402Version": 2, "accepts": []}).encode()).decode()
        with self.address({"/supported": (200, {}, json.dumps(self.KINDS).encode()),
                           "/paid": (402, {"payment-required": offer}, b"{}")}) as (at, _):
            ran = {"x402conf live": said("live", at), "x402conf resource": said("resource", at + "/paid"),
                   "x402conf-svm live": self.ts("live", "--url", at + "/paid", "--min-interval", "0"),
                   "x402conf-svm resource": self.ts("resource", at + "/paid"),
                   "x402conf-svm probe": self.ts("probe", "--resource", at + "/paid", "--port", "0"),
                   "x402conf offline": said("offline")}
        on_the_page = {c for k in table for c in re.findall(r"`(x402conf(?:-svm)? [a-z]+)`", k)}
        self.assertEqual(set(ran), on_the_page)
        for command, (_, out, err) in ran.items():
            with self.subTest(command):
                doc = json.loads(out)
                where = next(v for k, v in table.items() if f"`{command}`" in k)
                if where.startswith("`results`"):
                    for r in doc["results"]:
                        self.assertTrue(r["target"] and r["checks"] and isinstance(r["evidence"], dict))
                else:
                    self.assertEqual(len(doc["provenance"]["run"]), 13)
                    for name in re.findall(r"`(target|resource|checks)`", where):
                        self.assertTrue(doc[name], name)
                    self.assertIsInstance(doc["results"] if "results" in doc else [], dict if "by its name" in where else list)
                self.assertEqual(len(E.blocks(doc)), 1, err)
                self.assertEqual(problems(doc), moved_on())

    def test_a_live_report_is_taken_by_evidence_verify(self) -> None:
        with self.address({"/supported": (200, {}, json.dumps(self.KINDS).encode())}) as (at, _), \
                tempfile.TemporaryDirectory() as d:
            out = said("live", at, "--evidence", d)[1]
            for text in (out, Path(d, "run.json").read_text(encoding="utf-8")):
                doc = json.loads(text)
                self.assertEqual(len(E.blocks(doc)), 1)
                self.assertEqual(problems(doc), moved_on())


class Alone(unittest.TestCase):
    """A shop on the stock packages, started without a payment service: what its page says of it."""

    def test_the_stock_shops_answer_500_as_their_pages_say(self) -> None:
        for name in ("express", "hono"):
            with self.subTest(name), socket.socket() as gone, tempfile.TemporaryDirectory() as d:
                gone.bind(("127.0.0.1", 0))   # taken and not listening: nobody answers there
                port = free_port()
                env = {**os.environ, "PORT": str(port), "X402_FACILITATOR_URL": f"http://127.0.0.1:{gone.getsockname()[1]}",
                       "PAY_TO_SOLANA": cli.DEMO_FEE_PAYER, "PAY_TO_EVM": "0x789Df09f16803E86c01b6DF944eDB852504a1510"}
                shop = subprocess.Popen(["node", str(ROOT / f"ts/dist/example/{name}-server.js")], env=env, cwd=d,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    status = 0
                    for _ in range(100):
                        try:
                            urllib.request.urlopen(f"http://127.0.0.1:{port}/paid", timeout=20)
                        except urllib.error.HTTPError as e:
                            status = e.code
                            e.close()
                            break
                        except OSError:
                            time.sleep(0.1)
                    self.assertEqual(status, 500)
                finally:
                    shop.kill()
                    shop.wait()
                self.assertIn("it answers 500 to everybody", (ROOT / f"examples/{name}/README.md").read_text(encoding="utf-8"))


class Order(unittest.TestCase):
    CASES = ((["--list-checks", "resource"], "resource --list-checks"), (["--json", "demo"], "demo --json"),
             (["--timeout", "5", "resource", "http://127.0.0.1:1/a b"], "resource 'http://127.0.0.1:1/a b' --timeout 5"),
             (["--fail-on-unsupported", "live", "http://127.0.0.1:1"], "live http://127.0.0.1:1 --fail-on-unsupported"))

    def test_an_option_before_its_command_gets_the_line_to_write(self) -> None:
        for args, right in self.CASES:
            with self.subTest(args):
                self.assertEqual(said(*args), (2, "", f"x402conf: {BEHIND} x402conf {right}\n"))
        code, _, err = said("--nonsense")
        self.assertEqual(code, 2)
        self.assertNotIn("goes behind", err)
        self.assertEqual(said("--version")[0], 0)

    def test_the_other_language_says_the_same(self) -> None:
        for args, right in self.CASES:
            with self.subTest(args):
                r = subprocess.run(["node", str(ROOT / "ts/dist/src/cli.js"), *args], capture_output=True, text=True,
                                   timeout=60)
                self.assertEqual((r.returncode, r.stdout, r.stderr),
                                 (2, "", f"x402conf-svm: {BEHIND} x402conf-svm {right}\n"))


class Crash(unittest.TestCase):
    def test_the_line_for_r14_runs_as_it_stands_on_the_page(self) -> None:
        page = (ROOT / "ts/README.md").read_text(encoding="utf-8")
        line = next(x for x in page.splitlines() if x.startswith("`node ts/dist/") and "CRASH_STORE" in x).strip("`")
        with http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler) as free:
            port = str(free.server_address[1])
        with tempfile.TemporaryDirectory() as d:
            out = Path(d, "r.json")
            mine = line.replace("4030", port).replace("r14-store.json", str(Path(d, "store.json")))
            r = subprocess.run(["sh", "-c", f"{mine} --port 0 --out '{out}'"], cwd=ROOT, capture_output=True, text=True,
                               timeout=120, env={**os.environ, "PAY_TO_SOLANA": cli.DEMO_FEE_PAYER})
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
            r14 = [x["status"] for x in json.loads(out.read_text(encoding="utf-8"))["results"] if x["check"].startswith("R14 ")]
            self.assertEqual(r14, ["pass"])
            self.assertTrue(Path(d, "store.json").is_file(), "the record is where the page says")


class Shallow(unittest.TestCase):
    def test_a_clone_without_the_releases_tag_is_told_which_catalogue_was_taken(self) -> None:
        ident = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        with tempfile.TemporaryDirectory() as d:
            full, flat = Path(d, "full"), Path(d, "flat")
            for f in ("src/x402conf/source_commit.py", "tools/source_commit.py", "ts/src/source-commit.ts",
                      "agent/catalog.json"):
                (full / f).parent.mkdir(parents=True, exist_ok=True)
                (full / f).write_bytes((ROOT / f).read_bytes())

            def git(*a: str) -> None:
                subprocess.run(["git", *ident, *a], check=True, capture_output=True)
            scratch.init(full)
            git("-C", str(full), "add", "-A")
            git("-C", str(full), "commit", "-q", "-m", "the release")
            git("-C", str(full), "tag", f"v{cli.__version__}")
            git("-C", str(full), "commit", "-q", "--allow-empty", "-m", "after it")
            scratch.clone(f"file://{full}", flat, "--depth", "1", "--no-tags")
            doc = {"evidence": E.block([], "http://127.0.0.1:1/paid", "cli-py")}
            tag = [n for n in E.verify(doc, root=full)[1] if n.startswith("catalogue_sha256")]
            self.assertEqual(tag, [], "the tag was read")
            bad, notes = E.verify(doc, root=flat)
            self.assertEqual([x for x in bad if x.startswith("catalogue")], [])
            told = [n for n in notes if n.startswith("catalogue_sha256")]
            self.assertEqual(len(told), 1, notes)
            self.assertRegex(told[0], r"held against the catalogue of this copy.*shallow.*git fetch --tags --unshallow")
            doc["evidence"]["suite_version"] = "9.9.9"
            self.assertRegex(" ".join(E.verify(doc, root=flat)[0]), r"9\.9\.9 is not known here.*git fetch --tags --unshallow")


if __name__ == "__main__":
    sys.exit(unittest.main())
