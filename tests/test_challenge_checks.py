"""XC-346: P11 (a JSON body beside PAYMENT-REQUIRED carries the same terms as the header) and P12 (the first 402 comes
within ten seconds), and two numbers more in checks that exist: P2 names the header it found in PAYMENT-REQUIRED's
place, and P6 reports the header's whole line and all response headers together. The pinned spec has no rule for P11 or
P12, so each fails as a warning and leaves the exit code as it was."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import cli as C
from x402conf import harness as H

USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
PAY_TO = "0x000000000000000000000000000000000000dEaD"
ENTRY = {"scheme": "exact", "network": "eip155:84532", "amount": "10000", "asset": USDC, "payTo": PAY_TO,
         "maxTimeoutSeconds": 300, "extra": {"name": "USDC", "version": "2"}}
OFFER = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": [ENTRY]}


def header(offer: dict[str, Any] = OFFER) -> str:
    return base64.b64encode(json.dumps(offer).encode()).decode()


def answer(body: Any = None, *, ms: int | None = 40, headers: dict[str, str] | None = None,
           offer: dict[str, Any] | None = OFFER) -> dict[str, Any]:
    """A 402 as fetch_402 hands it to check_402: lower-case header names, the body as bytes, the time in ms."""
    raw = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
    h = {"content-type": "application/json", **(headers or {})}
    if offer is not None:
        h["payment-required"] = header(offer)
    out: dict[str, Any] = {"status": 402, "headers": h, "body": raw, "url": "http://127.0.0.1/paid"}
    if ms is not None:
        out["ms"] = ms
    return out


def check(resp: dict[str, Any], cid: str) -> dict[str, Any] | None:
    return next((c for c in H.check_402(resp) if c["check"].split()[0] == cid), None)


def serve(body: bytes) -> ThreadingHTTPServer:
    class Paid(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def do_GET(self) -> None:
            self.send_response(402)
            self.send_header("PAYMENT-REQUIRED", header())
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Paid)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def cli(body: bytes, *flags: str) -> tuple[int, dict[str, Any]]:
    srv = serve(body)
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = C.main(["resource", f"http://127.0.0.1:{srv.server_address[1]}/paid", *flags])
    finally:
        srv.shutdown()
        srv.server_close()
    return code, json.loads(buf.getvalue())


class Challenge(unittest.TestCase):
    def test_a_body_with_other_terms_than_the_header_fails_p11_as_a_warning(self) -> None:
        for field, value in (("amount", "20000"), ("amount", "0.01"), ("network", "eip155:8453"),
                             ("asset", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"),
                             ("payTo", "0x1111111111111111111111111111111111111111")):
            with self.subTest(field=field, value=value):
                p11 = check(answer({**OFFER, "accepts": [{**ENTRY, field: value}]}), "P11")
                assert p11 is not None
                self.assertFalse(p11["pass"])
                self.assertEqual(p11["severity"], "warning", "the pinned spec has no rule: never an error")
                self.assertEqual(p11["detail"]["differing"][0]["fields"], [field], "it names the field")
                self.assertIn(field, p11["detail"]["error"])
                self.assertEqual(p11["detail"]["differing"][0]["body"], {field: value})
                self.assertEqual(p11["detail"]["differing"][0]["header"], {field: ENTRY[field]})
        # a V1 body beside the V2 header: its amount is maxAmountRequired, and it is held to the header too
        v1 = {"x402Version": 1, "accepts": [{**{k: v for k, v in ENTRY.items() if k != "amount"}, "network": "base-sepolia",
                                             "maxAmountRequired": "90000", "resource": "x", "description": ""}]}
        p11 = check(answer(v1), "P11")
        assert p11 is not None
        self.assertEqual((p11["pass"], p11["detail"]["differing"][0]["fields"]), (False, ["amount"]))
        # the other checks read the header as before
        ids = [c["check"].split()[0] for c in H.check_402(answer({**OFFER, "accepts": [{**ENTRY, "amount": "20000"}]}))]
        self.assertEqual([c["pass"] for c in H.check_402(answer({**OFFER, "accepts": [{**ENTRY, "amount": "20000"}]}))
                          if c["check"].split()[0] != "P11"], [True] * (len(ids) - 1))

    def test_a_body_that_agrees_and_an_answer_without_a_json_body_pass_p11(self) -> None:
        second = {**ENTRY, "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
                  "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "payTo": "11111111111111111111111111111112",
                  "extra": {"feePayer": "11111111111111111111111111111112"}}
        two = {**OFFER, "accepts": [ENTRY, second]}
        v1 = {"x402Version": 1, "accepts": [{**{k: v for k, v in ENTRY.items() if k != "amount"}, "network": "base-sepolia",
                                             "maxAmountRequired": "10000", "resource": "x", "description": ""}]}
        agreeing = (
            ("the same object", OFFER, OFFER),
            ("the amount as a number", {**OFFER, "accepts": [{**ENTRY, "amount": 10000}]}, OFFER),
            ("an EVM address in another letter case",
             {**OFFER, "accepts": [{**ENTRY, "payTo": PAY_TO.lower(), "asset": USDC.lower()}]}, OFFER),
            ("a V1 body for the same offer", v1, OFFER),
            ("fewer offers than the header", OFFER, two),
            ("the offers in another order", {**two, "accepts": [second, ENTRY]}, two),
            ("a V1 name the suite has no table for is not compared",
             {"x402Version": 1, "accepts": [{**v1["accepts"][0], "network": "base"}]},
             {**OFFER, "accepts": [{**ENTRY, "network": "eip155:8453"}]}),
        )
        for name, body, offer in agreeing:
            with self.subTest(name):
                p11 = check(answer(body, offer=offer), "P11")
                assert p11 is not None
                self.assertTrue(p11["pass"], p11["detail"])
                self.assertNotIn("differing", p11["detail"])
        fewer = check(answer(OFFER, offer=two), "P11")
        assert fewer is not None
        self.assertEqual(fewer["detail"]["note"], "the body lists 1 of the header's 2 offers")
        bodies = (("empty", b""), ("an empty object", b"{}"), ("an error only", b'{"error":"payment required"}'),
                  ("a page", b"<html>Payment Required</html>"), ("a JSON string", b'"pay"'), ("broken", b'{"accepts":'))
        for name, raw in bodies:
            with self.subTest(name):
                p11 = check(answer(raw), "P11")
                assert p11 is not None
                self.assertTrue(p11["pass"], p11["detail"])
                self.assertEqual(p11["detail"]["compared"], 0)
        # a number no double can hold is a stranger's text like any other: it is another amount, and nothing raises
        huge = check(answer(json.dumps(OFFER).replace('"amount": "10000"', '"amount": 1' + "0" * 400).encode()), "P11")
        assert huge is not None
        self.assertEqual((huge["pass"], huge["detail"]["differing"][0]["fields"]), (False, ["amount"]))
        # a float that is a whole number is that number, as the TypeScript port reads it; 0.01 is another amount
        whole = check(answer(json.dumps(OFFER).replace('"amount": "10000"', '"amount": 10000.0').encode()), "P11")
        assert whole is not None
        self.assertTrue(whole["pass"], whole["detail"])
        # no PAYMENT-REQUIRED header (a V1 answer, or none at all): there is nothing to hold a body against
        self.assertIsNone(check(answer({"x402Version": 1, "accepts": v1["accepts"]}, offer=None), "P11"))
        self.assertIsNone(check(answer(b"", offer=None), "P11"))

    def test_a_402_after_more_than_ten_seconds_fails_p12_as_a_warning(self) -> None:
        for ms, ok in ((0, True), (640, True), (10_000, True), (10_001, False), (33_040, False)):
            with self.subTest(ms=ms):
                p12 = check(answer(ms=ms), "P12")
                assert p12 is not None
                self.assertEqual((p12["pass"], p12["severity"]), (ok, "warning"))
                self.assertEqual(p12["detail"], {"ms": ms, "limit_ms": 10_000})
        self.assertIsNone(check(answer(ms=None), "P12"), "an answer recorded without its time is not graded")
        slow = H.check_402(answer(ms=33_040))
        self.assertEqual([c["pass"] for c in slow if c["check"].split()[0] != "P12"], [True] * (len(slow) - 1))
        # it is the 402 that is timed: another status gets no P12
        self.assertEqual([c["check"].split()[0] for c in H.check_402({**answer(ms=33_040), "status": 200})], ["P1"])
        # and a 402 without a readable offer is still timed
        self.assertFalse(check(answer(ms=20_000, offer=None), "P12")["pass"])  # type: ignore[index]

    def test_p2_names_the_header_it_found_in_its_place(self) -> None:
        other = {"x-payment-required": header(), "x-payment-hash": "abc", "x402-version": "2", "etag": "1"}
        p2 = check(answer(b"{}", offer=None, headers=other), "P2")
        assert p2 is not None
        self.assertFalse(p2["pass"])
        self.assertEqual(p2["severity"], "error", "its verdict is unchanged")
        self.assertEqual(p2["detail"]["found_instead"], ["x-payment-hash", "x-payment-required", "x402-version"])
        self.assertNotIn(header(), json.dumps(p2["detail"]), "names only, never a value")
        self.assertEqual(p2["detail"]["error"], "no PAYMENT-REQUIRED header, and the body is not a V1 PaymentRequired")
        # nothing of the kind: the detail is what it was
        self.assertEqual(check(answer(b"{}", offer=None), "P2")["detail"],  # type: ignore[index]
                         {"found_in": None, "error": "no PAYMENT-REQUIRED header, and the body is not a V1 PaymentRequired"})
        # with the header in place, or a V1 body that is read, nothing is named
        self.assertNotIn("found_instead", check(answer(headers=other), "P2")["detail"])  # type: ignore[index]
        v1 = {"x402Version": 1, "accepts": [{**ENTRY, "maxAmountRequired": "10000", "resource": "x", "description": ""}]}
        self.assertNotIn("found_instead", check(answer(v1, offer=None, headers=other), "P2")["detail"])  # type: ignore[index]

    def test_p6_reports_the_whole_line_and_all_headers_and_keeps_its_limits(self) -> None:
        resp = answer(headers={"x-pad": "p" * 100})
        size = len(resp["headers"]["payment-required"])
        p6 = check(resp, "P6")
        assert p6 is not None
        self.assertEqual(p6["detail"], {
            "bytes": size, "warn_above": 8192, "error_above": 16384, "line_bytes": len("PAYMENT-REQUIRED: ") + size,
            "all_headers_bytes": sum(len(k) + len(v) + 4 for k, v in resp["headers"].items())})
        # the limits and the verdicts are P6's own, as before: the value alone decides
        for pad, ok, severity in ((0, True, "warning"), (9_000, False, "warning"), (17_000, False, "error")):
            with self.subTest(pad=pad):
                big = {**OFFER, "resource": {"url": "http://127.0.0.1/paid", "description": "d" * pad}}
                got = check(answer(offer=big, headers={"x-pad": "p" * 20_000}), "P6")
                assert got is not None
                self.assertEqual((got["pass"], got["severity"]), (ok, severity))
                self.assertGreater(got["detail"]["all_headers_bytes"], 20_000)
        self.assertEqual((H.HEADER_WARN, H.HEADER_ERROR), (8 * 1024, 16 * 1024))

    def test_a_warning_on_a_new_check_leaves_the_exit_code_as_it_was(self) -> None:
        agrees = json.dumps(OFFER).encode()
        differs = json.dumps({**OFFER, "accepts": [{**ENTRY, "amount": "20000"}]}).encode()
        for flags in ((), ("--fail-on-error",)):
            with self.subTest(flags=flags):
                code_ok, good = cli(agrees, *flags)
                code_warn, bad = cli(differs, *flags)
                p11 = {doc is bad: next(r for r in doc["results"][0]["checks"] if r["check"].startswith("P11 "))
                       for doc in (good, bad)}
                self.assertEqual((p11[False]["pass"], p11[True]["pass"], p11[True]["severity"]), (True, False, "warning"))
                self.assertEqual((code_ok, code_warn), (0, 0), "a warning never changes the exit code")
                self.assertIn("P12", [r["check"].split()[0] for r in bad["results"][0]["checks"]], "the run is timed")


if __name__ == "__main__":
    unittest.main()
