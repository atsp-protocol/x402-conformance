"""XC-314: the uptime monitor of the two hosted surfaces (tools/uptime.py, .github/workflows/uptime.yml)."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("uptime", ROOT / "tools" / "uptime.py")
uptime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uptime)  # type: ignore[union-attr]


def serve(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


class McpStandIn(BaseHTTPRequestHandler):
    """The hosted MCP front as the monitor sees it: /healthz and an MCP initialize."""
    healthy = True

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send(200 if self.healthy else 500, b"ok" if self.healthy else b"down", "text/plain")
        else:
            self._send(404, b"{}")

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", "0"))
        msg = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/mcp" and msg.get("method") == "initialize":
            self._send(200, ("event: message\ndata: " + json.dumps(
                {"jsonrpc": "2.0", "id": msg.get("id"),
                 "result": {"serverInfo": {"name": "x402-conformance", "version": "2"}}}) + "\n\n").encode(),
                "text/event-stream")
        else:
            self._send(404, b"{}")

    def log_message(self, *a) -> None:
        pass


class GitHubIssues(BaseHTTPRequestHandler):
    """A loopback GitHub issues API: list, create, comment, close. Every call is recorded."""
    calls: list = []
    issues: list = []

    def _send(self, code: int, body) -> None:
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(n) or b"null")

    def do_GET(self) -> None:
        self.calls.append(("GET", self.path))
        self._send(200, [i for i in self.issues if i["state"] == "open" and "uptime" in i["labels"]])

    def do_POST(self) -> None:
        body = self._body()
        self.calls.append(("POST", self.path))
        m = re.search(r"/issues/(\d+)/comments$", self.path)
        if m:
            self._send(201, {"id": 1})
            return
        issue = {"number": len(self.issues) + 1, "state": "open", "labels": body["labels"], "title": body["title"]}
        self.issues.append(issue)
        self._send(201, issue)

    def do_PATCH(self) -> None:
        body = self._body()
        self.calls.append(("PATCH", self.path))
        n = int(self.path.rsplit("/", 1)[1])
        self.issues[n - 1]["state"] = body["state"]
        self._send(200, self.issues[n - 1])

    def log_message(self, *a) -> None:
        pass


class Uptime(unittest.TestCase):
    def test_the_monitor_checks_healthz_initialize_and_range_p1_on_the_hosts_json_hosts_only(self) -> None:
        from x402conf import range as R
        rng = R.server(port=0)
        rbase = f"http://127.0.0.1:{rng.server_address[1]}"
        rng.RequestHandlerClass = R.handler_class(rbase)
        threading.Thread(target=rng.serve_forever, daemon=True).start()
        mcp, mbase = serve(McpStandIn)
        try:
            with tempfile.TemporaryDirectory() as d:
                hosts = os.path.join(d, "hosts.json")
                with open(hosts, "w", encoding="utf-8") as f:
                    json.dump({"range_base": rbase, "mcp_base": mbase}, f)
                seen: list[str] = []

                def fetch(url, method="GET", body=None):
                    seen.append(url)
                    return uptime.http_fetch(url, method, body)

                graded: list[str] = []

                def grade(url):
                    graded.append(url)
                    from x402conf import harness as H
                    return H.run_resource(url).get("checks", [])

                run = uptime.check(*uptime.load_hosts(hosts), fetch=fetch, grade=grade)
            self.assertEqual([c["check"] for c in run["checks"]], ["healthz", "initialize", "range P1"])
            self.assertTrue(run["ok"], run)
            # every request goes to the two hosts of the hosts file, and only these three
            self.assertEqual(seen, [f"{mbase}/healthz", f"{mbase}/mcp"])
            self.assertEqual(graded, [f"{rbase}/range/P1"])
            # the real hosts file names exactly the two deployed bases the monitor reads
            real = uptime.load_hosts()
            self.assertEqual(len(real), 2)
            self.assertTrue(all(b.startswith("https://") for b in real), real)
            # a Range that no longer trips P1, or a failing healthz, fails the run
            McpStandIn.healthy = False
            bad = uptime.check(rbase, mbase, grade=lambda url: [{"check": "P1 402", "pass": True}])
            self.assertFalse(bad["ok"])
            self.assertEqual({c["check"]: c["ok"] for c in bad["checks"]},
                             {"healthz": False, "initialize": True, "range P1": False})
        finally:
            McpStandIn.healthy = True
            rng.shutdown()
            rng.server_close()
            mcp.shutdown()
            mcp.server_close()

    def test_a_range_that_is_down_or_silent_or_answers_something_else_is_red(self) -> None:
        # with the real grader: a dead address fails P1 just as the planted answer does
        from x402conf import harness as H
        mcp, mbase = serve(McpStandIn)
        silent = socket.socket()
        try:
            silent.bind(("127.0.0.1", 0))
            silent.listen(5)
            for port, kind in ((1, "refused"), (silent.getsockname()[1], "timed out")):   # nothing listens on port 1
                run = uptime.check(f"http://127.0.0.1:{port}", mbase,
                                   grade=lambda url: H.run_resource(url, timeout=1)["checks"])
                last = run["checks"][-1]
                self.assertEqual((run["ok"], last["ok"], last["http"]), (False, False, None), run)
                self.assertIn(kind, last["error"])
            for status in (404, 503):   # an answer, and not the planted one
                p1 = {"check": "P1 402", "pass": False, "detail": {"http": status}}
                run = uptime.check(mbase, mbase, grade=lambda url, p1=p1: [p1])
                self.assertEqual((run["ok"], run["checks"][-1]["http"]), (False, status))
        finally:
            silent.close()
            mcp.shutdown()
            mcp.server_close()

    def test_a_failure_opens_one_issue_and_a_recovery_closes_it(self) -> None:
        GitHubIssues.calls, GitHubIssues.issues = [], []
        gh, api = serve(GitHubIssues)
        try:
            issues = uptime.Issues("o/r", "t", api)
            down = {"at": "2026-12-20T00:00:00Z", "ok": False, "checks": [{"check": "healthz", "ok": False}]}
            up = {"at": "2026-12-20T00:10:00Z", "ok": True, "checks": [{"check": "healthz", "ok": True}]}
            self.assertEqual(issues.record(up), "none")
            self.assertEqual(issues.record(down), "opened")
            self.assertEqual(issues.record(down), "commented")
            self.assertEqual(len(GitHubIssues.issues), 1, "a second failure comments, it never opens another")
            self.assertEqual(issues.record(up), "closed")
            self.assertEqual(GitHubIssues.issues[0]["state"], "closed")
            self.assertEqual(issues.record(down), "opened", "a new failure after a recovery opens a new issue")
            writes = [c for c in GitHubIssues.calls if c[0] != "GET"]
            self.assertTrue(all("/repos/o/r/issues" in p for _, p in writes), writes)
        finally:
            gh.shutdown()
            gh.server_close()

    def test_the_workflow_runs_every_5_minutes_with_issues_write_and_contents_read_only(self) -> None:
        import yaml
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "uptime.yml").read_text("utf-8"))
        on = wf.get("on", wf.get(True))
        self.assertEqual([s["cron"] for s in on["schedule"]], ["*/5 * * * *"])
        self.assertEqual(wf["permissions"], {"issues": "write", "contents": "read"})
        for job in wf["jobs"].values():
            self.assertNotIn("permissions", job, "a job must not widen the workflow's token")
            runs = " ".join(s.get("run", "") for s in job["steps"])
            self.assertIn("tools/uptime.py --issue", runs)

    def test_the_site_reads_the_status_from_the_latest_run_and_commits_nothing(self) -> None:
        html = (ROOT / "docs" / "site" / "index.html").read_text("utf-8")
        self.assertIn('id="uptime-status"', html)
        # the site loads nothing from another origin (test_matrix_page.NoThirdParty): the status line links to the
        # monitor's latest run, which the visitor opens at view time; no status file is committed or fetched
        status = html[html.index('id="uptime-status"'):html.index("</p>", html.index('id="uptime-status"'))]
        self.assertIn('href="https://github.com/atsp-protocol/x402-conformance/actions/workflows/uptime.yml"', status)
        self.assertNotIn("api.github.com", html)
        wf = (ROOT / ".github" / "workflows" / "uptime.yml").read_text("utf-8")
        for word in ("git commit", "git push", "contents: write", "pages: write", "peter-evans/create-pull-request"):
            self.assertNotIn(word, wf)
        self.assertIn("persist-credentials: false", wf)


if __name__ == "__main__":
    unittest.main()
