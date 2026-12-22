"""XC-348: P14, the request a route is declared to take reaches the 402. A seller that refuses an empty or invalid body
with 400 before it asks for payment does right, so P14 applies only when the caller declares the request: a method that
takes a body, and that body. Also, with no id: R16a notes a 405 that carries no Allow header and keeps its verdict.
ts/test/declared-request.test.ts holds the TypeScript check to the same answers."""

from __future__ import annotations

import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import external as X
from x402conf import harness as H

OFFER = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/order"},
         "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                      "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                      "payTo": "0x000000000000000000000000000000000000dEaD", "maxTimeoutSeconds": 300,
                      "extra": {"name": "USDC", "version": "2"}}]}
PR = base64.b64encode(json.dumps(OFFER).encode()).decode()
VALID = json.dumps({"item": "report"}).encode()


def serve(declared: int = 402, head: str = "402") -> tuple[ThreadingHTTPServer, list[tuple[str, bytes]]]:
    """A route paid on POST. A body that is no JSON object is refused with 400 before any payment is asked, which is
    right. `declared` is what a valid body gets: 402 on a sound seller; 400, 404 or 405 on a faulty one. `head`: how HEAD
    is answered (402, or 405 with or without Allow)."""
    seen: list[tuple[str, bytes]] = []

    class Paid(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def answer(self, status: int, headers: dict[str, str], body: bytes = b"{}") -> None:
            self.send_response(status)
            for k, v in {"content-type": "application/json", "content-length": str(len(body)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("content-length") or 0))
            seen.append(("POST", raw))
            try:
                ok = isinstance(json.loads(raw), dict)
            except ValueError:
                ok = False
            if not ok:
                return self.answer(400, {}, b'{"error":"the body must be a JSON object"}')
            if declared == 402:
                return self.answer(402, {"PAYMENT-REQUIRED": PR})
            self.answer(declared, {"allow": "GET"} if declared == 405 else {}, b'{"error":"no"}')

        def do_GET(self) -> None:
            seen.append(("GET", b""))
            self.answer(402, {"PAYMENT-REQUIRED": PR})

        def do_HEAD(self) -> None:
            seen.append(("HEAD", b""))
            if head == "402":
                return self.answer(402, {"PAYMENT-REQUIRED": PR})
            self.answer(405, {"allow": "GET, POST"} if head == "405 with Allow" else {})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Paid)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def run(declared: int = 402, **kw: Any) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    srv, seen = serve(declared)
    try:
        return H.run_resource(f"http://127.0.0.1:{srv.server_address[1]}/order", **kw), seen
    finally:
        srv.shutdown()
        srv.server_close()


def by_id(out: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["check"].split()[0]: c for c in out["checks"]}


class DeclaredRequest(unittest.TestCase):
    def test_a_declared_request_answered_400_404_or_405_fails_p14_as_a_warning(self) -> None:
        for status in (400, 404, 405):
            with self.subTest(status=status):
                out, seen = run(status, method="POST", body=VALID)
                got = by_id(out)
                p14 = got["P14"]
                self.assertEqual((p14["pass"], p14["severity"]), (False, "warning"), "never an error: the spec has no rule")
                self.assertEqual((p14["detail"]["http"], p14["detail"]["method"]), (status, "POST"))
                self.assertIn(f"was answered {status} where a 402 is due", p14["detail"]["error"])
                self.assertEqual(seen, [("POST", VALID)], "no request is added")
                # P1 reads as before: such an answer is still 'not a paid route at this time', and nothing else is said
                p1 = got["P1"]
                self.assertEqual((p1.get("status"), p1["detail"]["warning"]), ("not_applicable", H.P1_NOT_A_PAID_ROUTE))
                self.assertEqual(sorted(got), ["P1", "P14"])

    def test_a_declared_request_answered_402_passes_p14(self) -> None:
        out, seen = run(402, method="POST", body=VALID)
        got = by_id(out)
        self.assertEqual((got["P14"]["pass"], got["P14"]["severity"]), (True, "warning"))
        self.assertEqual(got["P14"]["detail"], {"method": "POST", "http": 402})
        self.assertEqual([c["pass"] for c in out["checks"]], [True] * len(out["checks"]))
        self.assertEqual(seen, [("POST", VALID)])

    def test_without_a_declared_request_p14_does_not_apply_and_a_400_to_an_empty_body_is_no_fault(self) -> None:
        # a GET run: nothing was declared
        self.assertNotIn("P14", by_id(run()[0]))
        # a method alone, an empty body, a body of white space: the seller refuses each with 400 and does right
        for name, kw in (("a method alone", {"method": "POST"}), ("an empty body", {"method": "POST", "body": b""}),
                         ("white space", {"method": "POST", "body": b" \n"})):
            with self.subTest(name):
                out, seen = run(402, **kw)
                got = by_id(out)
                self.assertEqual(out["http"], 400)
                self.assertNotIn("P14", got, "a 400 to an empty body is never graded as a fault")
                self.assertEqual((got["P1"].get("status"), got["P1"]["pass"]), ("not_applicable", False), "P1 reads as before")
                self.assertEqual(len(seen), 1)
        # the check itself: what it grades and what it leaves to P1
        self.assertIsNone(H.declared_request(400, "GET", VALID))
        self.assertIsNone(H.declared_request(400, "POST", None))
        for status in (200, 204, 302, 500, 503):
            self.assertIsNone(H.declared_request(status, "POST", VALID), f"a {status} is P1's to judge")
        for status in (401, 403, 415, 422):
            got14 = H.declared_request(status, "PUT", VALID)
            assert got14 is not None
            self.assertEqual((got14["pass"], got14["severity"], got14["detail"]["method"]), (False, "warning", "PUT"))

    def test_r16a_notes_a_405_without_allow_and_keeps_its_verdict(self) -> None:
        def head(how: str) -> dict[str, Any]:
            srv, _ = serve(head=how)
            try:
                return dict(X.unpaid_head(f"http://127.0.0.1:{srv.server_address[1]}/order", 402))
            finally:
                srv.shutdown()
                srv.server_close()
        bare, named, priced = head("405"), head("405 with Allow"), head("402")
        self.assertEqual((bare["pass"], named["pass"], priced["pass"]), (True, True, True), "the verdict is unchanged")
        self.assertEqual(bare["severity"], named["severity"])
        self.assertEqual(bare["detail"]["warnings"], [{"severity": "warning", "warning": X.NO_ALLOW}])
        self.assertIn("Allow", X.NO_ALLOW)
        self.assertNotIn("warnings", named["detail"])
        self.assertEqual(named["detail"]["allow"], "GET, POST")
        self.assertNotIn("warnings", priced["detail"])
        self.assertEqual({k: v for k, v in bare["detail"].items() if k not in ("warnings", "allow")},
                         {k: v for k, v in named["detail"].items() if k != "allow"}, "nothing else in the detail differs")


if __name__ == "__main__":
    unittest.main()
