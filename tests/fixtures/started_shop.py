"""What `x402conf resource --start` and `live --start` run in test_start_option.py: a server that prints while it works,
with a helper in its own process group that doesn't hear SIGTERM. It answers a paid route and GET /supported. NOTES is a
folder for its notes; MODE "silent" never opens the port, "ends" stops before it does, "asks" sends the stand-in a /verify
and a /settle."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

notes, mode, service = os.environ["NOTES"], os.environ.get("MODE", ""), os.environ["X402_FACILITATOR_URL"]


def note(name: str, text: str) -> None:
    with open(os.path.join(notes, name + ".new"), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(os.path.join(notes, name + ".new"), os.path.join(notes, name))


helper = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                           "print('ready', flush=True); time.sleep(600)"], stdout=subprocess.PIPE)
assert helper.stdout and helper.stdout.readline()
note("facilitator", f"{service} {os.environ.get('FACILITATOR_URL', '')}")
note("pids", f"{os.getpid()} {helper.pid}")
print('{"verdict": "pass", "printed": "by the shop"}', flush=True)
print("a line on stderr", file=sys.stderr, flush=True)
if mode == "ends":
    sys.exit(3)
if mode == "asks":
    said = []
    for at in ("/verify", "/settle"):
        q = urllib.request.Request(service + at, json.dumps({"paymentRequirements": {"network": "eip155:84532"}}).encode())
        with urllib.request.urlopen(q, timeout=10) as r:
            said.append(json.load(r))
    note("said", json.dumps(said))
if mode == "silent":
    helper.wait()
with urllib.request.urlopen(service + "/supported", timeout=10) as r:
    supported = r.read()
OFFER = {"x402Version": 2, "error": "payment required",
         "resource": {"url": f"http://127.0.0.1:{os.environ['PORT']}/paid"},
         "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
                      "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                      "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
                      "extra": {"name": "USDC", "version": "2"}}]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        with open(os.path.join(notes, "asked"), "a", encoding="utf-8") as f:
            f.write(json.dumps([self.command, self.path, "payment-signature" in self.headers]) + "\n")

    def do_GET(self) -> None:  # noqa: N802
        paid = self.path == "/paid"
        body = b"{}" if paid else supported
        self.send_response(402 if paid else 200)
        if paid:
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(OFFER).encode()).decode())
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
