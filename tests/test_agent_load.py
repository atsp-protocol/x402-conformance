"""XC-304: the 100-agent harness, against a loopback double of the hosted MCP surface. The double answers llms.txt
and the MCP calls the agent path makes, and can be told to answer 5xx or 429/503 with Retry-After."""
from __future__ import annotations

import importlib.util
import json
import re
import threading
import unittest
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("agent_load", ROOT / "tools" / "agent_load.py")
agent_load = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(agent_load)  # type: ignore[union-attr]


class _Server(ThreadingHTTPServer):
    # 100 agents connect at once: the default accept queue (5) resets connections under that burst on some Pythons
    request_queue_size = 256
    daemon_threads = True


class McpDouble:
    """The hosted MCP surface on loopback: llms.txt and the four MCP calls of the agent path."""

    def __init__(self, fail_every: int = 0, busy_first: int = 0, busy_status: int = 429):
        self.calls: Counter = Counter()
        self.bodies: list[str] = []
        self.fail_every, self.busy_first, self.busy_status = fail_every, busy_first, busy_status
        self.lock = threading.Lock()
        self.n = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None:
                pass

            def _send(self, status: int, body: object, extra: dict | None = None, ctype: str = "application/json") -> None:
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", ctype)
                self.send_header("content-length", str(len(raw)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                with outer.lock:
                    outer.calls["GET " + self.path] += 1
                if self.path == "/llms.txt":
                    return self._send(200, f"# x402 Conformance\n- MCP: {outer.base}/mcp\n".encode(), ctype="text/plain")
                self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                msg = json.loads(raw or b"{}")
                with outer.lock:
                    outer.n += 1
                    n = outer.n
                    outer.bodies.append(raw.decode())
                    outer.calls[msg.get("method", "?")] += 1
                if n <= outer.busy_first:
                    return self._send(outer.busy_status, {"error": "busy"}, {"retry-after": "0"})
                if outer.fail_every and n % outer.fail_every == 0:
                    return self._send(500, {"error": "boom"})
                m, p = msg.get("method"), msg.get("params") or {}
                if m == "initialize":
                    result = {"serverInfo": {"name": "x402-conformance", "version": "1.8.0"}, "capabilities": {}}
                elif m == "tools/list":
                    result = {"tools": [{"name": "x402_check_payment_required"}, {"name": "x402_explain_check"},
                                        {"name": "x402_share_case"}]}
                elif m == "tools/call":
                    a = p.get("arguments") or {}
                    cid = a.get("id") or a.get("url", "").rsplit("/", 1)[-1]
                    result = {"content": [{"type": "text", "text": f"{cid}: graded"}]}
                else:
                    return self._send(400, {"error": "unknown"})
                self._send(200, {"jsonrpc": "2.0", "id": msg.get("id"), "result": result})

        self.server = _Server(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def run(double: McpDouble, **kw: object) -> dict:
    r = agent_load.Run(double.base, "https://range.x402-conformance.test", {"127.0.0.1"}, mcp_per_minute=0, **kw)
    return r.go()


class Harness(unittest.TestCase):
    def test_one_hundred_agents_each_walk_the_real_agent_path_against_loopback_doubles(self) -> None:
        d = McpDouble()
        try:
            r = run(d)
        finally:
            d.stop()
        self.assertEqual((r["agents"], r["completed"], r["stopped"], r["failures"]), (100, 100, None, []))
        self.assertEqual(r["requests"], 500, "llms.txt + initialize + tools/list + explain + check, per agent")
        for call in ("GET /llms.txt", "initialize", "tools/list"):
            self.assertEqual(d.calls[call], 100, call)
        self.assertEqual(d.calls["tools/call"], 200, "one explain and one check per agent")
        self.assertEqual({urlparse(u).hostname for u in r["urls"]}, {"127.0.0.1"})
        self.assertTrue(all(r["latency_ms"][k] is not None for k in ("p50", "p95", "p99")))

    def test_a_request_to_any_host_but_the_two_in_hosts_json_stops_the_run(self) -> None:
        d = McpDouble()
        try:
            r = agent_load.Run(d.base, "https://range.x402-conformance.test", {"mcp.x402-conformance.test"},
                               mcp_per_minute=0).go()
        finally:
            d.stop()
        self.assertIn("refused", r["stopped"])
        self.assertEqual(r["completed"], 0)
        self.assertEqual(sum(d.calls.values()), 0, "nothing was sent to a host outside the list")
        self.assertEqual(r["urls"], [])

    def test_more_than_five_percent_5xx_stops_the_run(self) -> None:
        d = McpDouble(fail_every=10)   # every tenth MCP call answers 500: 8% of all answers
        try:
            r = run(d)
        finally:
            d.stop()
        self.assertIsNotNone(r["stopped"])
        self.assertIn("5xx", r["stopped"])
        self.assertLess(r["completed"], 100)

    def test_the_run_stops_at_the_request_cap(self) -> None:
        d = McpDouble()
        try:
            r = run(d, cap=50)
        finally:
            d.stop()
        self.assertEqual(r["requests"], 50)
        self.assertIn("request cap", r["stopped"])
        self.assertEqual(sum(d.calls.values()), 50, "the 51st request was never sent")

    def test_no_agent_calls_a_full_run_or_a_paid_tool(self) -> None:
        d = McpDouble()
        try:
            r = run(d)
            self.assertEqual(r["full_run_calls"], 0)
            self.assertFalse([b for b in d.bodies if "x402_full_run" in b])
            self.assertFalse([u for u in r["urls"] if "/full-run" in u])
            # and the harness refuses one before it is sent, whatever asks for it
            guard = agent_load.Run(d.base, "https://range.x402-conformance.test", {"127.0.0.1"}, mcp_per_minute=0)
            before = sum(d.calls.values())
            with self.assertRaises(agent_load.Stop):
                guard.request(f"{d.base}/mcp", "POST", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                        "params": {"name": "x402_full_run", "arguments": {}}})
            with self.assertRaises(agent_load.Stop):
                agent_load.Run(d.base, "https://range.x402-conformance.test", {"127.0.0.1"}).request(
                    f"{d.base}/full-run?url=x")
            self.assertEqual(sum(d.calls.values()), before, "neither refused call reached the double")
            self.assertEqual(guard.full_run_calls, 1)
        finally:
            d.stop()

    def test_a_429_or_503_is_waited_out_per_retry_after_and_counted_busy_not_failed(self) -> None:
        for status in (429, 503):
            d = McpDouble(busy_first=30, busy_status=status)
            try:
                r = run(d)
            finally:
                d.stop()
            self.assertEqual((r["completed"], r["stopped"], r["failures"]), (100, None, []), status)
            self.assertEqual(r["busy"], 30, status)
            self.assertEqual(r["five_xx_share"], 0.0, f"{status} is busy, never counted as 5xx")
            self.assertGreater(r["busy_share"], 0)

    def test_the_live_pace_is_half_of_what_the_hosted_surface_allows_one_client(self) -> None:
        # the limit is the server's own number, read from its source: a pace written for an older limit is seen here
        src = (ROOT / "ts" / "mcp" / "src" / "http.ts").read_text("utf-8")
        limit, = re.findall(r"^export const MAX_PER_WINDOW = (\d+);", src, re.M)
        window, = re.findall(r"^const WINDOW_MS = ([\d_]+);", src, re.M)
        self.assertEqual(int(window.replace("_", "")), 60_000)
        self.assertEqual(agent_load.MCP_PER_MINUTE * 2, int(limit))
        gaps = agent_load.Limiter(agent_load.MCP_PER_MINUTE).gap
        self.assertAlmostEqual(gaps, 60.0 / (int(limit) / 2))


if __name__ == "__main__":
    unittest.main()
