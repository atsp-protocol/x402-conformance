"""A warning fails no run, in either language and in no command: the exit code is 0, the closing line says 'No badge: 1
warning stands', and nobody is asked to share a failure. Node's `resource` ended with 1 on a failed P6 or P7, both of warning
severity, while its own report said `verdict: pass`. Whoever wants a red run asks for it: --fail-on-warning. And a shop whose
offer no buyer can pay is no green run: every paid check of the probe was unsupported and it ended with 0."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = ["node", os.path.join(ROOT, "ts", "dist", "src", "cli.js")]
PYTHON = [sys.executable, "-m", "x402conf"]
SOMEBODY = "0x789Df09f16803E86c01b6DF944eDB852504a1510"


def offer(**more: Any) -> dict[str, Any]:
    return {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
            "amount": "1000", "payTo": SOMEBODY, "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}, **more}


# P7 fails, of warning severity: upto on Solana that does not say when it settles
KEY = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"
P7 = offer(scheme="upto", network="solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", payTo=KEY, extra={"feePayer": KEY},
           asset="4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU")
SOUND, BROKEN = offer(), offer(amount=1000)


class Exits(unittest.TestCase):
    def setUp(self) -> None:
        test = self
        self.accepts: list[Any] = [SOUND]

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                url = f"http://127.0.0.1:{test.port}/paid"
                raw = json.dumps({"x402Version": 2, "error": "Payment required", "resource": {
                    "url": url, "description": "a thing", "mimeType": "application/json"}, "accepts": test.accepts}).encode()
                self.send_response(402)
                self.send_header("content-type", "application/json")
                self.send_header("cache-control", "no-store")
                self.send_header("payment-required", base64.b64encode(raw).decode())
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a: Any) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def run_it(self, language: list[str], *more: str) -> tuple[int, str, dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}/paid"
        args = ["resource", "--url", url] if language is NODE else ["resource", url]
        r = subprocess.run([*language, *args, *more], capture_output=True, text=True, cwd=ROOT, timeout=60,
                           env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
        return r.returncode, r.stderr, json.loads(r.stdout)

    def test_a_failed_warning_ends_with_0_and_is_called_a_warning_in_both_languages(self) -> None:
        self.accepts = [P7]
        for language in (NODE, PYTHON):
            for flags in ([], ["--fail-on-error"] if language is PYTHON else []):
                with self.subTest(language=language[0], flags=flags):
                    code, said, doc = self.run_it(language, *flags)
                    self.assertEqual(code, 0, said)
                    self.assertIn("WARNING P7: ", said)
                    self.assertIn("No badge: 1 warning stands (P7), in its line above. A warning fails no run", said)
                    self.assertNotIn("Share this failure", said)
                    self.assertNotIn("P6 and P7", json.dumps(doc), "the note on the exit code names no exception")

    def test_fail_on_warning_turns_that_0_into_1_and_says_why(self) -> None:
        for accepts, want in (([P7], 1), ([offer(payTo="0x000000000000000000000000000000000000dEaD")], 1), ([SOUND], 0)):
            self.accepts = accepts
            for language in (NODE, PYTHON):
                with self.subTest(language=language[0], accepts=accepts[0]["payTo"]):
                    code, said, _ = self.run_it(language, "--fail-on-warning")
                    self.assertEqual(code, want, said)
                    self.assertEqual("a warning stands, and --fail-on-warning was given (exit 1)" in said, want == 1, said)

    def test_a_failed_check_is_a_failure_as_before(self) -> None:
        self.accepts = [BROKEN]
        code, said, _ = self.run_it(NODE)
        self.assertEqual((code, "Share this failure" in said), (1, True), said)
        code, said, _ = self.run_it(PYTHON, "--fail-on-error")
        self.assertEqual((code, "Share this failure" in said), (1, True), said)

    def test_a_probe_that_could_pay_nothing_is_no_green_run(self) -> None:
        no_pay_to = offer()
        del no_pay_to["payTo"]
        self.accepts = [no_pay_to]
        probe = [*NODE, "probe", "--resource", f"http://127.0.0.1:{self.port}/paid", "--timeout", "5", "--port", "0"]
        r = subprocess.run(probe, capture_output=True, text=True, cwd=ROOT, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("NO PAYMENT WAS TRIED (exit 2): ", r.stderr)
        r = subprocess.run([*probe, "--fail-on-unsupported"], capture_output=True, text=True, cwd=ROOT, timeout=60)
        self.assertEqual(r.returncode, 3, "what was asked for goes first, as after a run that graded nothing")


class Action(unittest.TestCase):
    def test_the_action_has_the_input_and_the_job_goes_red_on_it_alone(self) -> None:
        with open(os.path.join(ROOT, "action.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("  fail-on-warning:\n", text)
        self.assertIn("X402C_FAIL_ON_WARNING: ${{ inputs.fail-on-warning }}", text)
        doc = {"target": "http://127.0.0.1/paid", "resource": "http://127.0.0.1/paid", "results": [
            {"check": f"R{i} x", "pass": True, "status": "pass", "detail": {"warning": "look at this"} if i == 1 else {}}
            for i in range(11)]}   # eleven, as a whole probe has
        for asked, want in (("false", 0), ("true", 1)):
            with self.subTest(asked=asked), tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "resource-server.json"), "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                r = subprocess.run([sys.executable, "-c",
                                    "import sys; from x402conf import cli; sys.exit(cli.action_summary())"],
                                   capture_output=True, text=True, cwd=ROOT, env={
                                       **{k: v for k, v in os.environ.items() if not k.startswith(("X402C_", "GITHUB_"))},
                                       "PYTHONPATH": os.path.join(ROOT, "src"), "X402C_DIR": d, "X402C_WANT_PROBE": "true",
                                       "X402C_FAIL": "true", "X402C_FAIL_ON_WARNING": asked})
                self.assertEqual(r.returncode, want, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
