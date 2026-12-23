"""XC-372: the probe of the hosted adoption plan, against stand-ins on 127.0.0.1 that a hosts.json of the test's own names."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import hosted_plan_probe as P  # noqa: E402

TAG = json.loads((ROOT / "matrix/queue/suite.json").read_text(encoding="utf-8"))["tag"]
VERSION = TAG.removeprefix("v")
SHOW = ["git", "-C", str(ROOT), "show", f"{TAG}:agent/adopt.json"]
RELEASED = json.loads(subprocess.check_output(SHOW, text=True))
STEPS = [s for s in RELEASED["steps"] if s["path"] != "listing"]
TOOLS = ["x402_check_payment_required", "x402_explain_check", "x402_share_case", P.TOOL]


class Probe(unittest.TestCase):
    def read(self, tools: list[str], plan: Any, sse: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]], Path]:
        """The probe against a server that lists `tools` and hands out `plan`: the record, what it saw, its hosts file."""
        seen: list[dict[str, Any]] = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                msg = json.loads(self.rfile.read(int(self.headers["content-length"])))
                seen.append(msg)
                result = {"tools": [{"name": n} for n in tools]} if msg["method"] == "tools/list" else {
                    "content": [{"type": "text", "text": "the plan"}], "structuredContent": plan}
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result})
                self.send_response(200)
                self.end_headers()
                self.wfile.write((f"event: message\ndata: {body}\n\n" if sse else body).encode())

            def log_message(self, *a: Any) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        hosts = Path(tmp.name) / "hosts.json"
        base = f"http://127.0.0.1:{server.server_port}"
        hosts.write_text(json.dumps({"mcp_base": base}), encoding="utf-8")
        return P.run(base, hosts_file=hosts), seen, hosts

    def test_a_server_that_lists_the_tool_and_hands_out_the_plan_of_its_own_version_passes(self) -> None:
        for sse in (False, True):
            record, seen, hosts = self.read(TOOLS, {"suite_version": VERSION, "steps": STEPS}, sse)
            self.assertEqual((record["verdict"], record["problems"]), ("PASS", []))
            self.assertEqual(record["tools"], sorted(TOOLS))
            self.assertEqual([(m["method"], m["params"]) for m in seen],
                             [("tools/list", {}), ("tools/call", {"name": P.TOOL, "arguments": {"path": "ci"}})])
            self.assertEqual(P.problems(record, hosts), [])
            # the record of a stand-in is no record of the hosted server
            self.assertIn("did not both go to https://", P.problems(record)[0])

    def test_a_list_without_the_tool_fails(self) -> None:
        record, _, hosts = self.read(TOOLS[:-1], {"suite_version": VERSION, "steps": STEPS})
        self.assertEqual((record["verdict"], record["problems"]), ("FAIL", [f"the server does not list {P.TOOL}"]))
        # a verdict somebody wrote over is not believed: the facts are read again
        self.assertEqual(P.problems({**record, "verdict": "PASS", "problems": []}, hosts), record["problems"])

    def test_a_plan_whose_steps_differ_from_the_workflow_at_the_servers_version_fails(self) -> None:
        other = copy.deepcopy(STEPS)
        other[0]["title"] += "."
        for steps in (other, STEPS[:-1], RELEASED["steps"], None):
            record, _, _ = self.read(TOOLS, {"suite_version": VERSION, "steps": steps})
            self.assertEqual(record["problems"], [f"the steps differ from agent/adopt.json at {VERSION}"])
        for version in ("0.0.1", "2.0.0:README.md", "--help", None, 2):
            record, _, _ = self.read(TOOLS, {"suite_version": version, "steps": STEPS})
            self.assertEqual(record["problems"], ["the version the server gave is no release of this repository"])
        for plan in (None, "text", []):
            self.assertEqual(self.read(TOOLS, plan)[0]["verdict"], "FAIL")

    def test_a_host_outside_hosts_json_stops_the_probe_before_any_request(self) -> None:
        sent: list[str] = []

        def send(url: str, body: bytes) -> tuple[int, bytes]:
            sent.append(url)
            return 0, b""

        own = P.mcp_base()
        for base in ("https://mcp.example.com", own.replace("https://", "http://"), own + ".example.com", own + ":8443",
                     "https://user@" + own.removeprefix("https://")):
            with self.assertRaises(P.OffHost):
                P.run(base, send)
        self.assertEqual(sent, [])
        self.assertEqual(P.run(own, send)["verdict"], "FAIL")   # the host itself, and no answer came
        self.assertEqual(sent, [f"{own}/mcp"] * 2)
        run = subprocess.run([sys.executable, str(ROOT / "tools/hosted_plan_probe.py"), "--live"], capture_output=True,
                             text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("nothing sent", run.stdout)


if __name__ == "__main__":
    unittest.main()
