#!/usr/bin/env python3
"""XC-219: url-mode acceptance against a loopback stand-in, in-process with an injected resolver."""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))
import url_run as U  # noqa: E402
from x402conf.pacing import Pacer  # noqa: E402

REPO = "atsp-protocol/x402-conformance-demo"
HOST = "demo.example.com"
URL = f"https://{HOST}/paid"
OFFER = {"x402Version": 2, "resource": {"url": URL},
         "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "10000",
                      "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                      "payTo": "0x000000000000000000000000000000000000dEaD", "maxTimeoutSeconds": 300,
                      "extra": {"name": "USDC", "version": "2"}}]}
PR = base64.b64encode(json.dumps(OFFER).encode()).decode()


def serve():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            if self.path == "/.well-known/x402":
                body = json.dumps({"x402Version": 2, "repository": f"github.com/{REPO}",
                                   "resources": [{"url": URL}]}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = b'{"error":"payment required"}'
            self.send_response(402)
            self.send_header("PAYMENT-REQUIRED", PR)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    srv = serve()
    port = srv.server_address[1]
    calls = []

    class Resp:
        def __init__(self, status, headers, body):
            self.status, self.headers, self._b = status, headers, io.BytesIO(body)
        def read(self, n=-1):
            return self._b.read(n)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def opener(req, *a, **k):
        calls.append((req.get_method(), req.full_url))
        path = "/.well-known/x402" if req.full_url.endswith("/.well-known/x402") else "/paid"
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
                return Resp(r.status, r.headers, r.read())
        except urllib.error.HTTPError as e:
            return Resp(e.code, e.headers, e.read())

    # The resolver maps the test name to 127.0.0.1 for the pinned connection; the public answer lets the
    # in-process acceptance pass the preflight check without a command-line escape hatch.
    seen_resolve = []
    def resolve(host):
        seen_resolve.append(host)
        return ["127.0.0.1"] if len(seen_resolve) > 1 else ["93.184.215.14"]

    pacer = Pacer(5, 8, log=io.StringIO(), clock=lambda: 0.0, sleep=lambda s: None, wall=lambda: 0.0)
    doc = U.run(URL, consent={"listing", "data_license", "testnet_only", "badge", "unpaid_live"},
                repository=REPO, opener=opener, resolve=resolve, pacer=pacer)
    srv.shutdown()
    srv.server_close()
    print(json.dumps({"eligible": doc["eligible"], "ownership": doc["ownership"]["proven"],
                      "requests": len(doc["requests"]), "resolved": sorted(set(seen_resolve))}))
    if not (doc["eligible"] and doc["ownership"]["proven"] and len(doc["requests"]) <= 2):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
