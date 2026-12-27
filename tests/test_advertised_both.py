"""P17 in both languages: `x402conf resource --advertised` and `x402conf-svm resource --advertised` read the same list, ask the
same server and must give the same answer: the verdict, the id, the words, the exit code and the refusal. The Action hands its
input `advertised` to the same check."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tests.test_advertised import EVM, SVM, answer, row

from x402conf import advertised as AD
from x402conf import ci_file as CF

ROOT = Path(__file__).resolve().parents[1]
NODE_CLI = ROOT / "ts/dist/src/cli.js"
PROGRAMS = {"python": [sys.executable, "-m", "x402conf"], "node": ["node", str(NODE_CLI)]}
BODY = b'{"jsonrpc": "2.0", "q": "\xff\x00"}'  # no text: the bytes of the file are what is sent
LOWER = {**EVM, "asset": EVM["asset"].lower(), "payTo": EVM["payTo"].upper().replace("0X", "0x")}
V1 = {"scheme": "exact", "network": "base-sepolia", "asset": EVM["asset"], "payTo": EVM["payTo"], "maxAmountRequired": "10000"}


class Shop:
    """A seller on loopback that keeps each request. Its two paid routes are /a and /b; the others are its faults."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str, str | None, str | None, bytes]] = []
        shop = self
        header = {
            "/a": [EVM],
            "/b": [SVM],
            "/both": [SVM, EVM],
            "/turned": [EVM, SVM],
            "/dear": [{**EVM, "amount": "20000"}],
            "/odd": [{**EVM, "amount": 10000}],
            "/bare": [{k: v for k, v in EVM.items() if k != "amount"}],
            "/null": [{**EVM, "amount": None, "maxAmountRequired": "10000"}],
            "/list": [{**EVM, "payTo": ["x", {"y": True}]}],
            "/none": [],
            "/large": [{**EVM, "extra": {"note": "x" * 20_000}}],
        }

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self) -> None:
                sent = self.rfile.read(int(self.headers.get("content-length") or 0))
                shop.seen.append((self.command, self.path, self.headers.get("content-type"), self.headers.get("accept"), sent))
                if self.path == "/cut":
                    self.close_connection = True
                    return
                out = b"{}"
                self.send_response(
                    {"/free": 200, "/moved": 302, "/broken": 500}.get(
                        self.path, 402 if self.path in (*header, "/v1", "/v2-body", "/junk", "/empty") else 404
                    )
                )
                if self.path in header:
                    self.send_header("PAYMENT-REQUIRED", answer(*header[self.path]).decode())
                if self.path == "/junk":
                    self.send_header("PAYMENT-REQUIRED", "no base64 !")
                if self.path == "/moved":
                    self.send_header("Location", "/a")
                if self.path in ("/v1", "/v2-body"):
                    out = json.dumps(
                        {"x402Version": 1 if self.path == "/v1" else 2, "accepts": [V1 if self.path == "/v1" else EVM]}
                    ).encode()
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = do_PUT = do_PATCH = handle_any

            def log_message(self, *_a: Any) -> None:
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.at = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


def said(program: str, folder: Path, name: str, *flags: str) -> dict[str, Any]:
    """What one command answers, without what may differ: the program's name, its own request log, the time and the pace."""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    p = subprocess.run(
        [*PROGRAMS[program], "resource", "--advertised", name, *flags],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    )
    lines = [re.sub(r"^x402conf(-svm)?\b", "x402conf", x) for x in p.stderr.splitlines()]
    if not p.stdout:
        return {"exit": p.returncode, "refused": lines[:1] if program == "node" else lines[-1:]}
    doc = json.loads(p.stdout)
    (check,) = doc["results"][0]["checks"] if program == "python" else doc["checks"]
    assert "0 on a failed check unless --fail-on-error" in doc["exit_code_note"], "each report says how its own command ends"
    lines = [re.sub(r" at \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", " at TIME", x) for x in lines]
    for r in check["detail"]["rows"]:
        r.pop("ms", None)
        if "asked_at" in r:
            assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r.pop("asked_at")), r
    return {
        "exit": p.returncode,
        "id": check["check"].split()[0],
        "check": check["check"],
        "pass": check["pass"],
        "status": check.get("status") or ("pass" if check["pass"] else "fail"),
        "severity": check["severity"],
        "profile": check["profile"],
        "basis": check["basis"],
        "detail": check["detail"],
        "report": {k: doc[k] for k in ("verdict", "complete", "not_tested", "mode")},
        "ends": [
            re.sub(r"^x402conf resource:", "x402conf:", x)
            for x in lines
            if re.search("NOTHING WAS GRADED|not graded:|a warning stands", x)
        ],
        "target": doc["results"][0]["target"] if program == "python" else doc["target"],
        "said": lines[next(i for i, x in enumerate(lines) if re.fullmatch(r"\S+ rows \(\d+\):", x)) :],
    }


class Both(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.assertTrue(
            shutil.which("node") and NODE_CLI.exists(), "node and the built suite are needed: cd ts && npm run build"
        )
        self.shop = Shop()
        self.addCleanup(self.shop.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outer = Path(tmp.name)
        self.folder = self.outer / "list"
        (self.folder / "bodies").mkdir(parents=True)
        (self.folder / "bodies/q").write_bytes(BODY)

    def listed(self, *rows: Any, **more: Any) -> dict[str, Any]:
        return {"schema": AD.SCHEMA, "origins": [self.shop.at], "rows": list(rows), **more}

    def ask(self, doc: Any, *flags: str, name: str = "advertised.json") -> dict[str, Any]:
        """The one answer of both commands; a difference between them fails. `doc` None: no file is written."""
        if doc is not None:
            path = self.folder / "advertised.json"
            path.write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        got = {}
        for program in PROGRAMS:
            self.shop.seen.clear()
            got[program] = {**said(program, self.folder, name, *flags), "requests": list(self.shop.seen)}
        self.assertEqual(got["node"], got["python"])
        return got["python"]


# The table: the case, its list, the exit code with --fail-on-error, each row's result, and the words that say why.
At = Callable[[str], str]
MATCH = "answered 402 with the advertised terms"
CASES: list[tuple[str, Callable[[At], Any], int, list[str], list[str]]] = [
    ("match", lambda at: [row(at("/a"))], 0, ["pass"], [MATCH]),
    ("price changed", lambda at: [row(at("/dear"))], 1, ["fail"], ["no live offer has the advertised terms: amount differs"]),
    (
        "offer missing",
        lambda at: [row(at("/a"), SVM)],
        1,
        ["fail"],
        ["no live offer has the advertised terms: network, asset, payTo differ"],
    ),
    ("offer added", lambda at: [row(at("/both"))], 0, ["pass"], [MATCH]),
    (
        "different order",
        lambda at: [row(at("/both")), row(at("/turned")), row(at("/both"), SVM), row(at("/turned"), SVM)],
        0,
        ["pass"] * 4,
        [MATCH] * 4,
    ),
    ("two routes", lambda at: [row(at("/a")), row(at("/b"), SVM, source="hand-written")], 0, ["pass"] * 2, [MATCH] * 2),
    (
        "two routes, one gone",
        lambda at: [row(at("/a")), row(at("/gone"), source="hand-written")],
        1,
        ["pass", "fail"],
        [MATCH, "answered 404, not 402"],
    ),
    ("empty file", lambda _at: b"", 2, [], ["the list is not JSON that can be read"]),
    ("not JSON", lambda _at: b"{not json", 2, [], ["the list is not JSON that can be read"]),
    ("missing file", lambda _at: None, 2, [], ["the file is not there"]),
]


class Table(Both):
    def test_every_case_gets_the_same_answer_from_both_commands(self) -> None:
        for name, rows, code, results, why in CASES:
            with self.subTest(name):
                (self.folder / "advertised.json").unlink(missing_ok=True)
                doc = rows(lambda p: self.shop.at + p)
                got = self.ask(self.listed(*doc) if isinstance(doc, list) else doc, "--fail-on-error")
                self.assertEqual(got["exit"], code)
                if code == 2:
                    self.assertEqual(
                        got["refused"], [f"x402conf resource: --advertised advertised.json: {why[0]}; nothing was sent"]
                    )
                    self.assertEqual(got["requests"], [])
                    continue
                self.assertEqual((got["id"], got["status"]), ("P17", "pass" if code == 0 else "fail"))
                self.assertEqual([(r["result"], r["why"]) for r in got["detail"]["rows"]], list(zip(results, why, strict=True)))
                self.assertEqual(
                    got["said"][-1],
                    f"P17: {results.count('pass')} of {len(results)} rows passed, " f"{results.count('fail')} failed",
                )


class More(Both):
    def test_every_answer_of_a_server_is_named_with_the_same_words(self) -> None:
        paths = (
            "/free",
            "/moved",
            "/broken",
            "/none",
            "/junk",
            "/empty",
            "/odd",
            "/bare",
            "/null",
            "/list",
            "/v1",
            "/v2-body",
            "/cut",
        )
        got = self.ask(
            self.listed(
                *[row(self.shop.at + p) for p in paths],
                row(self.shop.at + "/a", LOWER),
                row(self.shop.at + "/b", {**SVM, "payTo": SVM["payTo"].swapcase()}),
            )
        )
        rows = {
            r["url"].removeprefix(self.shop.at) + ("" if i < len(paths) else "*"): r
            for i, r in enumerate(got["detail"]["rows"])
        }
        self.assertEqual(got["exit"], 0, "without --fail-on-error a failed row ends with 0, in both")
        for p, why in (
            ("/free", "answered 200 without asking for payment"),
            ("/broken", "answered 500, not 402"),
            ("/moved", "answered 302, not 402 (a redirect, not followed)"),
            ("/none", "answered 402 with no offer that can be read"),
            ("/junk", "answered 402 with no offer that can be read"),
            ("/cut", "gave no answer: the connection was closed before an answer"),
        ):
            self.assertEqual((rows[p]["result"], rows[p]["why"]), ("fail", why))
        self.assertEqual(
            [rows[p]["live"] for p in ("/odd", "/bare", "/null")], [{"amount": 10000}, {"amount": None}, {"amount": None}]
        )
        self.assertEqual(rows["/list"]["live"], {"payTo": '["x",{"y":true}]'})
        self.assertEqual(
            {p: rows[p]["result"] for p in ("/v1", "/v2-body", "/a*", "/b*")},
            {"/v1": "pass", "/v2-body": "pass", "/a*": "pass", "/b*": "fail"},
        )
        self.assertNotIn("/a", [p for _, p, *_ in got["requests"][: len(paths)]], "a redirect is not followed")
        self.shop.close()
        gone = self.ask(self.listed(row(self.shop.at + "/a")), "--fail-on-error")
        self.assertEqual((gone["exit"], gone["detail"]["rows"][0]["why"]), (1, "gave no answer: the connection was refused"))

    def test_the_one_answer_node_does_not_read_is_named_and_is_no_pass(self) -> None:
        """Headers past 16 KB in all: a limit of Node, which the Python command does not have (docs/ADVERTISED.md)."""
        (self.folder / "advertised.json").write_text(json.dumps(self.listed(row(self.shop.at + "/large"))), encoding="utf-8")
        python, node = (said(p, self.folder, "advertised.json", "--fail-on-error") for p in PROGRAMS)
        self.assertEqual((python["exit"], python["detail"]["rows"][0]["why"]), (0, MATCH))
        self.assertEqual((node["exit"], node["detail"]["rows"][0]["why"]),
                         (1, "gave an answer whose headers are larger than Node reads (16 KB in all)"))

    def test_the_options_do_the_same(self) -> None:
        a = row(self.shop.at + "/a")
        cut = self.ask(self.listed(a, a, a), "--max-requests", "2", "--fail-on-error")
        self.assertEqual((cut["exit"], cut["status"], cut["report"]["verdict"]), (1, "not_run", "not_graded"))
        self.assertEqual([r["result"] for r in cut["detail"]["rows"]], ["pass", "pass", "not_reached"])
        idle = self.listed({**a, "method": "POST"}, {**a, "method": "delete"})
        why = "no row was asked; row 1: the row says POST and names no body_file, and nothing is sent without one"
        nothing, plain = f"x402conf: NOTHING WAS GRADED (exit 2): {why}", "x402conf: warning: unsupported, not graded: P17"
        for flags, code, ends in (
            ((), 2, [plain, nothing]),
            (("--fail-on-warning",), 2, [plain, nothing]),
            (("--fail-on-error",), 1, [plain]),
            (("--fail-on-unsupported",), 3, [plain]),
            (("--fail-on-unsupported", "--fail-on-error"), 1, [plain]),
        ):
            with self.subTest(flags=flags):
                got = self.ask(idle, *flags)
                self.assertEqual((got["exit"], got["status"], got["requests"]), (code, "unsupported", []))
                self.assertEqual((got["ends"], got["detail"]["reason"], got["report"]["verdict"]), (ends, why, "not_graded"))
                self.assertIn("No row was graded, and that is no pass", got["said"][-1])
        # one graded row is enough, and a run that the cap cut short after one is no run that graded nothing
        some = self.ask(self.listed(a, {**a, "method": "POST"}), "--fail-on-warning")
        self.assertEqual((some["exit"], some["status"], some["ends"]), (0, "pass", []))
        short = self.ask(self.listed(a, a), "--max-requests", "1", "--fail-on-warning")
        self.assertEqual((short["exit"], short["status"], short["ends"]), (0, "not_run", []))
        # a failed row is a failure and no warning: --fail-on-error decides about it, --fail-on-warning does not
        wrong = self.listed(row(self.shop.at + "/dear"))
        self.assertEqual([self.ask(wrong, f)["exit"] for f in ("--fail-on-warning", "--fail-on-error")], [0, 1])
        off = self.ask(
            {
                "schema": AD.SCHEMA,
                "origins": ["https://shop.example"],
                "rows": [row("https://shop.example/a", method="POST", body_file="bodies/q")],
            },
            "--operator-permission",
            "  ",
        )
        self.assertEqual(off["detail"]["rows"][0]["why"], "a POST off loopback is sent only with --operator-permission")

    def test_a_row_with_a_body_sends_the_same_request(self) -> None:
        a = self.shop.at + "/a"
        got = self.ask(
            self.listed(
                row(a, method="post", body_file="bodies/q"),
                row(a, method="PUT", body_file="./bodies/../bodies/q", content_type="text/plain; charset=utf-8"),
            )
        )
        self.assertEqual(
            got["requests"],
            [
                ("POST", "/a", "application/json", "application/json", BODY),
                ("PUT", "/a", "text/plain; charset=utf-8", "application/json", BODY),
            ],
        )
        self.assertEqual(got["status"], "pass")

    def refused(self, doc: Any, says: str, **more: Any) -> None:
        got = self.ask(doc, **more)
        self.assertEqual((got["exit"], got["requests"]), (2, []), got)
        (line,) = got["refused"]
        self.assertRegex(line, r"^x402conf resource: --advertised .*" + says + ".*; nothing was sent$")

    def test_a_list_that_may_not_be_run_is_refused_with_the_same_words(self) -> None:
        good = row(self.shop.at + "/a")
        for doc, says in (
            (b"\xff{}", "not JSON"),
            (b"NaN", "not JSON"),
            (b"[" * 300 + b"]" * 300, "not JSON"),
            ([], "must say"),
            ({}, "must say"),
            (self.listed(good, schema="x"), "must say"),
            (self.listed(good, origins="x"), "names no origins"),
            (self.listed(good, origins=[7]), "origin 1 is not a string"),
            (self.listed(good, origins=[self.shop.at, "https://a'\"\u00e9.example"]), "is not an origin"),
            (self.listed(good, origins=["https://a.example?q"]), "is not an origin"),
            (self.listed(), "no rows"),
            (self.listed(rows={"0": good}), "no rows"),
            (self.listed(*[good] * 51), "has 51 rows and at most 50 are run"),
            (self.listed(good, "x"), "row 2 is not an object"),
            (self.listed({"url": self.shop.at, "amount": 5}), "row 1 has no network, asset, payTo, amount"),
            *(
                (self.listed({**good, **bad}), says)
                for bad, says in (
                    ({"source": ["generated"]}, "source is generated or hand-written"),
                    ({"method": "GET /x"}, "method is"),
                    ({"method": ""}, "method is"),
                    ({"method": None}, "method is"),
                    ({"body_file": 7}, "body_file is a string"),
                    ({"body_file": "bodies/q"}, "the row says GET"),
                    ({"content_type": "text/plain"}, "names none"),
                    ({"method": "POST", "body_file": "bodies/q", "content_type": "text/plain\r\nX: 1"}, "media type"),
                )
            ),
        ):
            with self.subTest(says=says, doc=str(doc)[:80]):
                self.refused(doc, says)
        self.refused(None, "the file is not there", name="nothing/here.json")
        self.refused(None, "it is a folder and no file", name="bodies")
        self.assertEqual(
            self.ask(b"\xef\xbb\xbf" + json.dumps(self.listed(good)).encode())["status"], "pass", "a byte order mark"
        )
        self.assertEqual(self.ask(self.listed(*[good] * 50))["exit"], 0)

    def test_an_address_is_read_the_same_way(self) -> None:
        good = "https://shop.example/a"
        for url, says in (
            ("https://other.example/a", "not one of the origins"),
            ("http://shop.example/a", "not https"),
            ("https://shop.example:8443/a", "not one of the origins"),
            ("https://shop.example.evil.example/a", "not one of the origins"),
            ("https://shop.example@other.example/a", "user part"),
            ("https://user:pw@shop.example/a", "user part"),
            ("https://shop.example\\@other.example/a", "no http"),
            ("file:///etc/passwd", "no http"),
            ("https://shop.example/a b", "no http"),
            ("ftp://shop.example/a", "no http"),
            ("https:/shop.example/a", "no http"),
            ("https:shop.example/a", "no http"),
            (" " + good, "no http"),
            ("https://shop.example:99999/a", "no http"),
            ("https://shop.example:x/a", "no http"),
            ("https://sh%6fp.example/a", "no http"),
            ("https://shop.example/caf\u00e9", "no http"),
            ("https://shop.example/x/../a", "no http"),
            ("https://shop.example/x/%2E%2e/a", "no http"),
            ("https://[::1/a", "no http"),
            ("https://[::g]/a", "no http"),
            ("https://\u017fhop.example/a", "no http"),
            ("http://127.1/a", "not https"),
            ("http://2130706433/a", "not https"),
            ("http://127.0.0.1.nip.io/a", "not https"),
            ("http://127.0.0.01/a", "not https"),
        ):
            with self.subTest(url=url):
                self.refused(
                    {"schema": AD.SCHEMA, "origins": ["https://shop.example"], "rows": [row(good), row(url)]},
                    "row 2: .*" + says,
                )
        port = self.shop.at.rsplit(":", 1)[1]
        same = self.ask(
            {
                "schema": AD.SCHEMA,
                "origins": [f"HTTP://LOCALHOST.:{port}/"],
                "rows": [row(f"http://localhost:0{port}/a?x=../y#z"), row(f"http://localhost:{port}/a..b/...")],
            }
        )
        self.assertEqual([r["status"] for r in same["detail"]["rows"]], [404, 404], "the same origin written another way")

    def test_a_body_file_that_may_not_be_sent_is_refused_with_the_same_words(self) -> None:
        (self.outer / "secret").write_text("{}", encoding="utf-8")
        for link, to in (
            ("link", self.outer / "secret"),
            ("out", self.outer),
            ("round", self.folder / "round"),
            ("deep", self.folder / "bodies"),
        ):
            os.symlink(to, self.folder / link)
        (self.folder / "big").write_bytes(b"x" * (AD.BODY_MAX + 1))
        for name, says in (
            ("../secret", "not in the folder"),
            (str(self.folder / "bodies/q"), "not in the folder"),
            ("link", "not in the folder"),
            ("out/secret", "not in the folder"),
            ("deep/../../secret", "not in the folder"),
            ("nothing", "is not there, or is no file"),
            ("bodies", "is not there, or is no file"),
            ("bodies/q/x", "is not there, or is no file"),
            ("round", "is not there, or is no file"),
            ("big", "is larger than 65536 bytes"),
            ("a\0b", "is no file name"),
            ('it\'s "\u00e9"', "is not there"),
        ):
            with self.subTest(name=name):
                self.refused(
                    self.listed(row(self.shop.at + "/a"), row(self.shop.at + "/a", method="POST", body_file=name)),
                    "row 2: body_file .*" + says,
                )
        self.assertEqual(self.ask(self.listed(row(self.shop.at + "/a", method="POST", body_file="deep/q")))["status"], "pass")

    def test_the_list_runs_alone(self) -> None:
        self.ask(self.listed(row(self.shop.at + "/a")), "--method", "get")
        got = self.ask(self.listed(row(self.shop.at + "/a")), "--share", "--body", "bodies/q", "--method", "POST")
        self.assertEqual((got["exit"], got["requests"]), (2, []))
        self.assertEqual(
            got["refused"],
            [
                "x402conf resource: --advertised runs the list alone and does not go with --method, --body, "
                "--share; nothing was sent"
            ],
        )


def step(name: str) -> str:
    """One step of action.yml, as text."""
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    at = text.index(f"    - name: {name}")
    return text[at : text.find("\n    - name:", at + 1)]


class Action(Both):
    def run_step(self, path: str, **env: str) -> tuple[int, Path, str]:
        """The step's own shell lines on this server, with the suite of this tree."""
        head, script = step("What you advertise").split("      run: |\n", 1)
        self.assertIn("if: inputs.advertised != ''\n", head)
        self.assertIn("        X402C_ADVERTISED: ${{ inputs.advertised }}\n", head)
        self.assertNotIn("${{", script, "no input stands in the shell lines as text")
        p = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", textwrap.dedent(script)],
            cwd=self.folder,
            capture_output=True,
            text=True,
            timeout=60,
            env={
                "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
                "PYTHONPATH": str(ROOT / "src"),
                "X402C_DIR": "out",
                "X402C_ADVERTISED": path,
                "X402C_TARGETS": "",
                **env,
            },
        )
        return p.returncode, self.folder / "out/resource-402.json", p.stdout + p.stderr

    def summary(self) -> tuple[int, str]:
        p = subprocess.run(
            [sys.executable, "-c", "import sys; from x402conf import cli; sys.exit(cli.action_summary())"],
            cwd=self.folder,
            capture_output=True,
            text=True,
            timeout=60,
            env={"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT / "src"), "X402C_DIR": "out", "X402C_WANT_402": "true"},
        )
        return p.returncode, p.stdout

    def test_the_input_reaches_the_check_and_its_failure_reaches_the_job(self) -> None:
        for path, code in (("/a", 0), ("/dear", 1)):
            (self.folder / "ours.json").write_text(json.dumps(self.listed(row(self.shop.at + path))), encoding="utf-8")
            rc, out, text = self.run_step("ours.json")
            self.assertEqual(rc, 0, text)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["mode"], "resource-advertised")
            self.assertIn("P17: ", text)
            self.assertEqual(self.summary()[0], code)
        # a list that is refused leaves no results, the last run's neither, and the summary says so
        rc, out, text = self.run_step("nothing.json")
        self.assertEqual((rc, out.exists()), (0, False), text)
        self.assertIn("the file is not there", text)
        code, said_it = self.summary()
        self.assertEqual(code, 1)
        self.assertIn("resource-402.json: the requested run produced no results", said_it)

    def test_a_list_of_rows_that_are_all_not_checked_is_red_and_the_job_says_why(self) -> None:
        a = row(self.shop.at + "/a", method="POST")
        (self.folder / "ours.json").write_text(json.dumps(self.listed(a, a)), encoding="utf-8")
        rc, out, text = self.run_step("ours.json")
        self.assertEqual((rc, out.exists(), self.shop.seen), (0, True, []), text)
        self.assertIn("NOTHING WAS GRADED (exit 2): no row was asked", text)
        code, said_it = self.summary()
        self.assertEqual(code, 1, "the job fails on it, as the command does with --fail-on-error")
        self.assertIn(f"::error title=x402 Conformance::{self.shop.at}: P17 ", said_it)
        # with a graded row beside them the job is green, and the step log counts the rows that were not checked
        (self.folder / "ours.json").write_text(json.dumps(self.listed(a, row(self.shop.at + "/a"))), encoding="utf-8")
        self.assertIn("1 not checked", self.run_step("ours.json")[2])
        self.assertEqual(self.summary()[0], 0)

    def test_a_hostile_value_is_one_argument_and_two_kinds_of_target_are_refused(self) -> None:
        self.run_step('a.json"; touch ran; $(touch ran) `touch ran` #')
        self.run_step("--help")
        self.assertFalse((self.folder / "ran").exists())
        rc, out, text = self.run_step("ours.json", X402C_TARGETS="https://api.example/paid")
        self.assertEqual((rc, out.exists()), (1, False))
        self.assertIn("::error title=x402 Conformance::", text)
        self.assertEqual(self.shop.seen, [])
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        self.assertLess(
            action.index("    - name: What you advertise"),
            action.index("    - name: Resource 402 checks"),
            "it is refused before the other step sends anything",
        )
        self.assertEqual(action.count("X402C_WANT_402: ${{ inputs.resources != '' || inputs.advertised != '' }}"), 3)


class Answers(Both):
    def test_the_catalogue_names_every_answer_the_two_commands_give(self) -> None:
        spec = importlib.util.spec_from_file_location("build_coverage", ROOT / "tools/build_coverage.py")
        assert spec is not None and spec.loader is not None
        made = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(made)
        a = row(self.shop.at + "/a")
        given = [self.ask(self.listed(*rows), *flags)["status"] for rows, flags in (
            ([a], ()), ([row(self.shop.at + "/dear")], ()), ([{**a, "method": "POST"}], ()), ([a, a], ("--max-requests", "1")))]
        self.assertEqual(given, ["pass", "fail", "unsupported", "not_run"])
        self.assertEqual(made.statuses("P17"), given)
        schema = json.loads((ROOT / "agent/schemas/catalog.schema.json").read_text(encoding="utf-8"))
        entry = schema["properties"]["checks"]["items"]["properties"]
        self.assertLessEqual(set(given), set(entry["statuses"]["items"]["enum"]))


class CiFile(Both):
    def test_a_report_of_such_a_run_gets_no_file_whichever_command_wrote_it(self) -> None:
        (self.folder / "advertised.json").write_text(json.dumps(self.listed(row(self.shop.at + "/a"))), encoding="utf-8")
        for program, command in PROGRAMS.items():
            p = subprocess.run(
                [*command, "resource", "--advertised", "advertised.json"],
                cwd=self.folder,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
                timeout=60,
            )
            (self.folder / "report.json").write_text(p.stdout, encoding="utf-8")
            with self.assertRaisesRegex(CF.NoFile, "ADVERTISED.md"):
                CF.ci_file(json.loads(p.stdout))
            for reader in PROGRAMS.values():
                q = subprocess.run(
                    [*reader, "ci-file", "--from", "report.json"],
                    cwd=self.folder,
                    capture_output=True,
                    text=True,
                    env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
                    timeout=60,
                )
                self.assertEqual((q.returncode, q.stdout), (2, ""), program)
                self.assertIn("ADVERTISED.md", q.stderr)


if __name__ == "__main__":
    unittest.main()
