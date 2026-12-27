"""The smallest paid route on FastAPI: the x402 Python SDK's payment middleware and one
guard (open_payments.py), one GET /paid at
$0.001. X402_FACILITATOR_URL names the facilitator (the probe sets it), PORT the port, EXAMPLE_NETWORK the network
(Solana devnet by default, or eip155:84532 for Base Sepolia), PAY_TO_SOLANA or
PAY_TO_EVM the address you are paid at. Payments that are not final are kept in
open-payments.jsonl, here; X402_OPEN_PAYMENTS names another file, and an empty one keeps them in memory. Run: python server.py.
A quickstart to try the suite. A shop that sells takes examples/payment-record, which keeps the answer that was paid for."""

from __future__ import annotations

import os
import sys

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from open_payments import keep_open
from pay_to import pay_to_for
from x402 import x402ResourceServer
from x402.http import HTTPFacilitatorClient
from x402.http.middleware.fastapi import payment_middleware
from x402.mechanisms.evm.exact.server import ExactEvmScheme
from x402.mechanisms.svm.exact.server import ExactSvmScheme

network = os.environ.get("EXAMPLE_NETWORK", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1")
evm = network.startswith("eip155:")
pay_to = pay_to_for(network)

os.environ.setdefault("X402_OPEN_PAYMENTS", "open-payments.jsonl")
try:
    client = keep_open(HTTPFacilitatorClient({"url": os.environ["X402_FACILITATOR_URL"]}))
except (OSError, RuntimeError) as e:
    sys.exit(f"X402_OPEN_PAYMENTS: the open payments can't be kept: {e}")
server = x402ResourceServer(client)
server.register(network, ExactEvmScheme() if evm else ExactSvmScheme())
routes = {"GET /paid": {"accepts": {"scheme": "exact", "payTo": pay_to, "price": "$0.001", "network": network},
                        "description": "quickstart", "mimeType": "application/json"}}
app = FastAPI()
mw = payment_middleware(routes, server)


@app.middleware("http")
async def x402_middleware(request, call_next):  # type: ignore[no-untyped-def]
    # The same payment header twice in one request: which one counts is anybody's guess, so neither does (R31).
    if any(len(request.headers.getlist(name)) > 1 for name in ("payment-signature", "x-payment")):
        return JSONResponse({"error": "the payment header came more than once"}, 400)
    return await mw(request, call_next)


@app.get("/paid")
async def paid() -> dict[str, str]:
    return {"content": "paid content"}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "4030")), log_level="warning")
