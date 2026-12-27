"""The smallest paid route on Flask: the x402 Python SDK's Flask payment middleware and one
guard (open_payments.py), one GET /paid
at $0.001. X402_FACILITATOR_URL names the facilitator (the probe sets it), PORT the port, EXAMPLE_NETWORK the
network (Solana devnet by default, or eip155:84532 for Base Sepolia), PAY_TO_SOLANA or
PAY_TO_EVM the address you are paid at. Payments that are not final are kept in
open-payments.jsonl, here; X402_OPEN_PAYMENTS names another file, and an empty one keeps them in memory. Run: python server.py.
A quickstart to try the suite. A shop that sells takes examples/payment-record, which keeps the answer that was paid for."""

from __future__ import annotations

import os
import sys

from flask import Flask, jsonify
from open_payments import keep_open
from pay_to import pay_to_for
from x402 import x402ResourceServerSync
from x402.http import HTTPFacilitatorClientSync
from x402.http.middleware.flask import payment_middleware
from x402.mechanisms.evm.exact.server import ExactEvmScheme
from x402.mechanisms.svm.exact.server import ExactSvmScheme

network = os.environ.get("EXAMPLE_NETWORK", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1")
evm = network.startswith("eip155:")
pay_to = pay_to_for(network)

os.environ.setdefault("X402_OPEN_PAYMENTS", "open-payments.jsonl")
try:
    client = keep_open(HTTPFacilitatorClientSync({"url": os.environ["X402_FACILITATOR_URL"]}))
except (OSError, RuntimeError) as e:
    sys.exit(f"X402_OPEN_PAYMENTS: the open payments can't be kept: {e}")
server = x402ResourceServerSync(client)
server.register(network, ExactEvmScheme() if evm else ExactSvmScheme())
routes = {"GET /paid": {"accepts": {"scheme": "exact", "payTo": pay_to, "price": "$0.001", "network": network},
                        "description": "quickstart", "mimeType": "application/json"}}
app = Flask(__name__)
payment_middleware(app, routes, server)
paywall = app.wsgi_app


def one_payment(environ, start_response):  # type: ignore[no-untyped-def]
    """The same payment header twice in one request arrives here as one text with a comma, which no
    payment has. Which one counts is anybody's guess, so neither does (R31)."""
    if any("," in environ.get(name, "") for name in ("HTTP_PAYMENT_SIGNATURE", "HTTP_X_PAYMENT")):
        start_response("400 Bad Request", [("Content-Type", "application/json")])
        return [b'{"error": "the payment header came more than once"}']
    return paywall(environ, start_response)


app.wsgi_app = one_payment  # type: ignore[method-assign]


@app.get("/paid")
def paid():  # type: ignore[no-untyped-def]
    return jsonify(content="paid content")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "4031")), threaded=True)
