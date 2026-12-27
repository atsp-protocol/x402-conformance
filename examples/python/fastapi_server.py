"""A stock FastAPI resource server: the upstream x402 Python SDK's payment middleware with its defaults, as the x402
examples set it up. X402_FACILITATOR_URL names its facilitator, EXAMPLE_NETWORK picks Solana devnet (default) or Base
Sepolia (eip155:84532), PORT its port, PAY_TO_SOLANA or PAY_TO_EVM the
address it is paid at. Run: python examples/python/fastapi_server.py
What our compatibility matrix measures, not a shop to copy: that is examples/fastapi to try the suite, examples/payment-record
to sell."""

from __future__ import annotations

import os

import uvicorn
from fastapi import FastAPI
from pay_to import pay_to_for
from x402 import x402ResourceServer
from x402.http import HTTPFacilitatorClient
from x402.http.middleware.fastapi import payment_middleware
from x402.mechanisms.evm.exact.server import ExactEvmScheme
from x402.mechanisms.svm.exact.server import ExactSvmScheme

DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
BASE_SEPOLIA = "eip155:84532"


def create_app(facilitator_url: str, network: str = DEVNET) -> FastAPI:
    evm = network == BASE_SEPOLIA
    pay_to = pay_to_for(network)
    server = x402ResourceServer(HTTPFacilitatorClient({"url": facilitator_url}))
    server.register(network, ExactEvmScheme() if evm else ExactSvmScheme())
    routes = {"GET /paid": {"accepts": {"scheme": "exact", "payTo": pay_to, "price": "$0.001", "network": network},
                            "description": "stock fastapi example", "mimeType": "application/json"}}
    app = FastAPI()
    mw = payment_middleware(routes, server)

    @app.middleware("http")
    async def x402_middleware(request, call_next):  # type: ignore[no-untyped-def]
        return await mw(request, call_next)

    @app.get("/paid")
    async def paid() -> dict[str, str]:
        return {"content": "paid content"}

    return app


if __name__ == "__main__":
    app = create_app(os.environ["X402_FACILITATOR_URL"], os.environ.get("EXAMPLE_NETWORK", DEVNET))
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "4030")), log_level="warning")
