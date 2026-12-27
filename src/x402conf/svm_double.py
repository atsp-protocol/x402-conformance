"""A stand-in for Solana devnet, for a payment service that is checked on its owner's machine: chain_double.py's sister.

A small JSON-RPC server on loopback that says it is devnet, that the run's payers hold test USDC, and that a transaction sent
to it went through. It does what a node and the token program do: the signatures, the blockhash, the balance, and one
transaction once, under one signature: sent again it is the same transaction and moves nothing. hold() and release() are the
EVM stand-in's: while the chain is late a signature has no status, and what waited lands in its order.

It holds nothing, signs nothing and reaches nothing."""

from __future__ import annotations

import base64
import hashlib
import struct
import time
from typing import Any

from . import svm
from .chain_double import PURSE, ChainDouble, Known, Revert, Unknown

NETWORK = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
TOKEN = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"   # USDC on devnet
ABOUT_A_PAYMENT = frozenset({"simulateTransaction", "sendTransaction", "getTokenAccountBalance"})


class Wire:
    """A transaction read from its bytes: who has to sign, what it moves."""

    def __init__(self, raw: bytes) -> None:
        self.at, self.raw = 0, raw
        self.signatures = [self.take(64) for _ in range(self.short())]
        self.message = raw[self.at:]
        version = raw[self.at]
        if version & 0x80:
            if version != 0x80:
                raise ValueError("a version this stand-in doesn't read")
            self.at += 1
        self.signers, self.read_signers, self.read_only = self.take(3)
        self.keys = [svm.b58encode(self.take(32)) for _ in range(self.short())]
        self.blockhash = svm.b58encode(self.take(32))
        self.instructions = []
        for _ in range(self.short()):
            program = self.keys[self.take(1)[0]]
            accounts = [self.keys[i] for i in self.take(self.short())]
            self.instructions.append((program, accounts, self.take(self.short())))
        if version & 0x80 and self.short():
            raise ValueError("address lookup tables, which this stand-in doesn't have")
        if self.at != len(raw) or len(self.signatures) != self.signers:
            raise ValueError("bytes too many or too few")

    def take(self, n: int) -> bytes:
        self.at += n
        if self.at > len(self.raw):
            raise ValueError("the transaction is cut short")
        return self.raw[self.at - n:self.at]

    def short(self) -> int:
        n = shift = 0
        while True:
            b = self.take(1)[0]
            n |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                return n

    def signed(self) -> bool:
        """Every signature it needs is there and holds, the fee payer's too."""
        return all(svm.verify(svm.b58decode(k).rjust(32, b"\0"), self.message, s)
                   for k, s in zip(self.keys, self.signatures, strict=False))


def wire_of(text: Any) -> Wire:
    return Wire(base64.b64decode(str(text), validate=True))


def mark(payload: Any) -> str:
    """The name of a payment in this stand-in's notes: its message, which nobody can change without a new signature."""
    try:
        return svm.b58encode(hashlib.sha256(wire_of(payload["payload"]["transaction"]).message).digest())
    except (KeyError, TypeError, ValueError, IndexError):
        return ""


class SvmDouble(ChainDouble):
    network, token, about = NETWORK, TOKEN, ABOUT_A_PAYMENT

    def __init__(self) -> None:
        super().__init__()
        self.owners: dict[str, str] = {}     # a token account, and whose it is
        self.hashes = [svm.b58encode(hashlib.sha256(b"x402-conformance " + str(time.time()).encode()).digest())]
        self.landed: set[str] = set()        # the messages that are in a block

    def mark(self, payload: Any) -> str:
        return mark(payload)

    def name(self, x: Any) -> str:
        return str(x)

    def fund(self, address: str, amount: int = PURSE) -> None:
        account = svm.token_account(address, TOKEN)
        self.owners[account], self.purses[account] = address, amount

    def owner_of(self, address: str) -> None:
        """A recipient whose token account stands, with nothing in it."""
        self.fund(address, 0)

    def release(self) -> None:
        with self._lock:
            self.held = False
            for tx, (_, named) in self.waiting.items():
                self.height += 1
                self.mined_at[tx] = self.height
                try:
                    self.sent[tx] = self._move(named["wire"], commit=True)
                except Revert:
                    self.failed[tx] = named
            self.waiting.clear()

    # ---------------- the token program ----------------
    def _move(self, w: Wire, commit: bool) -> dict[str, Any]:
        """Every instruction of the transaction, all or none."""
        purses, moved = dict(self.purses), []
        name = svm.b58encode(hashlib.sha256(w.message).digest())
        if name in self.landed:
            raise Revert("AlreadyProcessed")
        if w.blockhash not in self.hashes:
            raise Revert("BlockhashNotFound")
        for n, (program, accounts, data) in enumerate(w.instructions):
            if program in (svm.BUDGET_PROGRAM, svm.MEMO_PROGRAM):
                continue
            if program == svm.SYSTEM_PROGRAM and data[:4] == b"\2\0\0\0" and len(accounts) >= 2:
                if accounts[0] not in w.keys[:w.signers]:
                    raise Revert(f"InstructionError {n} MissingRequiredSignature")
                continue      # SOL that moves: everybody who signs has enough of it here
            if program != svm.TOKEN_PROGRAM or len(accounts) < 4 or data[:1] not in (b"\x0c", b"\x0d"):
                raise Unknown(f"an instruction of the program {program[:44]}")
            if len(data) < 10:
                raise Revert(f"InstructionError {n} InvalidInstructionData")
            source, mint, dest, authority = accounts[:4]
            amount, decimals = struct.unpack("<QB", data[1:10])
            self.asked_about.add(self.owners.get(source, source))
            self.purse_read.add(self.owners.get(source, source))
            if mint != TOKEN or decimals != svm.DECIMALS or source not in purses or (
                    dest not in purses and data[:1] == b"\x0c"):
                raise Revert(f"InstructionError {n} InvalidAccountData")
            if self.owners[source] != authority or authority not in w.keys[:w.signers]:
                raise Revert(f"InstructionError {n} Custom 4")      # OwnerMismatch
            if data[:1] == b"\x0d":
                continue      # ApproveChecked: somebody may take the tokens later, and nothing moves. No allowance is kept here
            if purses[source] < amount:
                raise Revert(f"InstructionError {n} Custom 1")      # InsufficientFunds
            purses[source] -= amount
            purses[dest] += amount
            moved.append({"from": self.owners[source], "to": self.owners[dest], "value": amount})
        if commit:
            self.purses = purses
            self.landed.add(name)
        first = moved[0] if moved else {"from": w.keys[0], "to": "", "value": 0}
        return {**first, "nonce": name, "moves": moved, "wire": w}

    @staticmethod
    def _error(e: Revert) -> Any:
        words = str(e).split()
        if words[0] != "InstructionError":
            return words[0]
        return {"InstructionError": [int(words[1]), {"Custom": int(words[3])} if words[2] == "Custom" else words[2]]}

    # ---------------- JSON-RPC ----------------
    def _account(self, address: str, encoding: str) -> Any:
        def out(owner: str, raw: bytes, parsed: Any) -> Any:
            data = {"program": "spl-token", "parsed": parsed, "space": len(raw)} if encoding == "jsonParsed" else [
                base64.b64encode(raw).decode(), "base64"]
            return {"data": data, "executable": False, "lamports": 2039280, "owner": owner, "rentEpoch": 0, "space": len(raw)}

        def key(k: str) -> bytes:
            return svm.b58decode(k).rjust(32, b"\0")
        if address == TOKEN:
            raw = struct.pack("<I32sQBBI32s", 0, b"", 10**15, svm.DECIMALS, 1, 0, b"")
            info = {"decimals": svm.DECIMALS, "isInitialized": True, "supply": str(10**15)}
            return out(svm.TOKEN_PROGRAM, raw, {"type": "mint", "info": info})
        if address in self.owners:
            who, amount = self.owners[address], self.purses[address]
            self.asked_about.add(who)
            raw = key(TOKEN) + key(who) + struct.pack("<Q", amount) + b"\0" * 36 + b"\1" + b"\0" * 56
            told = {"mint": TOKEN, "owner": who, "state": "initialized", "isNative": False,
                    "tokenAmount": {"amount": str(amount), "decimals": svm.DECIMALS, "uiAmountString": str(amount / 10**6)}}
            return out(svm.TOKEN_PROGRAM, raw, {"type": "account", "info": told})
        return None

    def _method(self, method: str, params: list[Any]) -> Any:
        def with_slot(value: Any) -> dict[str, Any]:
            return {"context": {"slot": self.height, "apiVersion": "2.0.0"}, "value": value}
        fixed: dict[str, Any] = {
            "getGenesisHash": GENESIS, "getHealth": "ok", "getSlot": self.height, "getBlockHeight": self.height,
            "getVersion": {"solana-core": "2.0.0", "feature-set": 1}, "getMinimumBalanceForRentExemption": 2039280,
            "getRecentPrioritizationFees": [], "getFeeForMessage": with_slot(5000), "getBalance": with_slot(10**10),
            "getEpochInfo": {"absoluteSlot": self.height, "blockHeight": self.height, "epoch": 1, "slotIndex": 1,
                             "slotsInEpoch": 432000, "transactionCount": 1},
            "getLatestBlockhash": with_slot({"blockhash": self.hashes[-1], "lastValidBlockHeight": self.height + 150})}
        if method in fixed:
            return fixed[method]
        config = params[1] if len(params) > 1 and isinstance(params[1], dict) else {}
        if method == "isBlockhashValid":
            return with_slot(params[0] in self.hashes)
        if method == "getAccountInfo":
            return with_slot(self._account(str(params[0]), str(config.get("encoding"))))
        if method == "getMultipleAccounts":
            return with_slot([self._account(str(a), str(config.get("encoding"))) for a in params[0]])
        if method == "getTokenAccountBalance":
            if params[0] not in self.owners:
                raise Known("Invalid param: could not find account")
            self.asked_about.add(self.owners[params[0]])
            self.purse_read.add(self.owners[params[0]])
            n = self.purses[params[0]]
            return with_slot({"amount": str(n), "decimals": svm.DECIMALS, "uiAmountString": str(n / 10**6)})
        if method == "simulateTransaction":
            w = wire_of(params[0])
            said: dict[str, Any] = {"err": None, "logs": [], "accounts": None, "unitsConsumed": 6000, "returnData": None}
            if config.get("sigVerify") and not w.signed():
                return with_slot({**said, "err": "SignatureFailure"})
            if config.get("replaceRecentBlockhash"):
                w.blockhash = self.hashes[-1]
            try:
                self._move(w, commit=False)
            except Revert as e:
                return with_slot({**said, "err": self._error(e)})
            return with_slot({**said, **({"innerInstructions": []} if config.get("innerInstructions") else {})})
        if method == "sendTransaction":
            w = wire_of(params[0])
            if not w.signed():
                raise Known("Transaction signature verification failure")
            tx = svm.b58encode(w.signatures[0])
            if tx in self.sent or tx in self.failed or tx in self.waiting:
                return tx      # the very transaction again: the same signature, and nothing new
            try:
                moved = self._move(w, commit=not self.held)
            except Revert as e:
                if not config.get("skipPreflight"):
                    raise Known(f"Transaction simulation failed: {e}") from e
                if str(e) in ("BlockhashNotFound", "AlreadyProcessed"):
                    return tx   # a node takes it, and it never lands
                name = svm.b58encode(hashlib.sha256(w.message).digest())
                self.failed[tx] = {"nonce": name, "to": "", "value": 0, "error": self._error(e)}
                return tx
            if self.held:
                self.waiting[tx] = (b"", moved)
            else:
                self.sent[tx] = moved
            return tx
        if method == "getSignatureStatuses":
            def status(tx: str) -> Any:
                if tx not in self.sent and tx not in self.failed:
                    return None
                err = self.failed[tx].get("error", {"InstructionError": [2, {"Custom": 1}]}) if tx in self.failed else None
                return {"slot": self.mined_at.get(tx, self.height), "confirmations": None, "err": err,
                        "status": {"Err": err} if err else {"Ok": None}, "confirmationStatus": "finalized"}
            return with_slot([status(str(tx)) for tx in params[0]])
        raise Unknown(method)
