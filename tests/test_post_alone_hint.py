"""XC-462: a route that is paid on POST alone answers a GET 404, 405 or with its start page: the run says so in one line,
with the command, and Python and Node say the same words."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import harness as H
from x402conf import post_alone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLANTED = "PLANTED by the server"
POINTS = {"/gone": (404, {"content-type": "application/json"}, json.dumps({"error": PLANTED})),
          "/method": (405, {"allow": "OPTIONS, post", "x-note": PLANTED}, PLANTED),
          "/page": (200, {"content-type": "text/html"}, f"<!doctype html><title>{PLANTED}</title>")}
NOTHING = {"/json": (200, {"content-type": "application/json"}, json.dumps({"item": PLANTED})),
           "/long-json": (200, {"content-type": "application/json"}, json.dumps({"items": [PLANTED] * 2000})),
           "/no-post": (405, {"allow": "HEAD, PUT"}, PLANTED),
           "/no-allow": (405, {}, PLANTED), "/error": (500, {}, PLANTED)}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        status, headers, body = {**POINTS, **NOTHING}[self.path]
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a: Any) -> None:
        pass


class Hint(unittest.TestCase):
    base = ""

    @classmethod
    def setUpClass(cls) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.base = f"http://127.0.0.1:{server.server_address[1]}"

    def run_one(self, command: list[str]) -> tuple[dict[str, Any], str]:
        p = subprocess.run([*command, "--min-interval", "0"], capture_output=True, text=True, timeout=60, cwd=ROOT,
                           env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
        return json.loads(p.stdout), p.stderr

    def python(self, path: str) -> tuple[str | None, str]:
        doc, err = self.run_one([sys.executable, "-m", "x402conf", "resource", self.base + path])
        return doc["results"][0]["checks"][0]["detail"].get("hint"), err

    def test_the_three_answers_get_the_line_with_the_command(self) -> None:
        for path in POINTS:
            with self.subTest(path):
                hint, err = self.python(path)
                assert hint is not None
                self.assertRegex(hint, r"takes? POST alone.*resource --method POST --body FILE.*probe takes the same two")
                self.assertEqual([ln for ln in err.splitlines() if "--method POST" in ln], [f"x402conf resource: {hint}"])
        for path in NOTHING:
            with self.subTest(path):
                hint, err = self.python(path)
                self.assertIsNone(hint)
                self.assertNotIn("--method POST", err)
        away = {"status": 404, "headers": {}, "body": b"", "url": "https://shop.example/paid"}
        self.assertIn("--operator-permission REF", str(post_alone.hint(away)))
        self.assertIsNone(post_alone.hint(away, "POST"), "a run that asked with POST isn't told to")

    def test_python_and_node_say_the_same_words(self) -> None:
        node = os.path.join(ROOT, "ts", "dist", "src", "cli.js")
        for path in (*POINTS, *NOTHING):
            for command in ("resource", "live"):
                with self.subTest(path=path, command=command):
                    doc, _ = self.run_one(["node", node, command, "--url", self.base + path])
                    self.assertEqual(self.python(path)[0], doc["checks"][0]["detail"].get("hint"))

    def test_no_word_of_the_server_is_in_it(self) -> None:
        for path, (status, headers, body) in POINTS.items():
            with self.subTest(path):
                p1 = H.check_402({"status": status, "headers": dict(headers), "body": body.encode(),
                                  "url": self.base + path})[0]
                detail = p1["detail"]
                assert isinstance(detail, dict)
                self.assertNotIn("PLANTED", detail["hint"])
                self.assertNotIn("PLANTED", self.python(path)[1])


if __name__ == "__main__":
    unittest.main()
