"""Two rules for every request the Python package sends:

1. Only http and https URLs are ever fetched. urllib also opens file:, ftp: and data: URLs, so a library caller's string
   must not reach those handlers, with the default opener or with one the caller passes.
2. The GitHub token of `pr-comment` goes only where it was addressed: over https (http on loopback), and never on to a
   redirect target.
"""
import http.server
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
from contextlib import redirect_stdout

from x402conf import cli, discovery, external, harness, pacing


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, req, *a, **kw):
        self.calls.append(getattr(req, "full_url", req))
        raise AssertionError("the opener was called")


def serve(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class SchemeAllowlist(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        os.makedirs(os.path.join(self.dir.name, ".well-known"))
        for name in ("supported", "paid", os.path.join(".well-known", "x402")):
            with open(os.path.join(self.dir.name, name), "w") as f:
                f.write('{"kinds": [], "extensions": [], "signers": {}, "marker": "local-file"}')
        self.base = "file://" + self.dir.name

    def test_default_opener_refuses_a_file_url_before_opening_it(self):
        calls = {
            "fetch_supported": lambda: harness.fetch_supported(self.base),
            "fetch_402": lambda: harness.fetch_402(self.base + "/paid"),
            "fetch_well_known": lambda: discovery.fetch_well_known(self.base + "/paid"),
            "external._send": lambda: external._send(self.base + "/paid", "GET", {}, 5, None),
        }
        for name, call in calls.items():
            with self.subTest(name), self.assertRaises(pacing.SchemeRefused) as got:
                call()
            self.assertIn("http", str(got.exception), name)

    def test_a_callers_own_opener_is_not_reached_for_another_scheme(self):
        for scheme in ("file", "ftp", "data", "gopher", ""):
            url = (scheme + "://example.invalid/x") if scheme else "example.invalid/x"
            for name, call in (
                ("fetch_supported", lambda u, s: harness.fetch_supported(u, opener=s)),
                ("fetch_402", lambda u, s: harness.fetch_402(u, opener=s)),
                ("fetch_well_known", lambda u, s: discovery.fetch_well_known(u, opener=s)),
                ("external._send", lambda u, s: external._send(u, "GET", {}, 5, s)),
            ):
                spy = Spy()
                with self.subTest(scheme=scheme, name=name), self.assertRaises(pacing.SchemeRefused):
                    call(url, spy)
                self.assertEqual(spy.calls, [], f"{name} reached the opener for {url!r}")

    def test_the_no_redirect_opener_itself_refuses(self):
        for url in ("file:///etc/hosts", "ftp://example.invalid/x", "data:text/plain,hi"):
            with self.subTest(url), self.assertRaises(pacing.SchemeRefused):
                pacing.urlopen_no_redirect(url, timeout=1)

    def test_http_and_https_are_still_fetched(self):
        class Paid(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"kinds": [], "extensions": [], "signers": {}}'
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = serve(Paid)
        self.addCleanup(srv.shutdown)
        got = harness.fetch_supported(f"http://127.0.0.1:{srv.server_address[1]}")
        self.assertEqual(got["status"], 200)
        pacing.require_http("https://example.com/x")
        pacing.require_http("HTTP://example.com/x")


class GitHubTokenStaysPut(unittest.TestCase):
    def two_servers(self):
        seen = {"first": [], "second": []}

        class Second(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen["second"].append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"[]")

            def log_message(self, *a):
                pass

        second = serve(Second)
        self.addCleanup(second.shutdown)

        class First(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen["first"].append(self.headers.get("Authorization"))
                self.send_response(302)
                self.send_header("location", f"http://127.0.0.1:{second.server_address[1]}/elsewhere")
                self.send_header("content-length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        first = serve(First)
        self.addCleanup(first.shutdown)
        return f"http://127.0.0.1:{first.server_address[1]}", seen

    def test_the_token_is_not_sent_on_to_a_redirect_target(self):
        api, seen = self.two_servers()
        with self.assertRaises(urllib.error.HTTPError) as got:
            cli._gh("GET", api + "/repos/o/r/issues/1/comments", "tok-123")
        got.exception.close()
        self.assertEqual(got.exception.code, 302)
        self.assertEqual(seen["first"], ["Bearer tok-123"])
        self.assertEqual(seen["second"], [], "the redirect was followed, and the token went with it")

    def test_pr_comment_warns_and_does_not_fail_the_job_on_a_redirecting_api(self):
        api, seen = self.two_servers()
        with tempfile.TemporaryDirectory() as d:
            event, body = os.path.join(d, "event.json"), os.path.join(d, "body.md")
            with open(event, "w") as f:
                json.dump({"pull_request": {"number": 1}}, f)
            with open(body, "w") as f:
                f.write("hello")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = cli.pr_comment(body, {"GITHUB_EVENT_PATH": event, "GITHUB_TOKEN": "tok-123",
                                           "GITHUB_REPOSITORY": "o/r", "GITHUB_API_URL": api})
        self.assertEqual(rc, 0)
        self.assertIn("::warning", out.getvalue())
        self.assertEqual(seen["second"], [])

    def test_the_token_is_never_sent_over_plain_http_off_loopback(self):
        spy = Spy()
        real = pacing.urlopen_no_redirect
        pacing.urlopen_no_redirect = spy
        try:
            with self.assertRaises(ValueError):
                cli._gh("GET", "http://example.invalid/repos/o/r", "tok-123")
        finally:
            pacing.urlopen_no_redirect = real
        self.assertEqual(spy.calls, [])


if __name__ == "__main__":
    unittest.main()
