"""A payment record for a shop on FastAPI: one file to copy. It sells GET routes over x402 (scheme "exact" on an EVM network,
EIP-3009) and remembers every signed payment: without a record, a buyer whose answer got
lost has paid and gets nothing.

  settling   the handler, /verify or /settle is running: copies of the same payment wait for it
  unsure     /settle was asked and gave no clear yes: nothing is served, the payment is named, a resend asks again
  settled    paid: whoever sends the same signed payment for the same address again gets the same answer

WHAT IT DOES NOT DO, AND WHAT TO KNOW
- One process for each file (uvicorn with one worker). A second one refuses to start. Two replicas need a shared store with
  an atomic reservation in place of this file. Two shops that share a pay_to share one record, or each gets an address of
  its own. The lock is the operating system's: Linux and macOS, on a disk of their own.
- A payment service that answers "duplicate" has seen the payment before; that doesn't say that you were paid. Only the
  transfer on the chain does. Give `sell` a `look_up` (look_up_on_chain below) and the shop finds it; without one it answers
  409 and names the payment.
- GET alone, one price for a route, EIP-3009 alone. No other scheme, no Solana, no request body.
- The answer that was bought lies in the file in clear, with the payer's address and the nonce. No signature does. Whoever
  holds the signed payment gets that answer again until `keep_seconds` after the payment's own time limit.
- Each payment waits for the disk (fsync). No load was measured. Tested by x402-conformance, not audited."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from x402 import x402ResourceServer
from x402.http import x402HTTPResourceServer
from x402.http.middleware.fastapi import FastAPIAdapter
from x402.http.types import HTTPRequestContext
from x402.http.utils import decode_payment_signature_header, encode_payment_response_header
from x402.schemas import PaymentRequirements, SettleResponse

log = logging.getLogger("payment-record")
AUTHORIZATION_USED = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"  # (address payer, bytes32 nonce)
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"  # (address from, address to, uint256 value)
SEEN_BEFORE = re.compile(r"^duplicate_settlement$|nonce_already_used$")
# Reasons of a payment service that say nobody was charged: the payer has no money. Short on purpose: a reason that isn't here
# keeps the payment open. Each word with who says it: insufficient_funds (the specification's own word);
# invalid_exact_evm_insufficient_balance (the packages @x402/evm 2.34.0 and x402 2.32.0 for Python, scheme exact);
# invalid_exact_evm_insufficient_funds (the Go module, protocol version 1).
NOBODY_CHARGED = re.compile(r"insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds")
FIELDS = ("key", "ref", "valid_before", "valid_after", "digest", "url", "state", "transaction", "requirements", "extensions",
          "body", "headers", "seen", "no_money")
Payment = dict[str, Any]
LookUp = Callable[..., Awaitable["str | None"]]


class CountedSettles:
    """Counts the calls of /settle that really leave for the payment service, for each payment. The stock server asks a second
    time by itself when the first answer was "pending" and hands on the second answer alone; without a count of your own, a
    refusal can't be told from the second word about a payment that the first call moved. Give this to x402ResourceServer in
    place of the client, and its `calls` to sell()."""

    def __init__(self, client: Any) -> None:
        self._client, self._made = client, {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    async def settle(self, payload: Any, requirements: Any) -> Any:
        a = (getattr(payload, "payload", None) or {}).get("authorization") or {}
        key = f"{a.get('from')}:{a.get('nonce')}".lower()
        self._made[key] = self._made.get(key, 0) + 1
        return await self._client.settle(payload, requirements)

    def calls(self, key: str) -> int:
        return int(self._made.get(key, 0))


def _read_payment(header: str) -> tuple[Any, Payment] | None:
    """The payment and what the record keeps of it, or None when there is no EIP-3009 authorization: the SDK then refuses it."""
    try:
        payload = decode_payment_signature_header(header)
        a, signature = payload.payload["authorization"], payload.payload["signature"]
        if not all(re.fullmatch(r"0x[0-9a-fA-F]+", v) for v in (a["from"], a["to"], a["nonce"], signature)):
            return None
        if not all(re.fullmatch(r"[0-9]{1,78}", str(a[k])) for k in ("value", "validAfter", "validBefore")):
            return None
        # By payer and nonce, which is what the token contract spends: a re-encoded copy is the same payment.
        signed = " ".join(str(v) for v in (a["to"], a["value"], a["validAfter"], a["validBefore"], signature)).lower()
        return payload, {"key": f"{a['from']}:{a['nonce']}".lower(), "ref": a["nonce"], "valid_before": int(a["validBefore"]),
                         "valid_after": int(a["validAfter"]),
                         "digest": hashlib.sha256(signed.encode()).hexdigest()}
    except Exception:
        return None


def look_up_on_chain(rpc_url: str, blocks: int = 5000, after_blocks: int = 12) -> LookUp:
    """Finds the transfer that a payment made: the transaction's hash, or None when there is none in the last `blocks` blocks.
    A used nonce alone proves nothing, since a payer can cancel one: it takes the transfer that follows it, to your address, for
    the price. A mined one counts at once: how many blocks to wait for is your choice, and none are waited for here."""

    def word(address: str) -> str:
        return "0x" + address[2:].lower().rjust(64, "0")

    async def look_up(*, network: str, payer: str, nonce: str, asset: str, pay_to: str, amount: str,
                      valid_after: int | None = None, valid_before: int | None = None) -> str | None:
        async with httpx.AsyncClient(timeout=5) as client:
            async def ask(method: str, params: list[Any]) -> Any:
                said = (await client.post(rpc_url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})).json()
                if said.get("error") or "result" not in said:
                    raise RuntimeError(f"{method}: {said.get('error')}")
                return said["result"]

            chain = f"eip155:{int(await ask('eth_chainId', []), 16)}"
            if chain != network:
                raise RuntimeError(f"the node is on {chain}, the payment on {network}")
            latest = int(await ask("eth_blockNumber", []), 16)
            start = max(0, latest - blocks)
            wanted = {"address": asset, "topics": [AUTHORIZATION_USED, word(payer), nonce], "fromBlock": hex(start)}
            used = await ask("eth_getLogs", [wanted])
            for entry in used:
                receipt = await ask("eth_getTransactionReceipt", [entry["transactionHash"]])
                if not receipt or receipt["status"] != "0x1":
                    continue
                after = [x for x in receipt["logs"] if int(x["logIndex"], 16) > int(entry["logIndex"], 16)
                         and x["address"].lower() == asset.lower() and x["topics"][0] == TRANSFER]
                if (after and after[0]["topics"][1].lower() == word(payer)
                        and after[0]["topics"][2].lower() == word(pay_to) and int(after[0]["data"], 16) >= int(amount)):
                    return str(entry["transactionHash"])
            # NEVER, and not only "not found": the chain's own clock is past the payment's time by `after_blocks` blocks, so the
            # token refuses it from now on; and the blocks that were read reach back to
            # before the payment could be used. The shop's own clock is not asked. A node that lags ends up at "not found".
            if valid_before is None or valid_after is None:
                return None

            async def time(n: int) -> int:
                """A block without a time that can be read is no answer: it raises, and the payment stays open."""
                block = await ask("eth_getBlockByNumber", [hex(n), False])
                stamp = block.get("timestamp") if isinstance(block, dict) else None
                if not isinstance(stamp, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", stamp):
                    raise RuntimeError("the node named no time for a block")
                return int(stamp, 16)
            if latest - after_blocks < 0 or await time(latest - after_blocks) < valid_before:
                return None
            if start > 0 and await time(start) > valid_after:
                return None
            return "never"

    return look_up


class Payments:
    """The record. `keep_seconds`: how long an answer is kept after its payment's time limit. `max_bytes`: when the file has
    grown past it and nothing in it is old enough to go, new payments are refused before anybody is charged."""

    def __init__(self, path: str, *, keep_seconds: int = 24 * 3600, max_bytes: int = 64 * 1024 * 1024) -> None:
        self.path, self.keep_seconds, self.max_bytes = path, keep_seconds, max_bytes
        self.known: dict[str, Payment] = {}
        self._lock = os.open(f"{path}.lock", os.O_RDWR | os.O_CREAT, 0o600)  # held as long as this process lives
        # A shop is started again the moment it was ended: the one before it may be on its way out.
        patience = time.monotonic() + 5
        while True:
            try:
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > patience:
                    os.close(self._lock)
                    raise RuntimeError(f"{path} is in use by another shop: one process for each file") from None
            time.sleep(0.1)
        data = b""
        if os.path.exists(path):
            with open(path, "rb") as f:
                data = f.read()
        lines = data.split(b"\n")
        for i, line in enumerate(lines):
            if not line:
                continue
            try:
                p = json.loads(line)
            except ValueError as e:
                if i == len(lines) - 1:
                    break  # no line end behind it: the write that a crash cut off
                raise RuntimeError(f"{path} line {i + 1} is damaged") from e
            if p["state"] == "free":
                self.known.pop(p["key"], None)
            else:
                self.known[p["key"]] = p
        # The process ended while these were open. /settle may have been asked: only the buyer's resend can find out. One
        # that was seen before its first try here stays closed: what it paid for, it bought somewhere else.
        for p in self.known.values():
            if p["state"] != "settled":
                p.update(state="unsure", asked=True, open=not p.get("seen"))
        self._fd: int | None = None
        self._sweep()

    @staticmethod
    def _row(p: Payment) -> bytes:
        return json.dumps({k: p[k] for k in FIELDS if p.get(k) is not None}, separators=(",", ":")).encode() + b"\n"

    def _sweep(self) -> None:
        """Drops what is too old, and writes the file anew."""
        now = time.time()
        for key, p in list(self.known.items()):
            if p["state"] != "settling" and p["valid_before"] + self.keep_seconds < now:
                del self.known[key]
        data = b"".join(self._row(p) for p in self.known.values() if p.get("requirements"))
        fd = os.open(f"{self.path}.tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f"{self.path}.tmp", self.path)
        folder = os.open(os.path.dirname(os.path.abspath(self.path)), os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
        if self._fd is not None:
            os.close(self._fd)
        self._fd = os.open(self.path, os.O_WRONLY | os.O_APPEND, 0o600)
        self._bytes, self._next_sweep = len(data), now + 3600

    def write(self, p: Payment, *, room: bool = False) -> None:
        """Raises when the line isn't safely on the disk. `room`: ask first whether a new payment still fits."""
        line = self._row(p)
        if time.time() > self._next_sweep or (room and self._bytes + len(line) > self.max_bytes):
            self._sweep()
        if room and self._bytes + len(line) > self.max_bytes:
            raise RuntimeError(f"{self.path} is full ({self.max_bytes} bytes)")
        assert self._fd is not None
        try:
            left = memoryview(line)
            while left:
                left = left[os.write(self._fd, left):]
            os.fsync(self._fd)
            self._bytes += len(line)
        except OSError:
            try:
                os.ftruncate(self._fd, self._bytes)
            except OSError:
                pass  # the next start says that the line is damaged
            raise


class _Asked(FastAPIAdapter):
    """Always asked about `route` and GET, however the request spelled it: nothing gets past the paywall by its spelling."""

    def __init__(self, request: Request, route: str, header: str | None) -> None:
        super().__init__(request)
        self._route, self._header = route, header

    def get_header(self, name: str) -> str | None:
        return self._header if name.lower() in ("payment-signature", "x-payment") else super().get_header(name)

    def get_method(self) -> str:
        return "GET"

    def get_path(self) -> str:
        return self._route

    def get_url(self) -> str:
        return f"{self._request.url.scheme}://{self._request.url.netloc}{self._route}"


def sell(app: FastAPI, route: str, config: dict[str, Any], server: x402ResourceServer, record: Payments,
         produce: Callable[[Request], Awaitable[Any]], *, origin: str | None = "*", look_up: LookUp | None = None,
         settle_calls: Callable[[str], int] | None = None) -> None:
    """Sells GET `route` at `config`'s price. `produce(request)` makes the JSON answer BEFORE the settlement: one that raises
    charges nobody. `origin`: which pages in a browser may read the payment headers; None for none. `look_up`: finds a payment's
    transfer."""
    till = x402HTTPResourceServer(server, {f"GET {route}": config})
    ready = asyncio.Lock()
    state = {"ready": False}

    async def paywall(request: Request, header: str | None) -> Any:
        async with ready:
            if not state["ready"]:
                await asyncio.to_thread(till.initialize)
                state["ready"] = True
        asked = HTTPRequestContext(adapter=_Asked(request, route, header), path=route, method="GET", payment_header=header)
        return await till.process_http_request(asked)

    def common(response: Response) -> Response:
        response.headers["Cache-Control"] = "private, no-store"  # after the SDK's own: no shared cache may keep an answer
        response.headers["Vary"] = "PAYMENT-SIGNATURE"
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Expose-Headers"] = "PAYMENT-REQUIRED, PAYMENT-RESPONSE"
        return response

    def from_sdk(said: Any) -> Response:
        body = said.body if said.is_html else json.dumps(said.body if said.body is not None else {})
        kind = "text/html" if said.is_html else "application/json"
        return Response(body, said.status, {k: v for k, v in said.headers.items() if k.lower() != "content-type"}, kind)

    def refuse(status: int, error: str, p: Payment, headers: dict[str, str] | None = None) -> Response:
        """Names the payment and makes no new offer: a buyer who followed one would pay twice."""
        named = {"transaction": p["transaction"]} if p.get("transaction") else {}
        return JSONResponse({"error": error, "payment": p["ref"], **named}, status, {"Retry-After": "2", **(headers or {})})

    def save(p: Payment) -> None:
        """After the settlement the buyer has paid: a disk that fails now is the shop's trouble, and the answer goes out."""
        try:
            record.write(p)
        except Exception:
            log.exception("payment record, NOT WRITTEN: %s", p["ref"])

    def deliver(p: Payment) -> Response:
        return Response(p["body"], 200, p["headers"], "application/json")

    async def handle(request: Request) -> Response:
        # The same payment header twice in one request: which one counts is anybody's guess, so neither does.
        if any(len(request.headers.getlist(name)) > 1 for name in ("payment-signature", "x-payment")):
            return JSONResponse({"error": "the payment header came more than once"}, 400)
        # A HEAD has no content to deliver, so its payment is not looked at.
        sent = request.headers.get("payment-signature") or request.headers.get("x-payment")
        header = None if request.method == "HEAD" else sent
        read = _read_payment(header) if header else None
        if read is None:
            said = await paywall(request, header)
            unknown = JSONResponse({"error": "unsupported payment"}, 400)
            return from_sdk(said.response) if said.type == "payment-error" else unknown
        payload, fresh = read
        url = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        p = record.known.get(fresh["key"])
        if p:
            if p["digest"] != fresh["digest"]:
                return refuse(409, "another payment used this nonce", p)
            if p["url"] != url:
                return refuse(409, "this payment was made for another address", p)
            if p["state"] == "settling":
                await p["done"].wait()
            if p["state"] == "settled":
                return deliver(p)
            # Several copies waited: the first of them asks again, the others are told to come back.
            if p["state"] != "unsure" or record.known.get(p["key"]) is not p:
                return refuse(409, "this payment is not final; send the same one again", p)
        else:
            p = {**fresh, "url": url}
        # Reserved before anything is awaited: of many copies one goes on.
        p["state"], p["done"] = "settling", asyncio.Event()
        record.known[p["key"]] = p
        try:
            return await settle(request, header, payload, p)
        except Exception:
            log.exception("payment %s", p["ref"])
            paid = "the payment is not final; send the same one again" if p.get("asked") else "nothing was charged"
            return JSONResponse({"error": f"the request could not be handled; {paid}", "payment": p["ref"]}, 503)
        finally:
            if p["state"] == "settling":
                if p.get("asked"):
                    p["state"] = "unsure"
                else:  # /settle was never asked, or said a clear no: the payment is free again
                    p["state"] = "free"
                    record.known.pop(p["key"], None)
                    if p.get("requirements"):
                        save(p)
            p["done"].set()

    async def settle(request: Request, header: str | None, payload: Any, p: Payment) -> Response:
        if not p.get("asked"):
            said = await paywall(request, header)
            if said.type == "payment-error":
                return from_sdk(said.response)
            if said.type != "payment-verified":
                return JSONResponse({"error": "unsupported payment"}, 400)
            p["body"] = json.dumps(await produce(request))
            p["requirements"] = said.payment_requirements.model_dump(by_alias=True, mode="json")
            p["extensions"] = said.declared_extensions
            record.write(p, room=True)  # before /settle: if this fails, nobody is asked and nobody is charged
        again, p["asked"] = bool(p.get("asked")), True
        # "Every word about this payment so far was no money" stands in the payment's own line of the file, so that a shop
        # that starts anew doesn't send a buyer who was never charged to the seller's desk. Before the next call leaves, the
        # file says that one is on its way: a shop that falls over during it comes back with a call that has no answer, and
        # then no offer may go out.
        only_no_money = again and p.get("no_money") is True
        if only_no_money:
            record.write({**p, "no_money": False})
            p["no_money"] = False
        r = p["requirements"]
        terms = PaymentRequirements.model_validate(r)
        before = settle_calls(p["key"]) if settle_calls else 0
        s = await till.process_settlement(payload, terms, declared_extensions=p.get("extensions"))
        # How many calls of /settle left for THIS request: one, or two when the first answer was "pending". None: not counted.
        made = settle_calls(p["key"]) - before if settle_calls else None
        # Every word about this payment so far was "no money", each the one answer of one call, and this one is again: as on a
        # first try.
        # Any other word, or more than one call, and the offers have ended for this payment: the file said so before the
        # call left.
        no_money_again = bool(only_no_money and made == 1 and NOBODY_CHARGED.fullmatch(s.error_reason or "")
                              and not p.get("seen"))

        async def let_go(words: str, forget: bool = True) -> Response:
            if forget:
                p["asked"], p["open"] = False, False  # the finally of handle() writes it as free
            offer = await paywall(request, None)
            headers = {k: v for k, v in offer.response.headers.items() if k.lower() != "content-type"}
            return JSONResponse({"error": words, "payment": p["ref"]}, 402, headers)
        if s.network == r["network"] and re.fullmatch(r"0x[0-9a-fA-F]{64}", s.transaction or ""):
            p["transaction"] = s.transaction
        if s.success and s.transaction and s.transaction == p.get("transaction"):  # a yes that names no transaction is none
            p.update(headers=s.headers, state="settled")
            save(p)
            return deliver(p)
        # An earlier try of ours stayed open. "Duplicate" or "nonce used" says that this payment was seen, not that it was
        # settled, and no other word says that it wasn't: only the transfer does.
        payer = p["key"].split(":")[0]
        if p.get("open") and not no_money_again:
            found = None
            try:
                if look_up:
                    found = await look_up(network=r["network"], asset=r["asset"], pay_to=r["payTo"], amount=r["amount"],
                                          payer=payer, nonce=p["ref"], valid_after=p.get("valid_after"),
                                          valid_before=p.get("valid_before"))
            except Exception:
                log.exception("payment record, could not look it up: %s", p["ref"])
            if found == "never":  # the chain says that nobody was charged and nobody can be: let go, with an offer
                return await let_go("that payment is over: its time has passed on the chain, and nobody was charged")
            if not found:
                return refuse(409, "this payment is not confirmed; ask us about it", p)
            receipt = SettleResponse(success=True, transaction=found, network=r["network"], payer=payer)
            p.update(transaction=found, headers={"PAYMENT-RESPONSE": encode_payment_response_header(receipt)}, state="settled")
            save(p)
            return deliver(p)
        # The SDK gives a lost answer as a failure with the error's text, so any other word leaves this try open. "Seen
        # before" on our first try means somebody else's.
        # With two calls in this one request the first said "pending": then "seen before" is the second word about our OWN call.
        if not again and SEEN_BEFORE.search(s.error_reason or "") and made != 2:
            p["seen"] = True
            save(p)  # on the disk as well: a restart must not take it for a try of our own
        if not again and made == 2 and look_up:  # our own try, moved or not: the transfer says which
            p["open"] = True
            found = None
            try:
                found = await look_up(network=r["network"], asset=r["asset"], pay_to=r["payTo"], amount=r["amount"],
                                      payer=payer, nonce=p["ref"])
            except Exception:
                log.exception("payment record, could not look it up: %s", p["ref"])
            if found and found != "never":
                receipt = SettleResponse(success=True, transaction=found, network=r["network"], payer=payer)
                p.update(transaction=found, state="settled",
                         headers={"PAYMENT-RESPONSE": encode_payment_response_header(receipt)})
                save(p)
                return deliver(p)
        if p.get("seen"):
            return refuse(409, "this payment was seen before it came here", p)
        p["open"] = True
        # The payment stays open whatever the reason: an SDK may ask a second time when the first answer was "pending" and tell
        # only the second, and an empty purse can be the first try's work.
        # FREED, and offered anew, only when three things hold: this shop never asked /settle for the payment before; its own
        # count says ONE call left for it, so the answer is the first and only word; and the reason says nobody was charged.
        if (not again or no_money_again) and made == 1 and NOBODY_CHARGED.fullmatch(s.error_reason or "") and not p.get("seen"):
            p["no_money"] = True
            save(p)  # in the file with this answer: after a restart the same payment gets the same answer
            # The buyer gets an offer. The record KEEPS this payment as a try of its own: if the same one comes again it is
            # asked and looked up as any open one, and a transfer that turns up after all is served.
            return await let_go(f"{s.error_reason}: nobody was charged; sign a new payment when you can pay", forget=False)
        # Any other word: from now on only the transfer says whether this payment was made. The answer is the record's own,
        # never the SDK's bare one: it names the payment and says what to do, also when the last word was "no money" after a
        # first call that may have moved it.
        plain = re.fullmatch(r"[a-z0-9_]{1,80}", s.error_reason or "")
        word = s.error_reason if plain else "no_answer"  # a word, never the text
        said_no = SettleResponse(success=False, error_reason=word, transaction=p.get("transaction") or "", network=r["network"])
        return refuse(402, "this payment is not final; send the same one again", p,
                      {"PAYMENT-RESPONSE": encode_payment_response_header(said_no)})

    async def serve(request: Request) -> Response:
        try:
            return common(await handle(request))
        except Exception:
            log.exception("x402")
            return common(JSONResponse({"error": "the request could not be handled; nothing was charged"}, 503))

    async def preflight() -> Response:
        response = common(Response(status_code=204))
        response.headers.update({"Access-Control-Allow-Methods": "GET, HEAD, OPTIONS", "Access-Control-Max-Age": "600",
                                 "Access-Control-Allow-Headers": "PAYMENT-SIGNATURE, Content-Type"})
        return response

    app.add_api_route(route, serve, methods=["GET", "HEAD"], response_model=None)
    if origin:
        app.add_api_route(route, preflight, methods=["OPTIONS"], response_model=None, include_in_schema=False)
