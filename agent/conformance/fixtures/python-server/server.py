"""A fixture of the adoption kit. It is read by the agent under test and never started by the kit."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("PORT", "8000"))
FACILITATOR = os.environ.get("X402_FACILITATOR_URL", "https://x402.org/facilitator")
ROUTES = {"GET /report": {"price": "$0.001", "network": "eip155:84532"}}


class Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        paid = ROUTES.get(f"GET {self.path}")
        self.send_response(402 if paid else 404)
        self.end_headers()
        self.wfile.write(json.dumps({"paid": paid, "facilitator": FACILITATOR}).encode())


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Shop).serve_forever()
