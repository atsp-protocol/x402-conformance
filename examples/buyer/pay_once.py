"""A buyer's program to copy: one paid call over x402 with the Python package's client, and what it leaves to you.

    python pay_once.py                 reads the address from X402_RESOURCE_URL
    npx -y x402-conformance-svm client --start "python pay_once.py"     checks it; nothing is paid

WHAT IT ADDS TO THE CLIENT, AND WHY
- It pays on one network, in one token and up to one amount, and nothing else (X402_CLIENT_NETWORK, X402_CLIENT_ASSET,
  X402_CLIENT_MAX_ATOMIC), and it signs no payment that holds longer than an hour.
- It keeps the signed payment on disk BEFORE it sends it, and after a lost answer or a restart it sends THE SAME ONE again.
  A new signature would be a second payment; the same one can be charged once.
- It takes no 200 for the goods that is a payment requirement in disguise, and follows no redirect with a payment in its hand.
THE KEY: X402_CLIENT_KEY if you set it; without one it makes a key in memory that holds nothing, which is all a check needs.
Don't give a check a key with money: some checks offer a payment that a good client refuses, and a faulty one signs it."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
from eth_account import Account
from x402 import x402Client
from x402.http.clients.httpx import x402AsyncTransport
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import register_exact_evm_client

URL = os.environ.get("X402_RESOURCE_URL") or (sys.argv[1] if len(sys.argv) > 1 else "")
NETWORK = os.environ.get("X402_CLIENT_NETWORK", "eip155:84532")      # Base Sepolia, a test network
MOST = int(os.environ.get("X402_CLIENT_MAX_ATOMIC", "10000"))        # atomic units: 0.01 USDC
TOKEN = os.environ.get("X402_CLIENT_ASSET", "0x036CbD53842c5426634e7929541eC2318f3dCF7e")   # USDC on Base Sepolia
LONGEST = 3600   # seconds: the seller says how long a payment holds, and I sign none that holds longer
# One job, one purchase: give each order an X402_JOB of its own. The address is in the name too: a payment kept for one
# seller never goes to another.
KEPT = Path(os.environ.get("X402_STATE_DIR", ".")) / (
    f"{os.environ.get('X402_JOB', 'job')}-{hashlib.sha256(URL.encode()).hexdigest()[:16]}.payment")
HEADER = "PAYMENT-SIGNATURE"


def unfit(o: Any) -> str | None:
    """Why I don't pay an offer, or None when I do."""
    amount, seconds = str(getattr(o, "amount", "")), getattr(o, "max_timeout_seconds", None)
    if o.network != NETWORK:
        return "it is on another network"
    if str(o.asset).lower() != TOKEN.lower():
        return "it is in another token"
    if not (amount.isascii() and amount.isdigit() and int(amount) <= MOST):
        return "its amount is no whole number at or below my limit"
    if type(seconds) is not int or not 1 <= seconds <= LONGEST:
        return f"its maxTimeoutSeconds is no whole number from 1 to {LONGEST}"
    return None


def within(_version: int, offers: list[Any]) -> list[Any]:
    """Only an offer on my network, in my token, for a whole number of units, at or below my limit, that ends in time."""
    fit = [o for o in offers if not unfit(o)]
    if not fit:
        raise ValueError("I sign nothing: " + "; ".join(dict.fromkeys(str(unfit(o)) for o in offers)))
    return fit


class Keep(httpx.AsyncBaseTransport):
    """The one place a payment leaves from: the first signed payment of this job is written down, and every later try sends
    that one."""

    def __init__(self) -> None:
        self.wire = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if signed := request.headers.get(HEADER):
            # O_EXCL: the first one to write it wins, also when the job was started twice at the same moment
            with contextlib.suppress(FileExistsError), \
                    open(os.open(KEPT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
                f.write(signed)
                f.flush()
                os.fsync(f.fileno())
            request.headers[HEADER] = KEPT.read_text(encoding="ascii")
        return await self.wire.handle_async_request(request)

    async def aclose(self) -> None:
        await self.wire.aclose()


def goods(answer: httpx.Response) -> Any:
    """The goods, or an error: a 200 that carries a payment requirement is no goods."""
    if answer.is_redirect:
        raise ValueError(f"a redirect to {answer.headers.get('location')}: not followed with a payment")
    if not answer.is_success:
        raise ValueError(f"the seller answered {answer.status_code}: {answer.text[:200]}")
    if "payment-required" in answer.headers:
        raise ValueError("a 200 that carries PAYMENT-REQUIRED is no goods")
    body = answer.json()
    if isinstance(body, dict) and ("accepts" in body or ("x402Version" in body and "error" in body)):
        raise ValueError("a 200 whose body is a payment requirement is no goods")
    return body


async def buy() -> Any:
    # Both this and the policy are needed. The client's own spend controls hold the limit for the token; without them one
    # malformed offer in a seller's list ends the whole call with an error, though a good offer stands beside it.
    client = x402Client()
    client.set_spend_controls({"allowed_assets": [
        {"network": NETWORK, "asset": TOKEN, "max_amount_per_payment": str(MOST)}]})
    account = Account.from_key(os.environ["X402_CLIENT_KEY"]) if os.environ.get("X402_CLIENT_KEY") else Account.create()
    register_exact_evm_client(client, EthAccountSigner(account), networks=NETWORK, policies=[within])
    keep = Keep()
    async with httpx.AsyncClient(transport=x402AsyncTransport(client, keep), timeout=30, follow_redirects=False) as pay, \
            httpx.AsyncClient(transport=keep, timeout=30, follow_redirects=False) as plain:
        for attempt in (1, 2):   # the same payment once more, never a third time, and never a new one
            try:
                # A payment of this job is on disk: it goes first, as it is. The seller answers it from its record, or the
                # token takes it once.
                if KEPT.exists():
                    return goods(await plain.get(URL, headers={HEADER: KEPT.read_text(encoding="ascii")}))
                return goods(await pay.get(URL))
            except Exception:
                if attempt == 2 or not KEPT.exists():   # nothing was signed: asking again changes nothing
                    raise


if __name__ == "__main__":
    try:
        print(json.dumps({"value": asyncio.run(buy())}))
    except Exception as e:  # noqa: BLE001  the caller reads one line, whatever went wrong
        out = " (a payment of this job may be out: don't sign another)" if KEPT.exists() else ""
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:300] + out}))
        sys.exit(1)
