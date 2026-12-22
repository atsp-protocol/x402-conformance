"""XC-356: the cold-start probe against loopback stand-ins: a server on 127.0.0.1 answers from a list, and a hosts.json of
the test's own names it, so nothing leaves the machine. The front Worker's side is deploy/.../front.test.mjs."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cold_start_probe as C  # noqa: E402

HELD = (200, {"X-Container-Start-Ms": "20"})
READY = (200, {})


class Probe(unittest.TestCase):
    def stand_in(self, answers: list[tuple[int, dict[str, str]]]) -> tuple[str, Path, list[dict[str, Any]]]:
        """A server that gives `answers` in turn, the last one for good; its address, a hosts file naming it, what it saw."""
        seen: list[dict[str, Any]] = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
                status, headers = answers[min(len(seen), len(answers)) - 1]
                if "X-Container-Start-Ms" in headers:
                    time.sleep(0.03)          # a held call takes at least what its header says
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a: Any) -> None:
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_port}"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        hosts = Path(d) / "hosts.json"
        hosts.write_text(json.dumps({"range_base": "http://127.0.0.1:9", "mcp_base": base}), encoding="utf-8")
        return base, hosts, seen

    def test_a_first_call_answered_200_with_the_start_header_is_a_pass(self) -> None:
        base, hosts, seen = self.stand_in([HELD, READY])
        r = C.run(base, hosts_file=hosts)
        first = r["first"]
        self.assertEqual((r["verdict"], first["status"], first["start_ms"], first["retried"]), ("PASS", 200, 20, 0))
        self.assertGreaterEqual(r["first"]["seconds"] * 1000, r["first"]["start_ms"])
        self.assertEqual((len(r["warm"]), len(seen), set(r["urls"])), (5, 6, {base + "/mcp"}))
        # a number that cannot be a wait inside this call, or is no number, is no pass
        for bad in ("999999", "0", "soon", "-5"):
            base, hosts, _ = self.stand_in([(200, {"X-Container-Start-Ms": bad}), READY])
            self.assertEqual(C.run(base, hosts_file=hosts)["verdict"], "FAIL", bad)

    def test_a_first_call_answered_503_is_a_fail_and_is_not_asked_again(self) -> None:
        base, hosts, seen = self.stand_in([(503, {"Retry-After": "5"}), READY])
        r = C.run(base, hosts_file=hosts)
        first = r["first"]
        self.assertEqual((r["verdict"], first["status"], first["retry_after"], first["retried"]), ("FAIL", 503, "5", 0))
        self.assertEqual([m["id"] for m in seen], [1, 2, 3, 4, 5, 6], "each call is sent once")

    def test_a_first_call_without_the_start_header_is_not_cold_and_never_a_pass(self) -> None:
        base, hosts, _ = self.stand_in([READY])
        r = C.run(base, hosts_file=hosts)
        self.assertEqual(r["verdict"], "NOT COLD")
        self.assertEqual(C.EXITS["NOT COLD"], 3)

    def test_a_later_call_that_carries_the_start_header_is_never_a_pass(self) -> None:
        for later in ([HELD, HELD, READY], [HELD, READY, READY, READY, READY, HELD], [HELD, (503, {})]):
            base, hosts, _ = self.stand_in(later)
            self.assertEqual(C.run(base, hosts_file=hosts)["verdict"], "FAIL")

    def test_a_host_outside_hosts_json_stops_the_probe_before_any_request(self) -> None:
        sent: list[str] = []

        def send(url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str]]:
            sent.append(url)
            return 200, {}
        own = C.mcp_base()
        for base in ("https://mcp.invalid", own.replace("https://", "http://"), own + ".evil.invalid", own + ":8443",
                     own.replace("https://", "https://mcp.invalid@")):
            with self.assertRaises(C.OffHost, msg=base):
                C.run(base, send=send)
        self.assertEqual(sent, [])
        # and without the owner's go nothing is sent either
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual((C.main([]), C.main(["--live"]), C.main(["--go"])), (2, 2, 2))

    def test_the_first_call_is_one_the_edge_never_answers_from_its_cache(self) -> None:
        base, hosts, seen = self.stand_in([HELD, READY])
        C.run(base, hosts_file=hosts)
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is needed to read the edge cache's rule: a missing node fails, never skips")
        js = ("import(process.argv[1]).then(async (m) => console.log(JSON.stringify(["
              "await m.mcpKey(JSON.parse(process.argv[2]), 'SV'), "
              "(await m.mcpKey({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'x402_explain_check',"
              " arguments: { id: 'P1' } } }, 'SV')) !== null])))")
        rule = os.path.join(ROOT, "deploy", "cloudflare", "edge-cache.js")
        p = subprocess.run([str(node), "-e", js, rule, json.dumps(seen[0])], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-500:])
        self.assertEqual(json.loads(p.stdout), [None, True], "tools/list has no cache key, and the rule does give keys")
        base, hosts, _ = self.stand_in([(200, {"X-Container-Start-Ms": "20", "x402-conformance-cache": "hit"}), READY])
        self.assertEqual(C.run(base, hosts_file=hosts)["verdict"], "FAIL", "an answer from the cache measures nothing")


if __name__ == "__main__":
    unittest.main()
