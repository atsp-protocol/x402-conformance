"""XC-423: a run that was asked to read the manifest and found none says so. Loopback servers of our own."""
import base64
import contextlib
import http.server
import io
import json
import threading
import unittest
from pathlib import Path

from x402conf import cli

ROOT = Path(__file__).resolve().parents[1]
OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "extra": {"name": "USDC", "version": "2"}}
ROOT_FILE = "/.well-known/x402"
PAGE = b"<!DOCTYPE html><html><body>Not here</body></html>"


class Seller:
    """Any path answers a 402, /free a 200; the manifest's answer is given as (status, content type, body)."""

    def __init__(self, status: int, kind: str = "application/json", body: bytes = b"") -> None:
        self.seen: list[str] = []
        seller = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def do_GET(self) -> None:
                seller.seen.append(self.path)
                code, ctype, out, head = 200, "application/json", b"{}", {}
                if self.path == ROOT_FILE:
                    code, ctype, out = status, kind, body or json.dumps(
                        {"x402Version": 2, "resources": [f"{seller.url}/paid", f"{seller.url}/paid2"]}).encode()
                elif self.path == "/.well-known/x402.json":
                    out = b'{"x402Version": 2}'
                elif self.path != "/free":
                    res = {"url": seller.url + self.path, "description": "d", "mimeType": "text/plain"}
                    code, out = 402, json.dumps({"x402Version": 2, "error": "payment required", "accepts": [OFFER],
                                                 "resource": res}).encode()
                    head["PAYMENT-REQUIRED"] = base64.b64encode(out).decode()
                self.send_response(code)
                for k, v in {**head, "content-type": ctype, "content-length": str(len(out))}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(out)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class Absent(unittest.TestCase):
    def seller(self, *a: object) -> Seller:
        s = Seller(*a)  # type: ignore[arg-type]
        self.addCleanup(s.close)
        return s

    def run_cli(self, *args: str) -> tuple[int, dict, list[str]]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["resource", *args, "--min-interval", "0"])
        return rc, json.loads(out.getvalue()), [x for x in err.getvalue().splitlines() if "no manifest was read" in x]

    def p10(self, doc: dict) -> list[dict]:
        return [c for r in doc["results"] for c in r["checks"] if c["check"].split()[0] == "P10"]

    def test_a_404_is_said_with_the_address_and_the_way_to_name_another(self) -> None:
        s = self.seller(404)
        _rc, doc, lines = self.run_cli(s.url + "/paid", "--well-known")
        self.assertEqual(doc["manifests"], [{"manifest": s.url + ROOT_FILE, "status": 404, "read": False,
                                             "reason": "the address answered 404"}])
        self.assertEqual(len(lines), 1, lines)
        for part in (s.url + ROOT_FILE, "404", "P10 graded nothing", "--well-known-url", "/.well-known/x402.json"):
            self.assertIn(part, lines[0])

    def test_a_manifest_that_was_read_is_said_as_read_once_for_each_origin(self) -> None:
        a, b = self.seller(200), self.seller(200)
        _rc, doc, lines = self.run_cli(a.url + "/paid", a.url + "/paid2", b.url + "/paid", "--well-known")
        self.assertEqual(doc["manifests"], [{"manifest": x.url + ROOT_FILE, "status": 200, "read": True} for x in (a, b)])
        self.assertEqual((lines, len(self.p10(doc))), ([], 3))
        # one address of the origin without a 402 does not undo what another one read, in either order
        for order in (("/free", "/paid"), ("/paid", "/free")):
            _rc, doc, lines = self.run_cli(*(a.url + p for p in order), "--well-known")
            self.assertEqual((doc["manifests"], lines), ([{"manifest": a.url + ROOT_FILE, "status": 200, "read": True}], []))

    def test_a_manifest_not_asked_for_because_no_402_came_is_said_as_that(self) -> None:
        s = self.seller(200)
        _rc, doc, lines = self.run_cli(s.url + "/free", "--well-known")
        self.assertEqual(doc["manifests"], [{"manifest": s.url + ROOT_FILE, "read": False,
                                             "reason": "not requested: the paid address answered 200, not 402"}])
        self.assertEqual(s.seen, ["/free"])
        self.assertEqual(len(lines), 1, lines)
        self.assertNotIn("--well-known-url", lines[0], "another address would not have been asked either")
        # the cap: the paid address was asked, the manifest was not
        _rc, doc, lines = self.run_cli(s.url + "/paid", "--well-known", "--max-requests", "1")
        self.assertEqual(doc["manifests"][0]["reason"], "not requested: the request cap was reached")
        self.assertNotIn("status", doc["manifests"][0])
        self.assertEqual(len(lines), 1, lines)

    def test_a_run_that_was_not_asked_for_it_has_no_such_member(self) -> None:
        s = self.seller(404)
        _rc, doc, lines = self.run_cli(s.url + "/paid")
        self.assertNotIn("manifests", doc)
        self.assertEqual((lines, s.seen), ([], ["/paid"]))

    def test_a_page_of_html_is_called_one(self) -> None:
        for kind, body in (("text/html; charset=utf-8", b"<p>hello"), ("application/json", b"\n" + PAGE), ("", PAGE)):
            with self.subTest(kind=kind):
                s = self.seller(200, kind, body)
                _rc, doc, lines = self.run_cli(s.url + "/paid", "--well-known")
                (p10,) = self.p10(doc)
                self.assertEqual(p10["detail"]["problems"], ["the manifest is not JSON: the address answered an HTML page"])
                self.assertEqual((p10["pass"], p10["severity"]), (False, "warning"))
                self.assertEqual((doc["manifests"][0]["status"], doc["manifests"][0]["read"]), (200, False))
                self.assertEqual(lines, [], "P10 has said it")
        # what is no page keeps its old words, and a manifest sent with a page's type is still read
        s = self.seller(200, "application/json", b"[1]")
        self.assertEqual(self.p10(self.run_cli(s.url + "/paid", "--well-known")[1])[0]["detail"]["problems"],
                         ["the manifest is not a JSON object"])
        s = self.seller(200, "text/html")
        self.assertTrue(self.run_cli(s.url + "/paid", "--well-known")[1]["manifests"][0]["read"])

    def test_no_second_address_is_asked(self) -> None:
        for status in (404, 410, 500, 200):
            s = self.seller(status)
            self.run_cli(s.url + "/paid", "--well-known")
            self.assertEqual(s.seen, ["/paid", ROOT_FILE])

    def test_p10_grades_no_404_and_no_exit_code_changes(self) -> None:
        for status in (404, 410):
            s = self.seller(status)
            plain = self.run_cli(s.url + "/paid", "--fail-on-error", "--fail-on-unsupported")
            asked = self.run_cli(s.url + "/paid", "--well-known", "--fail-on-error", "--fail-on-unsupported")
            self.assertEqual((plain[0], asked[0]), (0, 0))
            self.assertEqual(self.p10(asked[1]), [])
            verdicts = [[(c["check"], c["pass"], c["severity"]) for c in x[1]["results"][0]["checks"]] for x in (plain, asked)]
            self.assertEqual(verdicts[0], verdicts[1])


class Page(unittest.TestCase):
    def test_the_guide_says_which_address_is_asked_and_how_to_name_another(self) -> None:
        guide = (ROOT / "docs/GUIDE.md").read_text(encoding="utf-8")
        p10 = " ".join(guide.split("- **P10** ", 1)[1].split("\n- **", 1)[0].split())
        for part in ("`/.well-known/x402`", "Only that one address is asked", "no manifest is owed", "P10 grades nothing",
                     "`/.well-known/x402.json`", "`--well-known-url URL`", "`manifests`"):
            self.assertIn(part, p10)


if __name__ == "__main__":
    unittest.main()
