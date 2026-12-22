"""XC-337: P10 on a manifest named with --well-known-url, on loopback servers of our own."""
import base64
import contextlib
import http.server
import io
import json
import threading
import unittest

from x402conf import cli

OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "extra": {"name": "USDC", "version": "2"}}


class Host:
    """A production host: a root manifest nobody may read, and a test endpoint with its own manifest under /test/."""

    def __init__(self, manifest_status: int = 200) -> None:
        seen: list[str] = []
        host = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def do_GET(self) -> None:
                seen.append(self.path)
                head, status = {}, 200
                if self.path == "/test/paid":
                    pr = {"x402Version": 2, "error": "payment required", "accepts": [OFFER],
                          "resource": {"url": host.url + "/test/paid", "description": "d", "mimeType": "text/plain"}}
                    body, status = json.dumps(pr).encode(), 402
                    head["PAYMENT-REQUIRED"] = base64.b64encode(body).decode()
                elif self.path == "/test/x402.json" and manifest_status != 200:
                    body, status, head["Location"] = b"", manifest_status, "/.well-known/x402"
                else:
                    body = json.dumps({"x402Version": 2, "resources": [host.url + "/test/paid"]}).encode()
                self.send_response(status)
                for k, v in head.items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.seen = seen
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class WellKnownUrl(unittest.TestCase):
    def host(self, status: int = 200) -> Host:
        h = Host(status)
        self.addCleanup(h.close)
        return h

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["resource", *args, "--min-interval", "0"])
        return rc, out.getvalue(), err.getvalue()

    def p10(self, out: str) -> dict:
        found = [c for c in json.loads(out)["results"][0]["checks"] if c["check"].split()[0] == "P10"]
        self.assertEqual(len(found), 1)
        return found[0]

    def test_the_named_manifest_is_graded_and_neither_a_redirect_nor_the_root_file_is_requested(self) -> None:
        h = self.host()
        _rc, out, _err = self.run_cli(h.url + "/test/paid", "--well-known-url", h.url + "/test/x402.json")
        self.assertEqual(h.seen, ["/test/paid", "/test/x402.json"])
        got = self.p10(out)["detail"]
        self.assertEqual((got["manifest"], got["listed"]), (h.url + "/test/x402.json", 1))
        for status, words in ((302, "redirects to /.well-known/x402: not followed"), (404, "did not answer 200")):
            r = self.host(status)
            _rc, out, _err = self.run_cli(r.url + "/test/paid", "--well-known-url", r.url + "/test/x402.json", "--well-known")
            self.assertEqual(r.seen, ["/test/paid", "/test/x402.json"], "the root file is never requested")
            c = self.p10(out)
            self.assertFalse(c["pass"])
            self.assertIn(words, c["detail"]["problems"][0])
            self.assertEqual(c["detail"]["manifest"], r.url + "/test/x402.json")

    def test_a_manifest_on_another_origin_is_refused_before_anything_is_sent(self) -> None:
        h, other = self.host(), self.host()
        for named in (other.url + "/test/x402.json", h.url.replace("http:", "https:") + "/x402.json", "/test/x402.json",
                      h.url.replace("127.0.0.1", "127.0.0.1.example.com") + "/x", h.url.replace("//", "//u:p@") + "/x",
                      "file:///etc/hosts", "http://[bad/x"):
            rc, out, err = self.run_cli(h.url + "/test/paid", "--well-known-url", named)
            self.assertEqual((rc, out), (2, ""), named)
            self.assertIn("nothing was sent", err)
        rc, _out, _err = self.run_cli(h.url + "/test/paid", other.url + "/test/paid", "--well-known-url", h.url + "/m")
        self.assertEqual(rc, 2, "one manifest cannot serve two origins")
        self.assertEqual(h.seen + other.seen, [])

    def test_without_the_flag_the_requests_are_unchanged(self) -> None:
        h = self.host()
        self.run_cli(h.url + "/test/paid")
        self.assertEqual(h.seen, ["/test/paid"])
        _rc, out, _err = self.run_cli(h.url + "/test/paid", "--well-known")
        self.assertEqual(h.seen[1:], ["/test/paid", "/.well-known/x402"])
        self.assertEqual(self.p10(out)["detail"]["manifest"], h.url + "/.well-known/x402")


if __name__ == "__main__":
    unittest.main()
