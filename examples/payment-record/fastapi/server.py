"""A shop on FastAPI whose payments are remembered: payment_record.py is the file to copy, this one shows its use.
X402_FACILITATOR_URL names the facilitator (the probe sets it), PORT the port, PAYMENTS_FILE the record, RPC_URL
a node of yours, PAY_TO_EVM the address you are paid at."""

from __future__ import annotations

import os

import uvicorn
from fastapi import FastAPI, Request
from payment_record import CountedSettles, Payments, look_up_on_chain, sell
from x402 import x402ResourceServer
from x402.http import HTTPFacilitatorClient
from x402.mechanisms.evm.exact.server import ExactEvmScheme

NETWORK = "eip155:84532"  # Base Sepolia, a test network
PAY_TO = os.environ.get("PAY_TO_EVM")  # yours, and the same after a restart: a payment signed before it names this address
if not PAY_TO:
    raise SystemExit("Set PAY_TO_EVM to your own address on Base Sepolia: this shop is paid there.")
counted = CountedSettles(HTTPFacilitatorClient({"url": os.environ["X402_FACILITATOR_URL"]}))
server = x402ResourceServer(counted)
server.register(NETWORK, ExactEvmScheme())
record = Payments(os.environ.get("PAYMENTS_FILE", "payments.jsonl"))
app = FastAPI()


async def content(_request: Request) -> dict[str, str]:
    return {"content": "paid content"}


sell(app, "/paid", {"accepts": {"scheme": "exact", "payTo": PAY_TO, "price": "$0.001",
                                "network": NETWORK}, "description": "an example", "mimeType": "application/json"},
     server, record, content, look_up=look_up_on_chain(os.environ["RPC_URL"]) if os.environ.get("RPC_URL") else None,
     settle_calls=counted.calls)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "4030")), log_level="warning")
