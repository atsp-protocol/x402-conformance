"""A demo x402 facilitator for the suite's own end-to-end listing run (standard library only).

GET /supported answers a V2 SupportedResponse for the exact scheme on Base Sepolia (eip155:84532). It verifies and
settles nothing: /verify and /settle answer 501. It holds no key; the signer it names is the burn address.
Usage: python3 facilitator.py [PORT] (default 4021, listening on 0.0.0.0 inside the container; the run maps it to
127.0.0.1 only)."""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 4021
SUPPORTED = {
    "kinds": [{"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}],
    "extensions": [],
    "signers": {"eip155:*": ["0x000000000000000000000000000000000000dEaD"]},
}


class Handler(BaseHTTPRequestHandler):
    server_version = "demo-x402"
    sys_version = ""

    def log_message(self, fmt: str, *args: object) -> None:
        pass

    def send(self, code: int, doc: object) -> None:
        out = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/supported":
            self.send(200, SUPPORTED)
        else:
            self.send(404, {"error": "not found"})

    def do_POST(self) -> None:
        self.send(501, {"error": "this demo verifies and settles nothing"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
