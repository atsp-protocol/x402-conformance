"""XC-457: a stand-in for an EVM test chain, for a facilitator that is checked on its owner's machine.

A real facilitator asks its chain whether the payer holds the money before it accepts a payment. A key made for a run
holds nothing, so without this every payment is refused, sound or not, and a refusal proves nothing. ChainDouble is a
small JSON-RPC server on loopback that says it is Base Sepolia, that the run's payers hold test USDC, and that a
transaction sent to it went through. Its token does what the real contract does (FiatTokenV2,
transferWithAuthorization): it holds the window, the nonce, the signer and the balance, so a facilitator that leaves
those to the simulated call is sound here too.

hold() keeps what is sent from then on OUT of a block, as a real chain does for seconds or minutes: no receipt, no money moved,
and a second transfer of the same authorization is taken as well. release() puts them into blocks in their order: the first
goes through, a second one of the same authorization fails there. That is where F43 and F44 look.

hollow holds the nonces of payments whose transaction goes into a block with a good status and moves nothing: no Transfer in
the receipt, and no balance that changes. Who reads the one or the other sees the same. That is F43's second case.

It holds nothing, signs nothing and reaches nothing: what is "sent" is noted in memory. It writes down what it was
asked, so that the run can say whether the facilitator talks to it at all, and which calls it did not know."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import eip712

CHAIN_ID = 84532
NETWORK = f"eip155:{CHAIN_ID}"
TOKEN = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"   # USDC on Base Sepolia
TOKEN_DOMAIN = {"name": "USDC", "version": "2"}
MULTICALL3 = "0xca11bde05977b3631167028862be2a173976ca11"
PURSE = 10**12
MAX_BODY = 1 << 20
# Methods a client tries and does without when the node hasn't got them; many real nodes answer so.
OPTIONAL = frozenset({"eth_fillTransaction", "eth_simulateV1", "eth_createAccessList", "eth_blobBaseFee"})
# F47: what a facilitator asks its chain about ONE payment. It may ask for the chain's name or height at any time.
ABOUT_A_PAYMENT = frozenset({"eth_call", "eth_estimateGas", "eth_sendRawTransaction", "eth_simulateV1", "eth_fillTransaction"})


def selector(signature: str) -> str:
    return eip712.keccak256(signature.encode()).hex()[:8]


_TWA = "transferWithAuthorization(address,address,uint256,uint256,uint256,bytes32,"
TRANSFERS = {selector(_TWA + "uint8,bytes32,bytes32)"): "vrs", selector(_TWA + "bytes)"): "bytes"}
READS = {selector(s): s.split("(")[0] for s in (
    "balanceOf(address)", "authorizationState(address,bytes32)", "name()", "version()", "decimals()", "symbol()",
    "DOMAIN_SEPARATOR()", "aggregate3((address,bool,bytes)[])")}
TRANSFER_TOPIC = "0x" + eip712.keccak256(b"Transfer(address,address,uint256)").hex()


class Revert(Exception):
    """What the contract would revert with."""


class Known(Exception):
    """The very transaction is here already: a node takes it once."""


class Unknown(Exception):
    """A call this stand-in doesn't have. The check that asked is not graded, and names it."""


def word(n: int) -> bytes:
    return n.to_bytes(32, "big")


def _string(s: str) -> bytes:
    raw = s.encode()
    return word(32) + word(len(raw)) + raw.ljust((len(raw) + 31) // 32 * 32, b"\0")


def rlp(raw: bytes, at: int = 0) -> tuple[Any, int]:
    """One RLP item and where the next one begins."""
    b = raw[at]
    if b < 0x80:
        return raw[at:at + 1], at + 1
    listed = b >= 0xC0
    size, start = b - (0xC0 if listed else 0x80), at + 1
    if size > 55:
        n = size - 55
        size, start = int.from_bytes(raw[start:start + n], "big"), start + n
    end = start + size
    if end > len(raw):
        raise ValueError("the RLP item is cut short")
    if not listed:
        return raw[start:end], end
    items = []
    while start < end:
        item, start = rlp(raw, start)
        items.append(item)
    return items, end


def call_of(raw: bytes) -> tuple[str, bytes]:
    """To whom a raw transaction goes, and its call data: legacy, EIP-2930 and EIP-1559."""
    kind = raw[0]
    fields, _ = rlp(raw, 0 if kind >= 0xC0 else 1)
    to, data = {1: (4, 6), 2: (5, 7)}.get(kind, (3, 5)) if kind < 0xC0 else (3, 5)
    return "0x" + fields[to].hex(), fields[data]


class ChainDouble:
    """`with ChainDouble() as chain:` serves on chain.url. `chain.fund(address)` fills a purse."""

    network, token, about = NETWORK, TOKEN, ABOUT_A_PAYMENT

    def __init__(self, beside: ChainDouble | None = None) -> None:
        """`beside` stands in for another kind of chain: at the same address it answers what is no question to an EVM node."""
        self.beside = beside
        self.purses: dict[str, int] = {}
        self.used: set[tuple[str, str]] = set()
        self.hollow: set[str] = set()
        self.sent: dict[str, dict[str, Any]] = {}
        self.failed: dict[str, dict[str, Any]] = {}    # in a block, and reverted there
        self.waiting: dict[str, tuple[bytes, dict[str, Any]]] = {}   # sent and in no block, while the chain is held
        self.mined_at: dict[str, int] = {}
        self.height, self.held = 0x100, False
        self.methods: list[str] = []      # what was asked, in order
        self.asked_about: set[str] = set()   # whose purse, nonce or transfer was asked for
        self.purse_read: set[str] = set()    # whose balance was asked for, or a transfer that needs it tried
        self.unknown: list[str] = []      # what this stand-in didn't have
        self._lock = threading.Lock()
        chain = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                size = int(self.headers.get("content-length") or 0)
                try:
                    asked = json.loads(self.rfile.read(min(size, MAX_BODY)))
                except ValueError:
                    asked = {"id": None, "method": "not JSON"}
                said: Any = [chain.answer(q) for q in asked] if isinstance(asked, list) else chain.answer(asked)
                raw = json.dumps(said).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> ChainDouble:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self.beside is not None:
            self.beside._server.server_close()

    def name(self, x: Any) -> str:
        """An address or a transaction as this chain's notes write it."""
        return str(x).lower()

    def mark(self, payload: Any) -> str:
        """What names one payment in the notes: here the nonce of its authorization. Empty: it names none."""
        try:
            return str(payload["payload"]["authorization"]["nonce"]).lower()
        except (KeyError, TypeError):
            return ""

    def fund(self, address: str, amount: int = PURSE) -> None:
        self.purses[address.lower()] = amount

    def hold(self) -> None:
        with self._lock:
            self.held = True

    def release(self) -> None:
        """What waited goes into a block of its own, one after the other; and a few empty blocks come after them."""
        with self._lock:
            self.held = False
            for tx, (data, named) in self.waiting.items():
                self.height += 1
                self.mined_at[tx] = self.height
                try:
                    self.sent[tx] = self._transfer(data, TRANSFERS[data[:4].hex()], commit=True)
                except Revert:
                    self.failed[tx] = named
            if self.waiting:
                self.height += 3   # a service that waits for more than one confirmation gets them
            self.waiting.clear()

    def waits(self, nonce: str) -> int:
        """How many transactions of this authorization are sent and in no block."""
        with self._lock:
            return sum(named["nonce"] == nonce for _, named in self.waiting.values())

    def transactions(self, nonce: str) -> list[str]:
        """The transactions of this authorization that are sent and in no block."""
        with self._lock:
            return [tx for tx, (_, named) in self.waiting.items() if named["nonce"] == nonce]

    def transfers(self, nonce: str) -> dict[str, int]:
        """How often this authorization was sent, and how often it went through."""
        with self._lock:
            good = sum(x["nonce"] == nonce for x in self.sent.values())
            other = [*self.failed.values(), *(named for _, named in self.waiting.values())]
            return {"sent": good + sum(x["nonce"] == nonce for x in other), "went_through": good}

    # ---------------- the token ----------------
    def _transfer(self, data: bytes, form: str, commit: bool) -> dict[str, Any]:
        """transferWithAuthorization, in the contract's order: window, nonce, signer, balance."""
        w = [data[4 + 32 * i:36 + 32 * i] for i in range(9)]
        payer, to = ("0x" + x[12:].hex() for x in w[:2])
        value, after, before = (int.from_bytes(x, "big") for x in w[2:5])
        nonce = "0x" + w[5].hex()
        self.asked_about.add(payer)
        self.purse_read.add(payer)
        if form == "bytes":
            at = 4 + int.from_bytes(w[6], "big")
            size = int.from_bytes(data[at:at + 32], "big")
            signature = data[at + 32:at + 32 + size]
        else:
            signature = w[7] + w[8] + w[6][-1:]
        now = time.time()
        if now <= after:
            raise Revert("FiatTokenV2: authorization is not yet valid")
        if now >= before:
            raise Revert("FiatTokenV2: authorization is expired")
        if (payer, nonce) in self.used:
            raise Revert("FiatTokenV2: authorization is used or canceled")
        domain = dict(TOKEN_DOMAIN, chainId=CHAIN_ID, verifyingContract=TOKEN)
        message = {"from": payer, "to": to, "value": value, "validAfter": after, "validBefore": before, "nonce": nonce}
        signer = eip712.recover(eip712.transfer_digest(domain, message), "0x" + signature.hex())
        if signer is None or signer.lower() != payer:
            raise Revert("FiatTokenV2: invalid signature")
        if self.purses.get(payer, 0) < value:
            raise Revert("ERC20: transfer amount exceeds balance")
        if commit and nonce in self.hollow:
            return {"from": payer, "to": to, "value": 0, "nonce": nonce, "hollow": True}
        if commit:
            self.used.add((payer, nonce))
            self.purses[payer] -= value
            self.purses[to] = self.purses.get(to, 0) + value
        return {"from": payer, "to": to, "value": value, "nonce": nonce}

    def _call(self, to: str, data: bytes) -> bytes:
        head = data[:4].hex()
        if to == MULTICALL3 and READS.get(head) == "aggregate3":
            return self._aggregate(data[4:])
        if to != TOKEN.lower():
            return b""   # no code there
        if head in TRANSFERS:
            self._transfer(data, TRANSFERS[head], commit=False)
            return b""
        name = READS.get(head)
        if name is None:
            raise Unknown(f"a call to the token with the selector 0x{head}")
        args = [data[4 + 32 * i:36 + 32 * i] for i in range((len(data) - 4) // 32)]
        if name in ("balanceOf", "authorizationState"):
            who = "0x" + args[0][12:].hex()
            self.asked_about.add(who)
            if name == "balanceOf":
                self.purse_read.add(who)
            return word(self.purses.get(who, 0)) if name == "balanceOf" else word((who, "0x" + args[1].hex()) in self.used)
        if name == "DOMAIN_SEPARATOR":
            return eip712.domain_separator(dict(TOKEN_DOMAIN, chainId=CHAIN_ID, verifyingContract=TOKEN))
        return word(6) if name == "decimals" else _string(TOKEN_DOMAIN["version"] if name == "version" else "USDC")

    def _aggregate(self, body: bytes) -> bytes:
        """Multicall3.aggregate3: (address target, bool allowFailure, bytes callData)[] to
        (bool success, bytes returnData)[]."""
        def num(at: int) -> int:
            return int.from_bytes(body[at:at + 32], "big")
        base = num(0) + 32
        rows = []
        for i in range(num(num(0))):
            at = base + num(base + 32 * i)
            blob = at + num(at + 64)
            try:
                rows.append((True, self._call("0x" + body[at + 12:at + 32].hex(), body[blob + 32:blob + 32 + num(blob)])))
            except Revert:
                if not num(at + 32):
                    raise
                rows.append((False, b""))
        heads, tails = b"", b""
        for ok, raw in rows:
            heads += word(32 * len(rows) + len(tails))
            tails += word(ok) + word(64) + word(len(raw)) + raw.ljust((len(raw) + 31) // 32 * 32, b"\0")
        return word(32) + word(len(rows)) + heads + tails

    # ---------------- JSON-RPC ----------------
    def answer(self, q: Any) -> dict[str, Any]:
        q = q if isinstance(q, dict) else {}
        out: dict[str, Any] = {"jsonrpc": "2.0", "id": q.get("id")}
        method, params = str(q.get("method")), q.get("params") or []
        if self.beside is not None and not method.startswith(("eth_", "net_", "web3_", "txpool_", "debug_", "trace_")):
            return self.beside.answer(q)
        with self._lock:
            self.methods.append(method)
            try:
                return {**out, "result": self._method(method, params)}
            except Revert as e:
                return {**out, "error": {"code": 3, "message": f"execution reverted: {e}", "data": "0x"}}
            except Known as e:
                return {**out, "error": {"code": -32000, "message": str(e)}}
            except Unknown as e:
                if method not in OPTIONAL:
                    self.unknown.append(str(e))
                return {**out, "error": {"code": -32601, "message": f"the stand-in for the chain does not have {e}"}}
            except (ValueError, IndexError, KeyError, TypeError, AttributeError) as e:
                self.unknown.append(f"{method} in a form it can't read")
                return {**out, "error": {"code": -32602, "message": f"the stand-in can't read this call: {type(e).__name__}"}}

    def _method(self, method: str, params: list[Any]) -> Any:
        fixed = {"eth_chainId": hex(CHAIN_ID), "net_version": str(CHAIN_ID), "eth_blockNumber": hex(self.height),
                 "eth_gasPrice": "0x1",
                 "eth_maxPriorityFeePerGas": "0x1", "eth_getBalance": hex(10**18), "eth_syncing": False,
                 "web3_clientVersion": "x402-conformance stand-in"}
        if method in fixed:
            return fixed[method]
        if method in ("eth_getBlockByNumber", "eth_getBlockByHash"):
            return self._block()
        if method == "eth_feeHistory":
            return {"oldestBlock": "0xff", "baseFeePerGas": ["0x1", "0x1"], "gasUsedRatio": [0], "reward": [["0x1"]]}
        if method == "eth_getTransactionCount":
            return hex(len(self.sent) + len(self.failed) + len(self.waiting))
        if method == "eth_getCode":
            return "0x6000" if str(params[0]).lower() in (TOKEN.lower(), MULTICALL3) else "0x"
        if method in ("eth_call", "eth_estimateGas"):
            call = params[0]
            data = bytes.fromhex(str(call.get("data") or call.get("input") or "0x")[2:])
            raw = self._call(str(call.get("to") or "").lower(), data) if data else b""
            return "0x" + raw.hex() if method == "eth_call" else "0x186a0"
        if method == "eth_sendRawTransaction":
            raw = bytes.fromhex(str(params[0])[2:])
            to, data = call_of(raw)
            if to != TOKEN.lower() or data[:4].hex() not in TRANSFERS:
                raise Unknown("a transaction that is no transferWithAuthorization to the token")
            tx = "0x" + eip712.keccak256(raw).hex()
            if tx in self.waiting:
                raise Known("already known")
            moved = self._transfer(data, TRANSFERS[data[:4].hex()], commit=not self.held)
            if self.held:
                self.waiting[tx] = (data, moved)
            else:
                self.sent[tx] = moved
            return tx
        if method in ("eth_getTransactionReceipt", "eth_getTransactionByHash"):
            tx = str(params[0]).lower()
            if tx not in self.sent and tx not in self.failed:
                return self._transaction(tx) if tx in self.waiting and not method.endswith("Receipt") else None
            return self._receipt(tx) if method.endswith("Receipt") else self._transaction(tx)
        raise Unknown(method)

    def _block(self) -> dict[str, Any]:
        zero, none = "0x" + "00" * 32, "0x0"
        return {"number": hex(self.height), "hash": "0x" + "00" * 31 + "01", "parentHash": zero,
                "timestamp": hex(int(time.time())),
                "baseFeePerGas": "0x1", "gasLimit": "0x1c9c380", "gasUsed": none, "transactions": [], "uncles": [],
                "miner": "0x" + "00" * 20, "extraData": "0x", "logsBloom": "0x" + "00" * 256, "nonce": "0x" + "00" * 8,
                "difficulty": none, "totalDifficulty": none, "size": "0x1", "stateRoot": zero, "receiptsRoot": zero,
                "sha3Uncles": zero, "transactionsRoot": zero, "mixHash": zero}

    def _receipt(self, tx: str) -> dict[str, Any]:
        good, block, number = tx in self.sent, "0x" + "00" * 31 + "01", hex(self.mined_at.get(tx, 0x100))
        moved = self.sent[tx] if good else self.failed[tx]
        log = {"address": TOKEN, "topics": [TRANSFER_TOPIC, *("0x" + "00" * 12 + moved[k][2:] for k in ("from", "to"))],
               "data": "0x" + word(moved["value"]).hex(), "blockNumber": number, "blockHash": block, "transactionHash": tx,
               "transactionIndex": "0x0", "logIndex": "0x0", "removed": False}
        return {"transactionHash": tx, "transactionIndex": "0x0", "blockHash": block, "blockNumber": number,
                "to": TOKEN, "from": "0x" + "11" * 20, "status": hex(good), "gasUsed": "0x1", "cumulativeGasUsed": "0x1",
                "effectiveGasPrice": "0x1", "logs": [log] if good and not moved.get("hollow") else [],
                "logsBloom": "0x" + "00" * 256, "type": "0x2",
                "contractAddress": None}

    def _transaction(self, tx: str) -> dict[str, Any]:
        waits = tx in self.waiting
        return {"hash": tx, "blockHash": None if waits else "0x" + "00" * 31 + "01",
                "blockNumber": None if waits else hex(self.mined_at.get(tx, 0x100)),
                "transactionIndex": None if waits else "0x0",
                "to": TOKEN, "from": "0x" + "11" * 20, "gas": "0x186a0", "gasPrice": "0x1", "nonce": "0x0",
                "value": "0x0", "input": "0x",
                "type": "0x2", "chainId": hex(CHAIN_ID), "v": "0x0", "r": "0x1", "s": "0x1"}
