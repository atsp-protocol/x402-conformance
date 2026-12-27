"""XC-417: P4 warns when an exact offer pays to something that is no address, or to the zero address. Its verdict stays."""

from __future__ import annotations

import base64
import contextlib
import http.server
import io
import json
import threading
import unittest
from typing import Any

from x402conf import cli
from x402conf import harness as H

EVM = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "10000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
    "maxTimeoutSeconds": 60,
    "extra": {"name": "USDC", "version": "2"},
}
SOLANA = {
    **EVM,
    "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
    "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    "payTo": "11111111111111111111111111111112",
    "extra": {"feePayer": "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"},
}


def header(*offers: dict[str, Any]) -> str:
    doc = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": list(offers)}
    return base64.b64encode(json.dumps(doc).encode()).decode()


def p4(*offers: dict[str, Any]) -> dict[str, Any]:
    rows = H.check_402({"status": 402, "headers": {"payment-required": header(*offers)}, "body": b"{}"})
    return dict(next(r for r in rows if r["check"].startswith("P4 ")))


def warned(*offers: dict[str, Any]) -> list[tuple[int, str]]:
    return [(w["index"], w["warning"]) for w in p4(*offers)["detail"].get("warnings", [])]


class PayTo(unittest.TestCase):
    def test_a_value_that_is_no_address_warns_on_evm_and_on_solana(self) -> None:
        for offer, form in ((EVM, "0x and 40 hexadecimal digits"), (SOLANA, "32 bytes in base58")):
            for value in ("0x1234", "hello", "merchant", EVM["payTo"] + "0", "l" * 32):
                ((index, text),) = warned(EVM, {**offer, "payTo": value})
                self.assertEqual(index, 1, "it names the entry")
                for part in (
                    json.dumps(value),
                    f"is no address on {offer['network']} ({form})",
                    "allows a role word such as merchant",
                    "a stock client cannot pay to it",
                ):
                    self.assertIn(part, text)
        self.assertEqual(len(warned({**EVM, "payTo": SOLANA["payTo"]})), 1, "an address of the other family is none here")
        ((_, text),) = warned({**EVM, "payTo": "\x1b[2Jz" + "y" * 200})
        self.assertIn('"\\u001b[2Jz' + "y" * 59 + '"', text, "64 characters at most, and nothing raw")
        self.assertNotRegex(text, r"[\x00-\x1f]")

    def test_the_zero_address_warns(self) -> None:
        for offer, zero in ((EVM, "0x" + "0" * 40), (SOLANA, "1" * 32)):
            ((_, text),) = warned({**offer, "payTo": zero})
            self.assertIn(f"is the zero address of {offer['network']}, so a payment to it fails or is lost", text)

    def test_a_good_address_in_any_case_gives_no_warning(self) -> None:
        for to in (EVM["payTo"], EVM["payTo"].lower(), "0x" + EVM["payTo"][2:].upper()):
            self.assertEqual(warned({**EVM, "payTo": to}), [], to)
        self.assertEqual(warned(SOLANA), [])

    def test_other_schemes_and_networks_are_left_alone(self) -> None:
        # upto and batch-settlement pay to the payTo too: tests/test_dead_pay_to.py holds that they are warned of
        for change in ({"scheme": "a-scheme-of-its-own"}, {"network": "stellar:testnet"}, {"network": "xrpl:1"},
                       {"network": "base"}):
            self.assertEqual(warned({**EVM, "payTo": "hello", **change}), [], change)

    def test_the_verdict_and_the_exit_code_stay(self) -> None:
        for value in ("hello", "0x" + "0" * 40):
            self.assertIs(p4({**EVM, "payTo": value})["pass"], True)
        self.assertIs(p4({**EVM, "payTo": ""})["pass"], False, "an empty one fails as before")

        class Seller(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(402)
                self.send_header("PAYMENT-REQUIRED", header({**EVM, "payTo": "hello"}))
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a: Any) -> None:
                return None

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Seller)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["resource", f"http://127.0.0.1:{server.server_address[1]}/paid", "--fail-on-error"])
        self.assertEqual(rc, 0)
        self.assertIn("is no address on eip155:84532", out.getvalue())


if __name__ == "__main__":
    unittest.main()
