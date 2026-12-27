"""A payment service on Solana devnet for the tests of `x402conf facilitator`: sound, or with ONE fault that FAULT names.
It reads its chain at X402_RPC_URL, pays the fees with a key made at its start, and asks nothing else."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import svm
from x402conf.svm_double import NETWORK, wire_of

FAULT, RPC = os.environ.get("FAULT", ""), os.environ.get("X402_RPC_URL", "")
SEED = svm.throwaway_key()
FEE_PAYER = svm.b58encode(svm.public(SEED))
settled: dict[str, str] = {}
good: dict[str, str] = {}      # the ones that went through, for the service that gives its answer again
pending: dict[str, str] = {}
offers: dict[str, Any] = {}    # what each was settled for
over: set[str] = set()          # the ones that are in a block, whatever became of them there
one_at_a_time = threading.Lock()


class Broken(Exception):
    """The chain said no to the question itself."""


def rpc(method: str, *params: Any) -> Any:
    raw = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    with urllib.request.urlopen(urllib.request.Request(RPC, raw, {"content-type": "application/json"}), timeout=10) as r:
        said = json.loads(r.read())
    if "error" in said:
        raise Broken(said["error"]["message"])
    return said["result"]


def refusal(p: Any, offer: Any) -> str | None:
    if not isinstance(p, dict) or not isinstance(offer, dict) or p.get("x402Version") != 2:
        return "invalid_payload"
    if offer.get("scheme") != "exact" or offer.get("network") != NETWORK or p["accepted"].get("network") != NETWORK:
        return "invalid_network"
    price = offer.get("amount")
    if not isinstance(price, str) or not price.isdigit():
        return "invalid_payment_requirements"
    try:
        w = wire_of(p["payload"]["transaction"])
    except (KeyError, TypeError, ValueError, IndexError):
        return "invalid_payload"
    if w.keys[0] != FEE_PAYER or (w.signers > 2 and FAULT != "more_signers"):
        return "invalid_exact_svm_payload_signers"
    signed = all(svm.verify(svm.b58decode(k).rjust(32, b"\0"), w.message, s)
                 for k, s in list(zip(w.keys, w.signatures, strict=False))[1:w.signers])
    if not signed and FAULT != "signer":
        return "invalid_exact_svm_payload_signature"
    if FAULT != "fee_payer" and any(FEE_PAYER in accounts for _, accounts, _ in w.instructions):
        return "invalid_exact_svm_payload_transaction_fee_payer_transferring_funds"
    # any_instruction looks at the token program, the accounts and the amount, and not at what the instruction does
    moves = [(a, struct.unpack("<QB", d[1:10])[0]) for q, a, d in w.instructions
             if q == svm.TOKEN_PROGRAM and (d[:1] == b"\x0c" or FAULT == "any_instruction")]
    known = (svm.TOKEN_PROGRAM, svm.BUDGET_PROGRAM, svm.MEMO_PROGRAM)
    if FAULT != "fee_payer" and any(q not in known for q, _, _ in w.instructions):
        return "invalid_exact_svm_payload_unknown_instruction"
    if FAULT == "no_transfer" and not moves:
        return None
    if not moves or (len(moves) > 1 and FAULT != "two_transfers"):
        return "invalid_exact_svm_payload_transaction_instructions_length"
    (source, mint, dest, _), amount = moves[0]
    if mint != offer["asset"] and FAULT != "token":
        return "invalid_exact_svm_payload_mint_mismatch"
    if dest != svm.token_account(offer["payTo"], mint) and FAULT != "recipient":
        return "invalid_exact_svm_payload_recipient_mismatch"
    if amount != int(price) and FAULT != "amount" and not (FAULT == "two_transfers" and amount * len(moves) >= int(price)):
        return "invalid_exact_svm_payload_amount_mismatch"
    if FAULT == "leaves_the_purse":   # SOUND: the token and the account are there; /settle hears of an empty purse
        there = [rpc("getAccountInfo", x, {"encoding": "base64"})["value"] for x in (mint, source)]
        return None if all(there) else "invalid_exact_svm_payload_mint_mismatch"
    said = rpc("simulateTransaction", p["payload"]["transaction"], {"encoding": "base64", "sigVerify": False})
    empty = said["value"]["err"] == {"InstructionError": [2, {"Custom": 1}]}
    if said["value"]["err"] and FAULT not in ("signer", "token") and not (empty and FAULT == "empty_is_fine"):
        return "invalid_exact_svm_payload_transaction_simulation_failed"
    return None


def landed(tx: str) -> bool | None:
    status = rpc("getSignatureStatuses", [tx])["value"][0]
    return None if status is None else status["err"] is None


def settle(p: Any, offer: Any) -> dict[str, Any]:
    out = {"success": False, "transaction": "", "network": NETWORK}
    try:
        name = hashlib.sha256(wire_of(p["payload"]["transaction"]).message).hexdigest()
    except (KeyError, TypeError, ValueError, IndexError):
        return {**out, "errorReason": "invalid_payload"}
    with one_at_a_time:
        waits_for = FAULT == "shares_its_answer" and name in settled and offers.get(name) == offer
    until = time.monotonic() + 20
    # shares_its_answer: a copy waits for the one that was sent, and says what became of it
    while waits_for and name not in over and time.monotonic() < until:
        time.sleep(0.02)
    with one_at_a_time:
        if waits_for and name in good:
            return {**out, "success": True, "transaction": good[name]}
        if name in settled and (FAULT != "tells_again" or name not in good):
            return {**out, "errorReason": "duplicate_settlement"}
        if name in pending:
            tx, well = pending[name], landed(pending[name])
            if well is None or FAULT == "pending_for_ever":
                return {**out, "transaction": tx, "errorReason": "settlement_pending"}
            settled[name] = tx
            return {**out, "transaction": tx, **({"success": True} if well or FAULT == "failed_is_paid"
                                                else {"errorReason": "invalid_transaction_state"})}
        why = refusal(p, offer)
        if name in good and why in (None, "invalid_exact_svm_payload_transaction_simulation_failed"):
            return {**out, "success": True, "transaction": good[name]}   # the same payment, the same offer: its one answer
        if why:
            return {**out, "errorReason": why}
        settled[name], offers[name] = "", offer
    w = wire_of(p["payload"]["transaction"])
    whole = svm.short(w.signers) + svm.sign(SEED, w.message) + b"".join(w.signatures[1:]) + w.message
    try:
        tx = rpc("sendTransaction", base64.b64encode(whole).decode(), {"encoding": "base64", "skipPreflight": True})
    except Broken:
        settled.pop(name, None)
        return {**out, "errorReason": "invalid_exact_svm_transaction_failed"}
    settled[name] = tx
    if FAULT == "early":
        return {**out, "success": True, "transaction": tx}
    until = time.monotonic() + (1 if FAULT in ("pending", "pending_for_ever", "failed_is_paid", "names_nothing") else 20)
    while (well := landed(tx)) is None and time.monotonic() < until:
        time.sleep(0.05)
    if well is None:
        settled.pop(name)
        pending[name] = tx
        return {**out, "transaction": "" if FAULT == "names_nothing" else tx, "errorReason": "settlement_pending"}
    if well:
        good[name] = tx
    over.add(name)
    return {**out, "transaction": tx, **({"success": True} if well else {"errorReason": "invalid_transaction_state"})}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def say(self, status: int, body: Any) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        extra = {} if FAULT == "no_fee_payer" else {"extra": {"feePayer": FEE_PAYER}}
        self.say(200, {"kinds": [{"x402Version": 2, "scheme": "exact", "network": NETWORK, **extra}], "extensions": [],
                       "signers": {"solana:*": [FEE_PAYER]}})

    def do_POST(self) -> None:  # noqa: N802
        size = int(self.headers.get("content-length") or 0)
        if size > 1 << 20:
            self.close_connection = True
            return self.say(413, {"error": "too large"})
        raw = self.rfile.read(size)
        if len(raw) < size:
            return
        try:
            q = json.loads(raw)
            p, offer = q["paymentPayload"], q["paymentRequirements"]
            if self.path == "/settle":
                return self.say(200, settle(p, offer))
            why = refusal(p, offer)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.say(400, {"error": "invalid_request"})
        self.say(200, {"isValid": why is None, **({"invalidReason": why} if why else {})})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
