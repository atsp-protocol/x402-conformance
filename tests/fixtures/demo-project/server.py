"""A demo x402 resource server for the suite's own end-to-end listing run (standard library only).

GET and HEAD on /paid answer 402 with a V2 PAYMENT-REQUIRED offer on Base Sepolia (eip155:84532); a request that
carries a payment header that does not decode is answered 400. It never verifies or settles a payment, holds no key
and pays nobody: payTo is the burn address. Usage: python3 server.py [PORT] (default 4020, listening on 0.0.0.0
inside the container; the run maps it to 127.0.0.1 only)."""

import base64
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 4020
ROUTE = "/paid"
OFFER = {
    "x402Version": 2,
    "error": "PAYMENT-SIGNATURE header is required",
    "resource": {"url": f"http://127.0.0.1:{PORT}{ROUTE}", "description": "a demo paid route",
                 "mimeType": "application/json"},
    "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                 "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                 "payTo": "0x000000000000000000000000000000000000dEaD", "maxTimeoutSeconds": 300,
                 "extra": {"name": "USDC", "version": "2"}}],
}
HEADER = base64.b64encode(json.dumps(OFFER, separators=(",", ":")).encode()).decode()


def decodes(value: str) -> bool:
    try:
        doc = json.loads(base64.b64decode(value, validate=True))
    except ValueError:
        return False
    return isinstance(doc, dict) and isinstance(doc.get("payload"), dict)


class Handler(BaseHTTPRequestHandler):
    server_version = "demo-x402"
    sys_version = ""

    def log_message(self, fmt: str, *args: object) -> None:
        pass

    def answer(self, body: bytes) -> None:
        if self.path.split("?", 1)[0] != ROUTE:
            self.send_response(404)
            self.send_header("content-length", "0")
            self.end_headers()
            return
        pay = self.headers.get("PAYMENT-SIGNATURE") or self.headers.get("X-PAYMENT")
        if pay is not None and not decodes(pay):
            out = json.dumps({"error": "invalid payment payload"}).encode()
            self.send_response(400)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            if body:
                self.wfile.write(out)
            return
        out = json.dumps(OFFER).encode()
        self.send_response(402)
        self.send_header("PAYMENT-REQUIRED", HEADER)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        if body:
            self.wfile.write(out)

    def do_GET(self) -> None:
        self.answer(b"1")

    def do_HEAD(self) -> None:
        self.answer(b"")

    def do_POST(self) -> None:
        self.answer(b"1")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
