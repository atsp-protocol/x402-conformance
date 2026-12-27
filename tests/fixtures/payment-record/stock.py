"""The shop of examples/payment-record/fastapi with the record taken out: the same offer behind the stock middleware."""
import os

import uvicorn
from fastapi import FastAPI
from x402 import x402ResourceServer
from x402.http import HTTPFacilitatorClient
from x402.http.middleware.fastapi import payment_middleware
from x402.mechanisms.evm.exact.server import ExactEvmScheme

NETWORK = "eip155:84532"
server = x402ResourceServer(HTTPFacilitatorClient({"url": os.environ["X402_FACILITATOR_URL"]}))
server.register(NETWORK, ExactEvmScheme())
app = FastAPI()
till = payment_middleware({"GET /paid": {"accepts": {"scheme": "exact", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
                                                      "price": "$0.001", "network": NETWORK},
                                         "description": "an example", "mimeType": "application/json"}}, server)


@app.middleware("http")
async def paid_first(request, call_next):  # type: ignore[no-untyped-def]
    return await till(request, call_next)


@app.get("/paid")
async def paid() -> dict[str, str]:
    return {"content": "paid content"}


uvicorn.run(app, host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")
