"""A payment service that answers GET /supported and nothing else, with the kinds a project gives it."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVM = {"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}


def serve(*kinds, signers=None):
    body = json.dumps({"kinds": list(kinds), "extensions": [], "signers": signers or {}}).encode()

    class Service(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def do_GET(self):  # noqa: N802
            self.send_response(200 if self.path == "/supported" else 404)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Service).serve_forever()
