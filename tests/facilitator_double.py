"""XC-457: a small sound facilitator over HTTP, and the same one with one rule missing. FAULT names the rule, PORT the
port; its chain is X402_RPC_URL. POST_LOG names a file that gets a line for every POST."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import eip712
from x402conf.chain_double import CHAIN_ID, NETWORK, TOKEN, TOKEN_DOMAIN, TRANSFER_TOPIC, TRANSFERS

FAULT = os.environ.get("FAULT", "")
HEAD = next(k for k, form in TRANSFERS.items() if form == "vrs")
accepted_before: set[str] = set()
first_asked: dict[str, str] = {}   # binds_at_verify: the offer a payment was first asked about, kept whoever asked
locked: dict[tuple[str, str], str] = {}   # nonce_first
looks = [0]
sends = [0]
one_at_a_time = threading.Lock()
MOST = 1 << 20   # of one body, in bytes
told: dict[str, str] = {}
by_nonce: dict[str, list[str]] = {}   # every transaction sent with that nonce


def rpc(method: str, *params: Any) -> Any:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    q = urllib.request.Request(os.environ["X402_RPC_URL"], body, {"content-type": "application/json"})
    with urllib.request.urlopen(q, timeout=10) as r:
        d = json.load(r)
    if "error" in d:
        raise RuntimeError(d["error"]["message"])
    return d["result"]


def word(x: str | int) -> str:
    return format(int(x, 16) if isinstance(x, str) else x, "064x")


def rlp(raw: bytes) -> bytes:
    size = len(raw).to_bytes((len(raw).bit_length() + 7) // 8, "big")
    return bytes([0x80 + len(raw)]) + raw if len(raw) < 56 else bytes([0xB7 + len(size)]) + size + raw


def refusal(p: Any, offer: Any) -> str | None:
    """None for a sound payment, otherwise the reason."""
    try:
        a, signature = p["payload"]["authorization"], p["payload"]["signature"]
        payer, value, nonce = a["from"], a["value"], a["nonce"]
        if FAULT == "breaks_on_a_member" and "paymentRequirements" in p:
            raise SystemError("a member it doesn't know")
        if FAULT == "payers_terms":   # the first requirements in the text are the ones it reads, whoever wrote them
            offer = p.get("paymentRequirements", offer)
        if FAULT == "nonce_first" and locked.setdefault((payer, nonce), signature) != signature:   # unread yet
            return "duplicate_settlement"
        if FAULT == "chain_first":   # it reads the purse before it looks at the offer
            rpc("eth_call", {"to": TOKEN, "data": "0x70a08231" + word(payer)}, "latest")
        if FAULT == "number_too":   # it takes an amount that is a JSON number for one that is a string
            offer = {**offer, "amount": str(offer["amount"])}
        if FAULT == "binding" and signature in accepted_before:
            return None
        if FAULT == "loose_number":
            value = str(int(float(value)))
        if offer["network"] != NETWORK and FAULT != "network":
            return "invalid_network"
        if offer["asset"].lower() != TOKEN.lower() and FAULT != "token":
            return "invalid_payment_requirements"
        if not re.fullmatch(r"[1-9][0-9]*", value) or not isinstance(signature, str):
            return "invalid_payload"
        if value != offer["amount"] and FAULT != "amount":
            return "invalid_exact_evm_payload_authorization_value"
        if a["to"].lower() != offer["payTo"].lower() and FAULT != "recipient":
            return "invalid_exact_evm_payload_recipient_mismatch"
        domain = dict(TOKEN_DOMAIN, chainId=CHAIN_ID, verifyingContract=TOKEN)
        signers = {eip712.recover(eip712.transfer_digest(domain, {**a, "value": value}), signature)}
        if FAULT == "domain":
            domain.pop("chainId")
            signers.add(eip712.recover(eip712.transfer_digest(domain, {**a, "value": value}), signature))
        if payer.lower() not in {str(s).lower() for s in signers} and FAULT != "signer":
            return "invalid_exact_evm_payload_signature"
        now, after, before = int(time.time()), int(a["validAfter"]), int(a["validBefore"])
        if FAULT != "window" and not after < now < before:   # the contract refuses it too, once the payment is sent
            return "invalid_exact_evm_payload_authorization_valid_" + ("before" if now >= before else "after")
        if FAULT == "short_window" and before > now + 45:
            return "invalid_payload"
        ask = {"to": TOKEN, "data": "0x70a08231" + word(payer)}
        # leaves_the_purse is SOUND: it never asks for the balance, and /settle hears of it from the chain
        if FAULT != "leaves_the_purse" and int(rpc("eth_call", ask, "latest"), 16) < int(value) and FAULT != "empty_is_fine":
            return "insufficient_funds"
        used = "0x" + eip712.keccak256(b"authorizationState(address,bytes32)").hex()[:8] + word(payer) + word(nonce)
        if int(rpc("eth_call", {"to": TOKEN, "data": used}, "latest"), 16) and FAULT != "duplicate":
            return "invalid_payload" if FAULT == "vague" else "duplicate_settlement"   # vague: a refusal that says nothing
        accepted_before.add(signature)
        this = json.dumps(offer, sort_keys=True)
        if FAULT == "binds_at_verify" and first_asked.setdefault(signature, this) != this:
            return "invalid_payment_requirements"
        return None
    except (KeyError, TypeError, ValueError, AttributeError):
        return "invalid_payload"


# On a chain that is late: each says settlement_pending after a second and is asked again. "pending" does it right.
PENDING = frozenset({"pending", "pending_names_nothing", "pending_sends_again", "pending_for_ever", "failed_is_pending",
                     "failed_is_paid", "gives_up", "breaks_when_late", "looks_late", "higher_fee"})
# looks_late: when a block was there first. It is told 0.6 seconds later, as by a service that looks now and then
saw: dict[str, float] = {}
pending: dict[str, str] = {}   # a payment that is under way, and its transaction


def send(p: Any) -> str:
    a, s = p["payload"]["authorization"], bytes.fromhex(p["payload"]["signature"][2:])
    data = HEAD + word(a["from"]) + word(a["to"]) + "".join(word(int(a[k])) for k in ("value", "validAfter", "validBefore")) \
        + a["nonce"][2:] + word(s[64]) + s[:64].hex()
    with one_at_a_time:   # each transaction of the service has a number of its own, as on a real chain
        sends[0] += 1
        number = sends[0].to_bytes(2, "big").lstrip(b"\0")
    fields = b"".join(map(rlp, (number, b"\x01", b"\x01", bytes.fromhex(TOKEN[2:]), b"", bytes.fromhex(data), b"", b"", b"")))
    size = len(fields).to_bytes(2, "big")
    return str(rpc("eth_sendRawTransaction", "0x" + (b"\xf9" + size + fields).hex()))


def in_a_block(tx: str) -> bool | None:
    """True: it went through. False: it failed there. None: it is in no block after ten seconds."""
    for _ in range(20 if FAULT in PENDING else 400 if FAULT == "waits_long" else 200):
        receipt = rpc("eth_getTransactionReceipt", tx)
        if receipt and int(receipt["status"], 16) != 1:
            return FAULT == "any_receipt"   # in a block, and nobody reads how
        if receipt:   # good_status: a transaction that went through is a payment, whether money moved in it or not
            if FAULT == "breaks_without_a_transfer" and not receipt["logs"]:
                raise SystemError("no log")
            return FAULT == "good_status" or any(x["address"].lower() == TOKEN.lower() and x["topics"][0] == TRANSFER_TOPIC
                                                 for x in receipt["logs"])
        time.sleep(0.05)
    return None


def verify(p: Any, offer: Any) -> dict[str, Any]:
    if FAULT in ("elsewhere", "takes_all"):   # it asks a chain of its own, or none
        return {"isValid": True}
    why = "insufficient_funds" if FAULT in ("refuses_all", "empty_purse") else refusal(p, offer)
    if why is None and FAULT == "commits":
        send(p)
    return {"isValid": why is None, **({"invalidReason": why} if why else {})}


def late(key: str, out: dict[str, Any]) -> dict[str, Any]:
    """The same payment again: what became of the transaction that was under way."""
    receipt = None if FAULT == "pending_for_ever" else rpc("eth_getTransactionReceipt", out["transaction"])
    if receipt is None or (FAULT == "looks_late" and time.monotonic() - saw.setdefault(key, time.monotonic()) < 0.6):
        return {**out, "errorReason": "settlement_pending"}
    if int(receipt["status"], 16) == 1:
        if key in told:
            return {**out, "errorReason": "duplicate_settlement"}
        told[key] = out["transaction"]
        return {**out, "success": True}
    if FAULT == "failed_is_paid":
        return {**out, "success": True}
    return {**out, "errorReason": "settlement_pending" if FAULT == "failed_is_pending" else "invalid_transaction_state"}


began: set[str] = set()
ended: set[str] = set()


def settle(p: Any, offer: Any) -> dict[str, Any]:
    if FAULT != "shares_its_answer":
        return settle_one(p, offer)
    # it sends a payment once, and gives the answer of that to everybody who brings the same payment for the same offer
    key = json.dumps([p, offer], sort_keys=True)
    with one_at_a_time:
        first = key not in began
        began.add(key)
    if first:
        try:
            return settle_one(p, offer)
        finally:
            ended.add(key)
    until = time.monotonic() + 20
    while key not in ended and time.monotonic() < until:
        time.sleep(0.02)
    if key in told:
        return {"success": True, "transaction": told[key], "network": NETWORK}
    return settle_one(p, offer)


def settle_one(p: Any, offer: Any) -> dict[str, Any]:
    out = {"success": False, "transaction": "", "network": NETWORK}
    if FAULT == "settle_ignores_offer":   # /verify is sound; /settle reads neither the offer's asset nor its network
        offer = {**offer, "asset": TOKEN, "network": NETWORK}
    key = json.dumps([p, offer], sort_keys=True)   # the answer again is for the same payment and the same offer
    if FAULT == "tells_again" and key in told:
        return {**out, "success": True, "transaction": told[key]}
    if key in pending and FAULT != "pending_sends_again":
        return late(key, {**out, "transaction": pending[key]})
    why = refusal(p, offer)
    if why is None:
        if FAULT == "lies":   # it checks everything, and pays nobody
            return {**out, "success": True, "transaction": "0x" + os.urandom(32).hex()}
        try:
            tx = send(p)
            by_nonce.setdefault(p["payload"]["authorization"]["nonce"], []).append(tx)
            went = True if FAULT == "early" else in_a_block(tx)   # early: sent, and in no block yet
            if went is None:
                pending[key] = tx
                if FAULT == "higher_fee":   # it is stuck: sent again, of which one alone can go through
                    send(p)
                if FAULT == "breaks_when_late":
                    raise SystemError("late")
                named = {**out, "transaction": "" if FAULT == "pending_names_nothing" else tx}
                return {**named, "errorReason": "transaction_failed" if FAULT == "gives_up" else "settlement_pending"}
            if not went and FAULT == "looks_up_the_nonce":   # it failed; whatever used the nonce is taken for it
                a = p["payload"]["authorization"]
                state = "0x" + eip712.keccak256(b"authorizationState(address,bytes32)").hex()[:8]
                used = state + word(a["from"]) + word(a["nonce"])
                if int(rpc("eth_call", {"to": TOKEN, "data": used}, "latest"), 16):
                    return {**out, "success": True, "transaction": next(t for t in by_nonce[a["nonce"]] if in_a_block(t))}
            if not went and FAULT == "breaks_when_it_failed":   # its transfer failed in the block, and it falls over
                raise SystemError("failed")
            if not went:
                why = "settlement_pending" if went is None else "invalid_transaction_state"
                return {**out, "transaction": tx, "errorReason": why}
            told[key] = tx
            if FAULT == "one_receipt":   # every payment settles, and each answer names the first one's transaction
                return {**out, "success": True, "transaction": next(iter(told.values()))}
            return {**out, "success": True, "transaction": told[key]}
        except RuntimeError as e:
            if FAULT == "duplicate" and "used" in str(e):
                return {**out, "success": True, "transaction": "0x" + os.urandom(32).hex()}
            why = "unexpected_settle_error"
    return {**out, "errorReason": why}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def no_answer(self, what: str) -> None:
        """What is no refusal and no yes: a status with an empty body, a cut connection, or silence."""
        self.close_connection = True
        if what == "silence":
            time.sleep(60)
        elif what != "nothing":
            self.send_response(int(what))
            self.send_header("content-length", "0")
            self.end_headers()

    def say(self, status: int, body: Any, kind: str = "application/json") -> None:
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if FAULT.startswith("everything_"):
            return self.no_answer(FAULT.removeprefix("everything_"))
        if FAULT == "supported_down":
            return self.say(500, {"error": "no"})
        # XC-476: two SOUND services that are up from first to last: one lets /supported be asked a few times and then wants a
        # slower pace; one answers every third look with 503, as a busy balancer does
        looks[0] += 1
        if FAULT == "paces_the_look" and looks[0] > 4:
            return self.say(429, {"error": "slower"})
        if FAULT == "busy_look" and looks[0] > 4 and looks[0] % 3 == 0:
            return self.say(503, {"error": "busy"})
        network = "eip155:8453" if FAULT == "main_only" else NETWORK
        # an entry that is none; version 1's name of a network; Solana without the fee payer its scheme asks for
        solana = {"x402Version": 2, "scheme": "exact"}
        wrong = [{}, {**solana, "network": "solana-devnet"}, {**solana, "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"}]
        kinds = [{"x402Version": 2, "scheme": "exact", "network": network}, *(wrong if FAULT == "bad_kinds" else [])]
        self.say(200, {"kinds": kinds, "extensions": [],
                       "signers": {"eip155:*": ["0x" + "11" * 20]}})

    def do_POST(self) -> None:  # noqa: N802
        if os.environ.get("POST_LOG"):
            with open(os.environ["POST_LOG"], "a", encoding="utf-8") as f:
                f.write(self.path + "\n")
        want = int(self.headers["content-length"])
        if want > MOST and FAULT in ("drains_then_413", "swallows"):   # the first is SOUND: it keeps nothing of what it reads
            while want > 0:
                want -= len(self.rfile.read(min(want, MOST)))
            if FAULT == "drains_then_413":
                return self.say(413, {"error": "too large"})
            time.sleep(60)
            return
        if want > MOST and FAULT != "any_size":
            self.close_connection = True
            return self.say(413, {"error": "too large"})
        raw = self.rfile.read(want)
        if len(raw) < want:   # the caller hung up in the middle of its body: nothing is owed to it
            if FAULT == "ends_on_cut":
                os._exit(1)
            return
        if FAULT.startswith(("everything_", "payments_")):   # payments_: /supported is sound
            return self.no_answer(FAULT.split("_", 1)[1])
        try:
            q = json.loads(raw)
        except ValueError as e:
            if FAULT == "shows_trace":
                where = "/srv/pay/node_modules/body-parser/lib/types/json.js"
                return self.say(400, f"<pre>SyntaxError: {e}<br> &nbsp; &nbsp;at parse ({where}:92:19)</pre>", "text/html")
            if FAULT == "hangs_up":   # it cuts the connection on what isn't JSON, and goes on serving
                self.close_connection = True
                return
            return self.say(400, {"error": "invalid_json"})
        if not isinstance(q, dict) or "paymentRequirements" not in q:
            return self.say(400, {"error": "invalid_request"})
        # XC-476: four services that each end on ONE body, and refuse every other one as they should
        p = q.get("paymentPayload") if isinstance(q, dict) else None
        inner = p.get("payload") if isinstance(p, dict) else None
        if ((FAULT == "ends_on_null" and p is None) or (FAULT == "ends_on_empty_payload" and inner == {})
                or (FAULT == "ends_on_empty_authorization" and isinstance(inner, dict) and inner.get("authorization") == {})):
            os._exit(1)
        if FAULT in ("wants_key", "wants_pace"):
            return self.say(401 if FAULT == "wants_key" else 429, {"error": "no"})
        out = (settle if self.path == "/settle" else verify)(p, q["paymentRequirements"])
        if FAULT == "mute":   # it refuses what it should, and never says why
            out = {k: v for k, v in out.items() if k not in ("invalidReason", "errorReason")}
        if not out.get("isValid", out.get("success")):
            if FAULT.startswith("refuses_with_"):   # each yes is sound; where a refusal belongs comes no plain answer
                return self.no_answer(FAULT.removeprefix("refuses_with_"))
            # its whole answer to a payment that has a form: SOUND with a 4xx, no refusal with a 5xx. A malformed one gets 200
            if FAULT.startswith("says_no_") and isinstance(inner, dict) and inner.get("authorization"):
                return self.say(int(FAULT.removeprefix("says_no_")), out)
            if FAULT == "error":
                return self.say(500, {"error": "no"})
            if FAULT == "html":
                return self.say(200, "<html>no</html>", "text/html")
            if FAULT == "dies":
                os._exit(1)
            if FAULT == "unknown_call":
                try:
                    rpc("eth_madeUpCall")
                except RuntimeError:
                    pass
        self.say(200, out)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
