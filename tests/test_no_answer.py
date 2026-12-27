"""XC-431: an address that gives no answer is not graded, and is never softer than a failure. The servers are on loopback."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
import auto_listing as AL  # noqa: E402
from x402conf import cli as C  # noqa: E402
from x402conf import harness as H  # noqa: E402
from x402conf import watch as W  # noqa: E402

OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "10000",
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}}


class Seller(BaseHTTPRequestHandler):
    """/paid asks for payment at once, /late after half a second, /status/N answers N, /cut breaks off inside its body."""

    def do_GET(self) -> None:
        if self.path == "/late":
            time.sleep(0.5)
        status = int(self.path[8:]) if self.path.startswith("/status/") else 402
        self.send_response(status)
        if status == 402:
            terms = {"x402Version": 2, "resource": {"url": f"http://{self.headers['Host']}{self.path}"}, "accepts": [OFFER]}
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(terms).encode()).decode())
        self.send_header("content-length", "50" if self.path == "/cut" else "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_a: Any) -> None:
        pass


class Silent:
    """A port that takes a connection and says nothing."""

    def __enter__(self) -> str:
        self.s = socket.create_server(("127.0.0.1", 0))
        return f"http://127.0.0.1:{self.s.getsockname()[1]}"

    def __exit__(self, *_a: Any) -> None:
        self.s.close()


def nobody() -> str:
    """An address on which nothing listens. No program is handed port 1 by chance, and it refuses on every system: macOS
    says nothing at all on a port that is bound and not listening."""
    return "http://127.0.0.1:1"


def run(*args: str) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = C.main(list(args))
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


class NoAnswer(unittest.TestCase):
    server: ThreadingHTTPServer
    seller: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Seller)
        cls.seller = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def p1(self, url: str, timeout: float = 5) -> dict[str, Any]:
        return next(dict(c) for c in H.run_resource(url, timeout=timeout)["checks"] if c["check"].startswith("P1 "))

    def test_three_servers_three_words_silent_late_but_in_time_and_wrong(self) -> None:
        with Silent() as url:
            silent = self.p1(url + "/paid", timeout=1)
        self.assertEqual((silent["pass"], silent["status"]), (False, "unsupported"))
        self.assertEqual(silent["detail"]["not_graded"], "no answer in 1 s")
        self.assertGreaterEqual(silent["detail"]["waited_s"], 0.9)
        late = self.p1(self.seller + "/late")
        self.assertTrue(late["pass"])
        self.assertNotIn("status", late)
        wrong = self.p1(self.seller + "/status/200")
        self.assertFalse(wrong["pass"])
        self.assertNotIn("status", wrong)
        self.assertNotIn("not_graded", wrong["detail"])
        refused = self.p1(nobody() + "/paid")
        self.assertEqual((refused["status"], refused["detail"]["not_graded"]), ("unsupported", "the connection was refused"))

    def test_a_status_of_any_kind_is_an_answer_and_is_graded_as_before(self) -> None:
        for path in ("/status/200", "/status/500", "/status/503"):
            got = self.p1(self.seller + path)
            self.assertEqual((got["pass"], got.get("status")), (False, None), path)
        for path in ("/status/301", "/status/404"):
            self.assertEqual(self.p1(self.seller + path).get("status"), "not_applicable", path)
        # a status came and the body broke off, or is too slow: an answer that can't be read, and no silence
        cut = self.p1(self.seller + "/cut", timeout=1)
        self.assertNotEqual(cut.get("status"), "unsupported")
        self.assertIsNone(H.no_answer(urllib.error.HTTPError("http://x", 503, "", None, None), 15))  # type: ignore[arg-type]
        self.assertIsNone(H.no_answer(ValueError("response larger than 1 MiB"), 15))
        # a name that doesn't resolve and a TLS failure are no answer; an error of our own code is none of these
        self.assertEqual(H.no_answer(urllib.error.URLError(socket.gaierror(8, "x")), 15), "the name does not resolve")
        self.assertEqual(H.no_answer(urllib.error.URLError(ssl.SSLError(1, "x")), 15), "the TLS connection failed")
        self.assertIsNone(H.no_answer(KeyError("x"), 15))

    def test_a_facilitator_that_gives_no_answer_is_not_graded_by_s0(self) -> None:
        with Silent() as url:
            s0 = dict(H.run_live(url, timeout=1)["checks"][0])
        self.assertEqual((s0["check"], s0["pass"], s0["status"]), (H.S0, False, "unsupported"))
        self.assertEqual(s0["detail"]["not_graded"], "no answer in 1 s")
        wrong = dict(H.run_live(self.seller, timeout=5)["checks"][0])   # /supported answers 402 here
        self.assertEqual((wrong["pass"], wrong.get("status")), (False, None))

    def test_no_answer_is_never_softer_than_a_failure_in_the_same_place(self) -> None:
        dead = nobody()
        for cmd, url in (("resource", dead + "/paid"), ("live", dead)):
            for flags in ((), ("--fail-on-error",)):
                code, doc, err = run(cmd, "--min-interval", "0", *flags, url)
                self.assertEqual(code, 2, (cmd, flags))
                self.assertIn("1 of 1 gave no answer", err.strip().splitlines()[-1])
        self.assertEqual(run("resource", "--min-interval", "0", self.seller + "/status/200")[0], 0)
        self.assertEqual(run("resource", "--min-interval", "0", "--fail-on-error", self.seller + "/status/200")[0], 1)
        with tempfile.TemporaryDirectory() as d:
            _, doc, _ = run("resource", "--min-interval", "0", dead + "/paid")
            Path(d, "resource-402.json").write_text(json.dumps(doc), encoding="utf-8")
            # the Action keeps the results of a run that ends with 2, and removes the empty file of one that could not start
            action = (ROOT / "action.yml").read_text("utf-8")
            step = re.search(r"python3 -m x402conf resource \$X402C_TARGETS > .*?\n.*?(?= {3}#)", action)
            assert step
            for url, kept in ((dead + "/paid", True), ("ftp://x --no-such-flag", False)):
                shell = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "X402C_DIR": d, "X402C_TARGETS": url}
                subprocess.run(["bash", "-c", step.group(0)], env=shell, capture_output=True, check=True, timeout=60)
                self.assertEqual(Path(d, "resource-402.json").exists(), kept, url)
            Path(d, "resource-402.json").write_text(json.dumps(doc), encoding="utf-8")
            env = {"X402C_DIR": d, "X402C_WANT_402": "true", "GITHUB_OUTPUT": os.path.join(d, "out")}
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(C.action_summary(env), 2)
                self.assertEqual(C.action_summary({**env, "X402C_FAIL": "false"}), 0)
            self.assertIn("::error title=x402 Conformance::", said.getvalue())
            self.assertIn("P1 not graded: the connection was refused", said.getvalue())
            self.assertIn("result=fail", Path(d, "out").read_text(encoding="utf-8"))
            for flags in ((), ("--fail-on-error",)):
                files = ("--junit", os.path.join(d, "j.xml"), "--sarif", os.path.join(d, "s.json"))
                self.assertEqual(run("report", *flags, *files, "--dir", d)[0], 2)
            self.assertIn('failures="1"', Path(d, "j.xml").read_text(encoding="utf-8"))
            self.assertIn("P1 not graded: the connection was refused", Path(d, "j.xml").read_text(encoding="utf-8"))
            self.assertIn("was not graded: the connection was refused", Path(d, "s.json").read_text(encoding="utf-8"))

    def test_one_dead_address_among_good_ones_is_counted_in_the_last_line(self) -> None:
        urls = (self.seller + "/paid", nobody() + "/paid", self.seller + "/late")
        code, doc, err = run("resource", "--min-interval", "0", *urls)
        self.assertEqual((code, len(doc["results"])), (0, 3))
        self.assertIn("1 of 3 gave no answer", err.strip().splitlines()[-1])
        self.assertEqual(run("resource", "--min-interval", "0", "--fail-on-error", *urls)[0], 2)

    def test_no_answer_makes_no_row_no_badge_and_no_listing(self) -> None:
        got = H.run_resource(nobody() + "/paid", timeout=2)
        report = C.make_report("resource-402", got["target"], got["checks"])
        self.assertIsNotNone(C.why_no_badge(report))
        self.assertEqual((report["summary"]["failed"], report["summary"]["unsupported"]), (0, True))
        rows = [{"id": "P1", "target": got["target"], **{k: v for k, v in got["checks"][0].items() if k != "status"}}]
        self.assertEqual((C.badge(rows)["message"], C.badge(rows)["color"]), ("no answer", "red"))
        # the listing wants every check of the 402 passed in the signed run; a run without an answer has none
        self.assertIn("P1", AL.GRADED_URL)
        self.assertFalse(any(c["pass"] for c in got["checks"]))
        self.assertEqual(got["buyer_facts"]["offers"] if "buyer_facts" in got else "not_tested", "not_tested")

    def test_a_failure_goes_before_no_answer_and_no_answer_before_unsupported(self) -> None:
        wrong, dead, good = self.seller + "/status/200", nobody() + "/paid", self.seller + "/paid"
        self.assertEqual(run("resource", "--min-interval", "0", "--fail-on-error", wrong, dead)[0], 1)
        self.assertEqual(run("resource", "--min-interval", "0", "--fail-on-error", "--fail-on-unsupported", good, dead)[0], 2)
        self.assertEqual(run("resource", "--min-interval", "0", "--fail-on-unsupported", good, dead)[0], 3)
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(C.finish_exit("x", True, ["P1"], True, (1, 2), True), 1)
            self.assertEqual(C.finish_exit("x", False, ["R3"], True), 3)
            self.assertEqual(C.finish_exit("x", False, ["R3"], False), 0)

    def test_the_watch_tells_of_an_address_that_stopped_answering(self) -> None:
        url = self.seller + "/paid"
        state, first = W.watch(url, None, sleep=lambda _s: None)
        self.assertEqual((first["graded"], first["events"]), (True, []))

        def gone(*_a: Any, **_k: Any) -> Any:
            raise urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
        _, second = W.watch(url, state, opener=gone, sleep=lambda _s: None)
        self.assertEqual([e["kind"] for e in second["events"]], ["no_answer"])


if __name__ == "__main__":
    unittest.main()
