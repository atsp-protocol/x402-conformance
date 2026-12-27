"""examples/buyer: a whole buyer's program to copy, in JavaScript and in Python, each with the usual mistake beside it. The
Python ones are run here by the client command, as a reader would run them; ts/test/buyer-example.test.ts runs the others."""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "examples", "buyer")
COPY, WRONG = ("pay-once.mjs", "pay_once.py"), ("pay-loop-wrong.mjs", "pay_loop_wrong.py")
# docs/USING.md names them: the programs report no price and no settlement, and they were given no agreed terms and no total
NOT_GRADED = {"C6": "not_applicable", "C12": "not_applicable", "C17": "not_applicable", "C21": "not_applicable",
              "C22": "not_applicable", "C23": "not_applicable", "C24": "not_applicable"}


def read(*p: str) -> str:
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def python_with_the_client() -> str:
    """An interpreter with the packages the folder names, made once for each set of pins."""
    from x402conf.parity.runner import kept_venv  # noqa: PLC0415
    pins = os.path.join(HERE, "requirements.txt")
    mark = hashlib.sha256(read("examples", "buyer", "requirements.txt").encode()).hexdigest()[:12]
    where = os.path.join(os.path.expanduser("~"), ".cache", "x402conf-examples",
                         f"buyer-{mark}-{sys.version_info[0]}.{sys.version_info[1]}")
    return kept_venv(where, ["-r", pins], HERE)


def graded(file: str) -> tuple[int, dict[str, str], str]:
    """The client command on a copy of the folder: its exit code, each check's status, and what the failed ones say."""
    d = tempfile.mkdtemp(prefix="x402-buyer-")
    try:
        shutil.copy(os.path.join(HERE, file), d)
        out = os.path.join(d, "result.json")
        p = subprocess.run(["node", os.path.join(ROOT, "ts", "dist", "src", "cli.js"), "client", "--start",
                            f'"{python_with_the_client()}" {file}', "--out", out], cwd=d, capture_output=True, text=True)
        if not os.path.exists(out):
            raise AssertionError(f"no result, rc {p.returncode}: {(p.stdout + p.stderr)[-2000:]}")
        with open(out, encoding="utf-8") as f:
            results = json.load(f)["results"]
        failed = json.dumps([[r["check"], r["detail"]] for r in results if r["status"] == "fail"])[:3000]
        return p.returncode, {r["check"].split()[0]: r["status"] for r in results}, failed
    finally:
        shutil.rmtree(d, True)


def one_call(python: str, limit: object) -> tuple[list[int], str]:
    """pay_once.py before a seller whose offer has this maxTimeoutSeconds: in how many seconds each payment it sent
    ends, and its last line."""
    ends: list[int] = []

    class Seller(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            signed = self.headers.get("PAYMENT-SIGNATURE")
            if signed:
                paid = json.loads(base64.b64decode(signed))["payload"]["authorization"]
                ends.append(int(paid["validBefore"]) - int(time.time()))
                self.send_response(200)
            else:
                offer = {"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x" + "a1" * 20,
                         "maxTimeoutSeconds": limit, "extra": {"name": "USDC", "version": "2"}}
                need = {"x402Version": 2, "error": "pay", "resource": {"url": "http://127.0.0.1/"}, "accepts": [offer]}
                self.send_response(402)
                self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(need).encode()).decode())
            body = b'{"goods": 1}' if signed else b"{}"
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a: object) -> None:
            pass

    seller = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Seller)
    threading.Thread(target=seller.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="x402-buyer-") as d:
            env = {**os.environ, "X402_RESOURCE_URL": f"http://127.0.0.1:{seller.server_address[1]}/", "X402_STATE_DIR": d}
            p = subprocess.run([python, os.path.join(HERE, "pay_once.py")], cwd=d, env=env, capture_output=True, text=True,
                               timeout=60)
        return ends, (p.stdout.strip().splitlines() or [p.stderr[-600:]])[-1]
    finally:
        seller.shutdown()
        seller.server_close()


class Program(unittest.TestCase):
    def test_the_python_program_fails_no_check_and_names_what_is_not_graded(self) -> None:
        rc, status, failed = graded("pay_once.py")
        self.assertEqual({c: s for c, s in status.items() if s != "pass"}, NOT_GRADED, failed)
        self.assertGreaterEqual(len(status), 13)
        self.assertEqual(rc, 0)

    def test_the_loop_that_signs_anew_is_red(self) -> None:
        rc, status, failed = graded("pay_loop_wrong.py")
        self.assertEqual((status["C4"], status["C13"], rc), ("fail", "fail", 1), failed)
        for check in ("C1", "C2", "C5", "C7", "C10"):
            self.assertEqual(status[check], "pass", f"{check}: only the loop differs: {failed}")

    def test_the_python_program_signs_for_no_longer_than_an_hour_and_says_why_it_signs_nothing(self) -> None:
        python = python_with_the_client()
        # the package reads the text "600" as the number: then what is signed has to end within ten minutes
        for limit, longest in ((60, 60), ("600", 600), (3600, 3600), (3601, 0), (0, 0), (-1, 0), (59.5, 0), ("soon", 0)):
            with self.subTest(limit=limit):
                ends, said = one_call(python, limit)
                if longest:
                    self.assertEqual(len(ends), 1, said)
                    self.assertTrue(0 < ends[0] <= longest + 5, f"it ends in {ends[0]} s")
                    self.assertIn('"goods"', said)
                else:
                    self.assertEqual(ends, [], said)
                    self.assertRegex(said, r'"error":.*max_?[tT]imeout_?[sS]econds')

    def test_no_key_is_read_from_a_file_and_the_head_says_what_the_key_is_for(self) -> None:
        for file in COPY:
            with self.subTest(file):
                text = read("examples", "buyer", file)
                head = " ".join(re.sub(r"(?m)^// ?", "", text[:text.index("import ")]).split())
                self.assertIn("without one it makes a key in memory that holds nothing", head)
                self.assertIn("Don't give a check a key with money", head)
                uses = set(re.findall(r"X402_CLIENT_\w*KEY\w*|\w*PRIVATE_KEY\w*|\bkeyfile\b|\.pem\b|\.env\b(?!\.)", text))
                self.assertLessEqual(uses - {".env"}, {"X402_CLIENT_KEY"}, "one name for the key, and it is a variable")
                # the only file either program opens is the kept payment
                opened = re.findall(r"(?:readFileSync|writeFileSync|os\.open|open|read_text)\((?!os\.open)\s*([^,)]*)", text)
                self.assertTrue(opened)
                self.assertLessEqual(set(opened), {"kept", "KEPT", 'encoding="ascii"'}, opened)

    def test_each_mistake_says_first_that_it_is_not_to_copy(self) -> None:
        for file in WRONG:
            self.assertRegex(read("examples", "buyer", file)[:40], r"^(// |\"\"\")NOT TO COPY\. The usual mistake", file)


class Pages(unittest.TestCase):
    def test_every_file_a_page_names_for_a_buyer_exists(self) -> None:
        for page in (("docs", "USING.md"), ("README.md",), ("ts", "README.md")):
            text = read(*page)
            self.assertIn("examples/buyer", text, "/".join(page))
            for named in set(re.findall(r"examples/buyer(?:/([\w.-]*\w))?", text)):
                self.assertTrue(os.path.exists(os.path.join(HERE, named)), f"{'/'.join(page)}: examples/buyer/{named}")
        for file in (*COPY, *WRONG):
            self.assertIn(file, read("docs", "USING.md"))


if __name__ == "__main__":
    unittest.main()
