"""A first answer that breaks off is graded alike in both languages. The Python port took half a status line for an answer (P1
fail), a head without its end for a whole one (P1 pass), and a body shorter than its content-length for all of it (P1 pass, P2
fail). A connection that closes inside the head brought no answer: not graded. One that closes inside the body brought a status
and an answer nobody could read: P1 fails. And an assetTransferMethod of null states none, as the TypeScript port has it."""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

from x402conf import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "ts", "dist", "src", "cli.js")
OK = b"HTTP/1.1 402 Payment Required\r\n"
NOT_GRADED, FAIL = "unsupported", "fail"
BROKEN = {
    "half-a-status-line": (b"HTTP/1.1 4", NOT_GRADED), "a-status-line-alone": (OK, NOT_GRADED),
    "one-header-and-no-end": (OK + b"content-type: application/json\r\n", NOT_GRADED),
    "half-a-header": (OK + b"content-ty", NOT_GRADED), "nothing": (b"", NOT_GRADED),
    "half-a-body": (OK + b"content-length: 50\r\n\r\n{}", FAIL),
    "half-a-chunk": (OK + b"transfer-encoding: chunked\r\n\r\n5\r\nab", FAIL),
}
WHOLE = {"no-length": OK + b"\r\n", "length-0": OK + b"content-length: 0\r\n\r\n",
         "bare-newlines": b"HTTP/1.1 402 x\ncontent-length: 2\n\n{}"}
OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "10000", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "maxTimeoutSeconds": 60,
         "extra": {"name": "USDC", "version": "2", "assetTransferMethod": None}}


def null_method() -> bytes:
    raw = json.dumps({"x402Version": 2, "error": "", "resource": {"url": "http://127.0.0.1/x"}, "accepts": [OFFER]}).encode()
    return OK + b"payment-required: " + base64.b64encode(raw) + b"\r\ncontent-length: 2\r\n\r\n{}"


class BrokenFirstAnswer(unittest.TestCase):
    def setUp(self) -> None:
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.base = f"http://127.0.0.1:{self.server.getsockname()[1]}/"
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        answers = {**{k: v[0] for k, v in BROKEN.items()}, **WHOLE, "null-method": null_method(),
                   "head": OK + b"content-length: 50\r\n\r\n",
                   "not-modified": b"HTTP/1.1 304 Not Modified\r\ncontent-length: 50\r\n\r\n"}
        while True:
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            with c:
                asked = b""
                while b"\r\n\r\n" not in asked:
                    asked += c.recv(4096) or b"\r\n\r\n"
                c.sendall(answers[asked.split(b" ")[1].decode().strip("/")])
                c.shutdown(socket.SHUT_WR)
                while c.recv(4096):
                    pass

    def python(self, name: str) -> dict[str, str]:
        return {r["check"].split(" ")[0]: str(r.get("status") or ("pass" if r["pass"] else "fail"))
                for r in harness.run_resource(self.base + name)["checks"]}

    def node(self, name: str) -> dict[str, str]:
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.json")
            subprocess.run([str(shutil.which("node")), CLI, "resource", "--url", self.base + name, "--out", out],
                           capture_output=True, timeout=120)
            with open(out, encoding="utf-8") as f:
                return {c["check"].split(" ")[0]: c["status"] for c in json.load(f)["checks"]}

    def test_an_answer_that_breaks_off_is_no_pass_of_p1(self) -> None:
        for name, (_, want) in BROKEN.items():
            with self.subTest(name):
                self.assertEqual(self.python(name), {"P1": want})

    def test_a_whole_answer_is_read_as_before(self) -> None:
        for name in WHOLE:
            with self.subTest(name):
                got = self.python(name)
                self.assertEqual((got["P1"], got["P2"]), ("pass", "fail"))

    def test_an_answer_that_has_no_body_is_whole_whatever_length_it_names(self) -> None:
        self.assertEqual(harness.fetch_402(self.base + "head", method="HEAD")["status"], 402)
        self.assertEqual(harness.fetch_402(self.base + "not-modified")["status"], 304)

    def test_a_null_transfer_method_states_none(self) -> None:
        got = self.python("null-method")
        self.assertEqual((got["P5"], got["P15"]), ("pass", "pass"))

    @unittest.skipUnless(shutil.which("node") and os.path.isfile(CLI), "needs node and the built suite")
    def test_node_says_the_same(self) -> None:
        # bare newlines are left out: Node's own HTTP parser refuses such a head, and Python's reads it (RFC 9112, 2.2: a
        # recipient MAY). What a seller's client does with it depends on the client, and P1 says what this one's saw.
        for name in [*BROKEN, *(n for n in WHOLE if n != "bare-newlines"), "null-method"]:
            with self.subTest(name):
                self.assertEqual(self.node(name), self.python(name))


if __name__ == "__main__":
    unittest.main()
