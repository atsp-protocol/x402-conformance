"""A stand-in seller for docs/ADVERTISED.md: two paid addresses, and the short one its old docs still name. It asks for
payment and never takes one. The address it names, as advertised.json does, is one for tests: anybody can have its key,
so your own shop and your own list name your own.

    python3 examples/advertised/server.py
    x402conf resource --advertised examples/advertised/advertised.json --fail-on-error
"""
from __future__ import annotations

import base64
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PRICES = {"/v1/report": "10000", "/v1/quote": "2000", "/report": "10000"}

# the address of the key sha256("x402-conformance: an address for tests")
PAY_TO = "0x789Df09f16803E86c01b6DF944eDB852504a1510"


class Seller(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        amount = PRICES.get(self.path)
        self.send_response(402 if amount else 404)
        if amount:
            offer = {"scheme": "exact", "network": "eip155:84532", "amount": amount, "maxTimeoutSeconds": 60,
                     "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                     "payTo": PAY_TO, "extra": {"name": "USDC", "version": "2"}}
            required = {"x402Version": 2, "error": "Payment required",
                        "resource": {"url": f"http://{self.headers.get('host')}{self.path}", "description": "A report",
                                     "mimeType": "application/json"}, "accepts": [offer]}
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(required).encode()).decode())
        self.send_header("content-length", "0")
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 4021
    print(f"the stand-in seller listens on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Seller).serve_forever()
