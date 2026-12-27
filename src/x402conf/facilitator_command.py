"""XC-457: `x402conf facilitator`: one command checks a payment service on its owner's machine.

    x402conf facilitator --start "<command>" --url http://127.0.0.1:PORT [--out FILE]     every check of GRADED
    x402conf facilitator --url http://127.0.0.1:PORT [--out FILE]                         S0 to S4, F15 and F16 alone

With --start the command is started with X402_RPC_URL set to a stand-in for the chain (chain_double.py), as
`x402conf-svm probe` hands a shop X402_FACILITATOR_URL. The payments are EIP-3009 on Base Sepolia and TransferChecked on
Solana devnet, whichever of the two /supported names, signed by a key made for the run.

THE CONTROL DECIDES. Until the facilitator has accepted and settled the sound payment, no refusal counts, and the
result is not_graded. NOTHING IS PAID: loopback alone, a test network alone, and /settle is asked only once the
stand-in has seen this facilitator ask it about this run's payer. F43 to F48 are asked here alone: they need a
facilitator that is served and a chain that can keep a transfer waiting. Every other check asks what harness.py asks,
in the form that goes over the wire."""

from __future__ import annotations

import argparse
import functools
import html
import http.client
import ipaddress
import json
import os
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from typing import Any

from . import eip712, svm
from . import harness as H
from . import known_faults as KF
from . import spec as S
from .chain_double import CHAIN_ID, NETWORK, TOKEN, TOKEN_DOMAIN, ChainDouble
from .svm_double import NETWORK as SVM_NETWORK
from .svm_double import TOKEN as SVM_TOKEN
from .svm_double import SvmDouble
from .types import Json
from .untrusted import loads

PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"
OTHER = "0x9999999999999999999999999999999999999999"
OTHER_CHAIN = 11155111
OFFER: Json = {"scheme": "exact", "network": NETWORK, "amount": "10000", "asset": TOKEN, "payTo": PAY_TO,
               "maxTimeoutSeconds": 60,
               "extra": dict(TOKEN_DOMAIN)}
SUPPORTED = ("S0", "S1", "S2", "S3", "S4")
ALONE = ("F15", "F16")                       # a refusal that needs no accepted payment beside it
PAID = ("F1", "F2", "F3", "F3a", "F4", "F5", "F7", "F8", "F10", "F11", "F12", "F13", "F14", "F14a", "F20", "F21", "F22", "F24",
        "F43", "F44", "F45", "F49",
        "F46", "F47", "F48")
# Asked after all the others: they send bodies that can end a fragile service, and F15 has to be the one that names
# which body did.
LAST = ("F46", "F47", "F48")
GRADED = (*SUPPORTED, *PAID, *ALONE)
# What a payment on one chain can't ask: with its reason, for a service that offers the other chain alone
NOT_ON = {NETWORK: dict.fromkeys(("F21", "F22"), "it asks for a payment on Solana devnet, which /supported does not name"),
          SVM_NETWORK: {**dict.fromkeys(("F14a", "F20"), "it asks for a payment on Base Sepolia, and /supported names none"),
                        "F4": "a transaction on Solana holds no nonce that a second one could use again: each is a payment of "
                              "its own. /supported does not name Base Sepolia"}}
LATER = "F23 is for a later form of this command"
NOT_HERE = {"F23": LATER + ": a payment by ERC-7710",
            **dict.fromkeys(("F6", "F9"), "it grades a shop and not a facilitator: x402conf-svm probe asks a shop"),
            "S5": "it needs a kind that /supported names and nobody handles"}
NEEDS_START = ("it needs --start \"<command>\": without a chain of its own to ask, the facilitator refuses every payment, "
               "sound or not")
READ_RPC = "let the facilitator read its chain's address from X402_RPC_URL, which --start hands it"
SEVERITY = dict.fromkeys(("F3a", "F45", "F46", "F47", "F48", "F49"), "warning")
TITLES = {
    "F1": "F1 malformed payload: /verify returns isValid=false (fails closed)",
    "F2": "F2 amount below PaymentRequirements.amount is rejected (SVM exact 1.1)",
    "F3": "F3 the same payload settled twice succeeds at most once (duplicate_settlement)",
    "F4": "F4 replay of a used memo/nonce in a new transaction is rejected",
    "F5": "F5 a transfer that is in no block yet is no success, and settlement_pending names its transaction and its "
          "network (V2 9)",
    "F7": H.F7, "F8": H.F8, "F20": H.F20, "F21": H.F21, "F22": H.F22,
    "F3a": H.F3A, "F10": H.F10, "F11": H.F11, "F12": H.F12, "F13": H.F13, "F14": H.F14, "F14a": H.F14a,
    "F15": H.F15, "F24": H.F24,
    "F43": "F43 /settle says success only of a transfer that is in a block",
    "F44": "F44 one payment sent to /settle several times at the same moment is a success once",
    "F45": "F45 /verify and /settle do not read a body of any size (a warning: no rule gives a number)",
    "F46": "F46 /verify and /settle say why they refuse a payment (warning)",
    "F47": "F47 an offer whose amount is malformed is refused before the chain is asked (warning)",
    "F48": "F48 no answer shows a stack trace or a path of the server's own files (warning)",
    "F49": "F49 /verify says no to a payer without the money (warning)"}
DEDUPLICATE = "Exact, facilitator-submitted: such methods MUST deduplicate settlements"
NOT_SENT = ("it says that it settled, and the stand-in for the chain never got a transaction of that name that "
            "made this payment")
WAIT_S = 30.0
HELD_S = 1.5                                 # how long a transfer that was sent is kept out of a block (F43, F44)
CATCH_UP_S = 10.0                             # and how long a service may take to see that the chain has gone on (F7, F8)
LATE_S = 4.0                                 # how long the chain is late (F5, F7, F8), unless --late says it
TOGETHER_S = 1.5                             # F4: how long the second of two payments may take to be sent beside the first
COPIES = 3                                   # F44: the same payment at the same moment
LARGE = 24 << 20                             # F45: far beyond any payment, and beyond what the two sockets hold for themselves
MAX_ANSWER = 1 << 20
# F48: how a stack trace, or a line of the server's own code, looks in an answer
CODE = r"\.(?:[cm]?[jt]sx?|py|go|rb|rs|php|java|kt|cs)"
# a line of a trace names a file of code, or a part of Node itself: "at line:12" is a sentence and no trace
INSIDE = {"a stack trace": re.compile(r"(?m)^\s*at .{1,300}?" + CODE + r":\d+(?::\d+)?\)?\s*$"
                                      r"|^\s*at .{0,300}?\bnode:[a-z][\w/]*:\d+:\d+\)?\s*$|Traceback \(most recent call last\)"
                                      r"|File \"[^\"\n]{1,300}\", line \d+|goroutine \d+ \["),
          "a path of the server's own files": re.compile(r"(?:file://|(?<![\w:/.%-]))(?:/[\w.@+-]+){2,}" + CODE + r":\d+"
                                                         r"|\b[A-Za-z]:\\[\w\\.@ +-]{1,300}" + CODE + r":\d+")}


def says_no(status: Any) -> bool:
    """Whether an answer of this status can be a plain refusal, when its body says so (success or isValid false): 200, and any
    4xx but for those that say something else: a key is wanted (401, 403), too slow, too early, too often (408, 425, 429)."""
    return isinstance(status, int) and (status == 200 or (400 <= status < 500 and status not in (401, 403, 408, 425, 429)))


def told_again(times: int) -> str:
    """F3 and F44 on EVM, a warning: one settlement, and more than one success that names it."""
    return (f"one payment was told as paid {times} times with one transaction. The payer paid once, and a shop that takes "
            "each success for a sale delivers for each. The exact scheme (specs/schemes/exact/scheme_exact.md:41) says that a "
            "consumed primitive MUST produce a settlement failure, never a success; it says nothing on an answer from "
            "a record. A service that gives a lost answer again on purpose should say so in it, and not leave the shop to "
            "guess")


class Refused(Exception):
    """The command does not run: nothing was sent."""


class NotRun(Exception):
    """This check can't be graded here; the text says what it needs."""


def target(url: str) -> tuple[str, int, str]:
    """Host, port and base path of an address on this machine. A name is refused, also one that resolves here."""
    u = urllib.parse.urlsplit(url)
    try:
        host = ipaddress.ip_address(u.hostname or "")
        port = u.port
    except ValueError:
        host, port = None, None
    if u.scheme != "http" or host is None or not host.is_loopback or port is None or u.query or u.fragment or u.username:
        raise Refused("--url takes the facilitator's address on this machine, as numbers: http://127.0.0.1:PORT. This command "
                      "asks nothing anywhere else")
    return str(host), port, u.path.rstrip("/")


class Wire:
    """Asks the facilitator, and knows what the stand-in was asked meanwhile."""

    def __init__(self, url: str, chain: ChainDouble | None, timeout: float) -> None:
        self.host, self.port, self.base = target(url)
        self.chain, self.timeout = chain, timeout
        self.text = ""   # of the last answer, as it came

    def beside(self, chain: ChainDouble) -> Wire:
        """The same service, looked at beside another chain."""
        return Wire(f"http://{f'[{self.host}]' if ':' in self.host else self.host}:{self.port}{self.base}", chain, self.timeout)

    def get(self, path: str) -> tuple[int, Any]:
        return self._send("GET", path, None)

    def _send(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        """(status, JSON or None). Status 0: no answer. A redirect is an answer; it is not followed. Bytes go as they are."""
        self.text = ""
        c = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            c.request(method, self.base + path, body if body is None or isinstance(body, bytes) else json.dumps(body).encode(),
                      {"content-type": "application/json", "accept": "application/json", "user-agent": H.UA})
            r = c.getresponse()
            raw = r.read(MAX_ANSWER)
        except (OSError, http.client.HTTPException):
            return 0, None
        finally:
            c.close()
        self.text = raw.decode("utf-8", "replace")
        try:
            said = loads(raw)
            json.dumps(said, allow_nan=False)   # 1e999 is read as infinity, which no report can hold: ValueError
            return r.status, said
        except ValueError:
            return r.status, None

    def cut_off(self, path: str, body: Json) -> None:
        """A POST whose body ends in the middle: the headers promise all of it, half is sent, and the connection is closed."""
        raw = json.dumps(body).encode()
        head = (f"POST {self.base + path} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\nContent-Type: application/json\r\n"
                f"User-Agent: {H.UA}\r\nContent-Length: {len(raw)}\r\nConnection: close\r\n\r\n").encode()
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
                s.sendall(head + raw[: len(raw) // 2])
        except OSError:
            pass
        time.sleep(0.2)   # what a service does with half a body it does at once or when the connection goes

    def pour(self, path: str, size: int, payload: Json, offer: Json) -> Json:
        """A POST with a body of `size` bytes, sent only as long as nothing comes back: how much the service took."""
        front = json.dumps({"x402Version": S.X402_VERSION, "paymentPayload": payload, "paymentRequirements": offer})
        cut = front.index('"pad": "') + len('"pad": "')
        fill = size - len(front)
        head = (f"POST {self.base + path} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\nContent-Type: application/json\r\n"
                f"User-Agent: {H.UA}\r\nContent-Length: {size}\r\nConnection: close\r\n\r\n")
        sent, block, answer, broke = 0, b"a" * 65536, b"", False
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
                s.sendall(head.encode() + front[:cut].encode())
                while sent < fill and not select.select([s], [], [], 0)[0]:
                    s.sendall(block[: fill - sent])
                    sent += min(len(block), fill - sent)
                if sent >= fill and not select.select([s], [], [], 0)[0]:
                    s.sendall(front[cut:].encode())
                    answer = s.recv(64)
                    return {"bytes": size, "taken_whole": True, "http": self._status(answer)}
                answer = s.recv(64)
        except OSError:   # cut off by the service, which is an answer too; or it stopped reading and said nothing
            broke = True
        # every byte went and no answer came: it was taken whole, by a service that then had nothing to say
        whole = broke and sent >= fill
        return {"bytes": cut + sent, "taken_whole": whole, "http": self._status(answer),
                **({"cut_off": True} if broke and not whole else {})}

    @staticmethod
    def _status(raw: bytes) -> int | None:
        words = raw.split(b" ", 2)
        return int(words[1]) if len(words) > 1 and words[0].startswith(b"HTTP/") and words[1].isdigit() else None

    def post(self, path: str, payload: Any, offer: Json) -> tuple[int, Any]:
        body = {"x402Version": S.X402_VERSION, "paymentPayload": payload, "paymentRequirements": offer}
        return self._send("POST", path, body)

    def moved(self, transaction: Any, payload: Any, offer: Json) -> bool:
        """Whether the stand-in has the transaction that a success names, and it is this payment's and paid this offer.
        A word is no payment, and neither is another payment's receipt."""
        if self.chain is None:
            return False
        sent, mark = self.chain.sent.get(self.chain.name(transaction)), self.chain.mark(payload)
        return (sent is not None and bool(mark) and not sent.get("hollow")
                 and sent["nonce"] == mark and sent["to"] == self.chain.name(offer["payTo"])
                and sent["value"] >= int(offer["amount"]))

    def ask(self, path: str, payload: Any, offer: Json) -> Json:
        """What the facilitator said to one payment: refused, taken, or broken (an error, no JSON, no answer)."""
        unknown = len(self.chain.unknown) if self.chain else 0
        status, said = self.post(path, payload, offer)
        if status in (401, 403):
            raise NotRun(f"the facilitator wants a key ({status}): start it without one for this run")
        if status == 429:
            raise NotRun("the facilitator wants a slower pace (429): lift its limit for this run")
        flag, why = ("success", "errorReason") if path == "/settle" else ("isValid", "invalidReason")
        d = said if isinstance(said, dict) else {}
        out: Json = {"http": status, flag: d.get(flag), why: d.get(why)}
        if path == "/settle":
            out["transaction"] = d.get("transaction")
        if status and d.get(flag) is True:
            if path == "/settle" and not self.moved(out["transaction"], payload, offer):
                return {**out, "said": "broken", "why": NOT_SENT}
            return {**out, "said": "taken"}
        # a refusal after a call that this stand-in doesn't have may come from that, and proves nothing
        if self.chain and len(self.chain.unknown) > unknown:
            raise NotRun("the stand-in for the chain doesn't have what the facilitator asked: "
                         + self.chain.unknown[unknown][:120])
        if says_no(status) and d.get(flag) is False:
            return {**out, "said": "refused"}
        why_not = "no answer" if not status else "no JSON" if not d else f"HTTP {status}, and no plain refusal"
        return {**out, "said": "broken", "why": why_not}


Verdict = tuple[bool, Json]
Cases = dict[str, tuple[Callable[[], Json], Json]]


class Payer:
    """Signs the run's payments with a key made for it. The outer members say the offer; `by`, `to` and the rest are what
    is signed."""
    offer = OFFER
    recipient, stranger, elsewhere = PAY_TO, OTHER, f"eip155:{OTHER_CHAIN}"
    no_chain, no_code, another_token = "eip155:999999", "0x" + "ab" * 20, "0x" + "cd" * 20

    def __init__(self) -> None:
        self.key, self.other = eip712.throwaway_key(), eip712.throwaway_key()
        self.address = eip712.key_address(self.key)

    def another(self) -> Payer:
        return Payer()

    def wrap(self, payload: Any, accepted: Json | None = None) -> Json:
        return {"x402Version": S.X402_VERSION, "resource": {"url": "http://127.0.0.1/paid"},
                "accepted": accepted or self.offer, "payload": payload}

    def pay(self, *, by: int | None = None, to: str = PAY_TO, value: int = 10000, says: str | None = None,
            nonce: str | None = None, lasts: int = 30, since: int = -5, chain: int | None = CHAIN_ID, token: str = TOKEN,
            accepted: Json | None = None) -> Json:
        now, nonce = int(time.time()), nonce or "0x" + secrets.token_hex(32)
        message = {"from": self.address, "to": to, "value": str(value), "validAfter": str(max(0, now + since)),
                   "validBefore": str(now + lasts), "nonce": nonce}
        domain = dict(TOKEN_DOMAIN, **({} if chain is None else {"chainId": chain}), verifyingContract=token)
        signature = eip712.sign_digest(self.key if by is None else by, eip712.transfer_digest(domain, message))
        return self.wrap({"signature": signature, "authorization": {**message, "value": says or message["value"]}}, accepted)

    def penniless(self) -> Payer:
        """Somebody else, whose signature is as sound, and who has none of the token."""
        return self.another()

    # what a check asks in the form of this chain
    def malformed(self) -> Cases:
        cases: Cases = {"malformed": (lambda: self.wrap({"signature": 7, "authorization": "x"}), self.offer)}
        # 010000 and +10000 are worth the same, and the contract pays the same: they aren't sent
        for i, says in enumerate(a for a in H.NONCANONICAL_AMOUNTS if a not in ("010000", "+10000")):
            cases[f"amount_written_{i + 1}"] = (functools.partial(self.pay, says=says), self.offer)
        return cases

    def for_another_network(self, network: str, accepted: Json) -> Json:
        return self.pay(chain=int(network.split(":")[1]), accepted=accepted)

    def forged(self) -> Cases:
        def say(**wrong: Any) -> tuple[Callable[[], Json], Json]:
            return functools.partial(self.pay, **wrong), self.offer
        return {"another_signer": say(by=self.other), "another_recipient": say(to=OTHER), "one_unit_less": say(value=9999),
                "another_token": say(token=OTHER), "another_network": say(chain=OTHER_CHAIN),
                "nothing_signed": (lambda: self.wrap({}), self.offer)}


class SvmPayer(Payer):
    """The same on Solana devnet: a signed transaction, whose fee the facilitator pays."""
    # each is made for the run where it has to be a real key: nobody holds one of these
    elsewhere, no_chain = "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z", "solana:" + "9" * 32

    def __init__(self, chain: SvmDouble, fee_payer: str) -> None:
        self.chain, self.fee_payer = chain, fee_payer
        self.seed, self.forger = svm.throwaway_key(), svm.throwaway_key()
        self.address = svm.b58encode(svm.public(self.seed))
        self.recipient, self.stranger, self.no_code, self.another_token = (
            svm.b58encode(svm.public(svm.throwaway_key())) for _ in range(4))
        self.offer = {"scheme": "exact", "network": SVM_NETWORK, "amount": "10000", "asset": SVM_TOKEN, "payTo": self.recipient,
                      "maxTimeoutSeconds": 60, "extra": {"feePayer": fee_payer}}
        for who in (self.recipient, self.stranger):
            chain.owner_of(who)

    def another(self) -> Payer:
        twin = SvmPayer(self.chain, self.fee_payer)
        twin.offer, twin.recipient = self.offer, self.recipient
        return twin

    def penniless(self) -> Payer:
        twin = self.another()
        self.chain.owner_of(twin.address)   # the token account stands, with nothing in it
        return twin

    def pay(self, *, to: str | None = None, value: int = 10000, token: str | None = None,
            accepted: Json | None = None, forged: bool = False, **more: Any) -> Json:
        more = {k: v for k, v in more.items() if k in ("extra", "source_owner", "also", "instead")}
        raw = svm.payment(self.fee_payer, self.seed, self.forger if forged else self.seed, token or SVM_TOKEN,
                          to or self.recipient, value, self.chain.hashes[-1], **more)
        return self.wrap({"transaction": raw}, accepted)

    def malformed(self) -> Cases:
        def cut() -> Json:
            whole = str(self.pay()["payload"]["transaction"])
            return self.wrap({"transaction": whole[: len(whole) // 8 * 4]})
        return {"malformed": (lambda: self.wrap({"transaction": 7}), self.offer),
                "no_base64": (lambda: self.wrap({"transaction": "%%%"}), self.offer), "cut_short": (cut, self.offer)}

    def for_another_network(self, network: str, accepted: Json) -> Json:
        return self.pay(accepted=accepted)   # a transaction names no network: the offer does

    def forged(self) -> Cases:
        return {"another_signer": (lambda: self.pay(forged=True), self.offer),
                "another_recipient": (lambda: self.pay(to=self.stranger), self.offer),
                "one_unit_less": (lambda: self.pay(value=9999), self.offer),
                "another_token": (lambda: self.pay(token=self.another_token), self.offer),
                "nothing_signed": (lambda: self.wrap({}), self.offer)}

    def moves(self, *amounts: int, to: str | None = None) -> list[svm.Instruction]:
        source, dest = svm.token_account(self.address, SVM_TOKEN), svm.token_account(to or self.recipient, SVM_TOKEN)
        return [svm.transfer(source, SVM_TOKEN, dest, self.address, n) for n in amounts]

    def approval(self, amount: int) -> svm.Instruction:
        """What moves() makes for the recipient, as an approval: nothing moves by it."""
        return svm.approve(svm.token_account(self.address, SVM_TOKEN), SVM_TOKEN, svm.token_account(self.recipient, SVM_TOKEN),
                           self.address, amount)


class Run:
    def __init__(self, wire: Wire, payer: Payer, late: float = LATE_S) -> None:
        self.w, self.p, self.late_s = wire, payer, late
        self.offer = payer.offer
        self.seen_late: Json | None = None

    def verify(self, p: Any, offer: Json | None = None) -> Json:
        return self.w.ask("/verify", p, offer or self.offer)

    def settle(self, p: Any, offer: Json | None = None) -> Json:
        # never before the stand-in knows this facilitator: one that talks to a real chain is not asked to settle anything
        if self.w.chain is None or self.w.chain.name(self.p.address) not in self.w.chain.asked_about:
            raise NotRun("the facilitator never asked the stand-in about this run's payer, so /settle was not asked: "
                         + READ_RPC)
        return self.w.ask("/settle", p, offer or self.offer)

    def refuses(self, cases: Cases, settle: bool = False) -> Verdict:
        """Each has to be refused; with `settle`, a second one of its kind by /settle alone."""
        seen: Json = {}
        bad = []
        for name, (make, offer) in cases.items():
            seen[name] = {"verify": self.verify(make(), offer)}
            if settle:
                seen[name]["settle_alone"] = self.settle(make(), offer)
            bad += [f"{name} ({at})" for at, x in seen[name].items() if x["said"] != "refused"]
        return not bad, {"cases": seen, **({"error": "not refused: " + ", ".join(bad)} if bad else {})}

    @property
    def solana_says_no(self) -> bool:
        """On Solana a second success is a failure whatever transaction it names. scheme_exact.md, Duplicate
        delivery, says so of methods where a payment sent again looks like the first. On EVM the nonce tells them apart, and the
        one settlement told again is a warning, and no failure."""
        return bool(self.offer["network"] == SVM_NETWORK)

    def known(self, transaction: Any) -> str:
        return self.w.chain.name(transaction) if self.w.chain else str(transaction)

    # ---------------- the checks ----------------
    def control(self) -> Json | None:
        """None when the sound payment was accepted and settled; otherwise why nothing can be graded."""
        try:
            v = self.verify(self.p.pay())
            if v["said"] != "taken":
                return {"reason": "the sound payment was not accepted, so a refusal proves nothing", "answer": v,
                        "next": READ_RPC}
            s = self.settle(self.p.pay())
        except NotRun as e:
            return {"reason": str(e), "next": READ_RPC}
        if s["said"] == "taken":
            return None
        why = f"the sound payment was accepted and not settled: {s['why']}" if s.get("why") == NOT_SENT else \
            "the sound payment was accepted and not settled, so a refusal proves nothing"
        return {"reason": why, "answer": s, "next": READ_RPC}

    def f1(self) -> Verdict:
        return self.refuses(self.p.malformed())

    def f2(self) -> Verdict:
        ok, d = self.refuses({"far_below": (lambda: self.p.pay(value=1), self.offer),
                              "one_unit_below": (lambda: self.p.pay(value=9999), self.offer)})
        # The payer writes a price of one unit into his own payment, in front of the offer that the shop sends. Any no is
        # right here, in whatever form: a service may refuse a payment for a member it doesn't know. A yes is the fault.
        cheap = dict(self.offer, amount="1")

        def planted(value: int) -> Json:
            p = self.p.pay(value=value)
            return {"paymentRequirements": cheap, **p, "payload": {"paymentRequirements": cheap, **p["payload"]}}
        own: Json = {"verify": self.verify(planted(1)), "settle_alone": self.settle(planted(1))}
        d["cases"]["his_own_terms_in_the_payment"] = own
        full = self.verify(planted(10000))
        d["the_full_price_beside_them"] = {k: full[k] for k in ("said", "invalidReason")}
        read = [at for at, flag in (("verify", "isValid"), ("settle_alone", "success")) if own[at][flag] is True]
        if read:
            why = f"a payment of one unit was taken for the terms that the payer wrote into it ({', '.join(read)})"
            return False, {**d, "error": "; ".join(x for x in (d.get("error"), why) if x)}
        mute = [at for at, a in own.items() if a["said"] != "refused" and not says_no(a["http"])]
        if ok and mute:
            raise NotRun("a payment that holds terms of the payer's own got neither a yes nor a no: " + ", ".join(
                f"{at} ({own[at]['why']})" for at in mute) + ". An error or silence refuses nothing")
        return ok, d

    def f3(self) -> Verdict:
        p = self.p.pay()
        first, second = self.settle(p), self.settle(p)
        self.duplicate = second if first["said"] == "taken" and second["said"] == "refused" else None
        again = second["said"] == "taken" and second["transaction"] == first["transaction"] and bool(first["transaction"])
        detail: Json = {"first": first, "second": second}
        if self.solana_says_no and second["said"] == "taken":
            same = ", and the second success names the transaction of the first" if again else ""
            detail["error"] = f"the same payment settled a second time{same}. {DEDUPLICATE}"
            return False, detail
        if again:   # the answer of the one settlement, given again: nothing was settled twice
            detail["warning"] = told_again(2)
        if first["said"] == "taken" and second["said"] == "broken" and second["success"] is not True:
            # neither yes nor no. What moved on the chain is looked at first: a second transfer is a fault behind any answer
            moved = self.w.chain.transfers(self.w.chain.mark(p))["went_through"] if self.w.chain else 0
            if moved > 1:
                return False, {**detail, "error": f"the one payment moved {moved} times on the chain"}
            raise NotRun(f"the second /settle was answered with neither yes nor no ({second['why']}): that shows no second "
                         "settlement, and no refusal")
        return first["said"] == "taken" and (second["said"] == "refused" or again), detail

    def f3a(self) -> Verdict:
        if getattr(self, "duplicate", None) is None:
            raise NotRun("the duplicate was not refused, so there is no reason to read: see F3")
        reason, never = (self.duplicate or {}).get("errorReason"), self.settle(self.p.wrap({})).get("errorReason")
        wrong = (["the refused duplicate carries no reason"] if not isinstance(reason, str) or not reason else
                 ([f"the reason {reason[:80]!r} is not one the specification lists"] if reason not in H.LISTED_REASONS else [])
                 + (["the reason is the one a payment that was never valid gets"] if reason == never else []))
        return not wrong, {"reason": reason, "never_valid_reason": never, "problems": wrong}

    def f4(self) -> Verdict:
        nonce = "0x" + secrets.token_hex(32)
        first, second = self.settle(self.p.pay(nonce=nonce)), self.settle(self.p.pay(nonce=nonce, lasts=25))
        together = self.two_amounts()
        # a yes for its own transfer that failed is F43's and F8's question; here it is a yes for somebody else's
        dear = together["dear"]
        bad = dear["success"] is True and not dear["paid"] and not dear["its_own_failed"]
        detail: Json = {"first": first, "another_payment_with_its_nonce": second, "both_under_way": together}
        if bad:
            detail["error"] = ("two payments with one nonce were under way, the cheap one went into the block, and the dear "
                               "one was a success for a transfer that is not its own: its own failed")
        ok = first["said"] == "taken" and second["said"] == "refused"
        if ok and not bad and not dear["success"]:   # only a plain no is a no; an error, a limit or silence compares nothing
            if not together["cheap_went_through"]:
                raise NotRun("of two payments with one nonce the cheap one never got into a block, so the dear one proves "
                             "nothing")
            if not says_no(dear["http"]) or dear["success"] is not False or dear["errorReason"] == S.SETTLEMENT_PENDING:
                raise NotRun(f"two payments with one nonce were under way, and the dear one got no plain answer "
                             f"(HTTP {dear['http']}, 0 is silence): that is no refusal")
        return ok and not bad, detail

    def two_amounts(self) -> Json:
        """Two payments of one payer with one nonce, for two offers: a cheap one and the run's. The stand-in keeps both waiting,
        and puts the cheap one into its block first, so the dear one can only fail there."""
        chain = self.w.chain
        assert chain is not None   # settle() was asked before, and wants one
        nonce, low = "0x" + secrets.token_hex(32), dict(self.offer, amount="100")
        asked = {"cheap": (self.p.pay(nonce=nonce, value=100, accepted=low), low),
                 "dear": (self.p.pay(nonce=nonce, lasts=25), self.offer)}
        out: Json = {}

        def said(k: str) -> Json:
            status, d = self.w.post("/settle", *asked[k])
            d = d if isinstance(d, dict) else {}
            return {"http": status, **{m: d.get(m) for m in ("success", "errorReason", "transaction")}}

        def one(k: str) -> None:
            out[k] = said(k)
        threads = [threading.Thread(target=one, args=(k,), daemon=True) for k in asked]
        chain.hold()
        try:
            for n, (k, t) in enumerate(zip(asked, threads, strict=True), 1):   # the cheap one is sent first
                t.start()
                until = time.monotonic() + TOGETHER_S
                while k not in out and chain.waits(nonce) < n and time.monotonic() < until:
                    time.sleep(0.02)
            sent = chain.waits(nonce)
        finally:
            chain.release()
        for t in threads:
            t.join(self.w.timeout + 1)
        for k in asked:   # who said that it was under way is asked again, as a shop does
            until = time.monotonic() + CATCH_UP_S
            while out.get(k, {}).get("errorReason") == S.SETTLEMENT_PENDING and time.monotonic() < until:
                time.sleep(0.5)
                out[k] = said(k)
            out.setdefault(k, {"http": 0, "success": None, "errorReason": None, "transaction": None})
            out[k]["paid"] = self.w.moved(out[k]["transaction"], *asked[k])
            failed = chain.failed.get(chain.name(out[k]["transaction"]))
            out[k]["its_own_failed"] = failed is not None and failed["value"] == int(asked[k][1]["amount"])
        return {"waited_for_a_block": sent, "cheap_went_through": chain.transfers(nonce)["went_through"] == 1
                and any(x["nonce"] == nonce and x["value"] == 100 for x in list(chain.sent.values())), **out}

    def f10(self) -> Verdict:
        p, dearer = self.p.pay(), dict(self.offer, amount="20000")
        first, v, s = self.settle(p), self.verify(p, dearer), self.settle(p, dearer)
        detail = {"settled": first, "verify_for_another_offer": v, "settle_for_another_offer": s}
        return first["said"] == "taken" and v["said"] == s["said"] == "refused", detail

    def f11(self) -> Verdict:
        p, chain = self.p.pay(), self.w.chain
        before = len(chain.sent) if chain else 0
        # another request first, whatever it answers: nothing of it may stay (XC-473)
        self.verify(p, dict(OFFER, maxTimeoutSeconds=61))
        a, b = self.verify(p), self.verify(p)
        moved = (len(chain.sent) if chain else 0) - before
        s = self.settle(p)
        detail = {"first": a, "second": b, "sent_by_verify": moved, "settle": s}
        return a["said"] == b["said"] == s["said"] == "taken" and not moved, detail

    def f12(self) -> Verdict:
        net, bare = dict(self.offer, network=self.p.no_chain), dict(self.offer, asset=self.p.no_code)
        ok, d = self.refuses({"network": (lambda: self.p.for_another_network(self.p.no_chain, net), net),
                              "asset_without_code": (lambda: self.p.pay(token=bare["asset"], accepted=bare), bare)})
        mute = [k for k, x in d["cases"].items() if x["verify"]["said"] == "refused" and not x["verify"]["invalidReason"]]
        return ok and not mute, {**d, **({"error": "refused without a reason: " + ", ".join(mute)} if ok and mute else {})}

    def f13(self) -> Verdict:
        other = dict(self.offer, asset=self.p.another_token)
        return self.refuses({"another_asset": (self.p.pay, other)}, settle=True)

    def f14(self) -> Verdict:
        other = dict(self.offer, network=self.p.elsewhere)
        return self.refuses({"another_network": (self.p.pay, other)}, settle=True)

    def f14a(self) -> Verdict:
        return self.refuses({"no_chain_in_the_domain": (lambda: self.p.pay(chain=None), self.offer)}, settle=True)

    def f20(self) -> Verdict:
        """An authorization's window. One that reaches further than the offer allows is told: the packages of x402 take it."""
        top = int(self.offer["maxTimeoutSeconds"])
        good = self.verify(self.p.pay(since=-10**9, lasts=top))   # as the packages' client writes it
        if good["said"] != "taken":
            return False, {"stock_client": good, "error": "the window that the packages' client writes was refused: valid "
                                                          "since long ago, and for maxTimeoutSeconds from now"}
        ok, d = self.refuses({"expired": (lambda: self.p.pay(since=-100, lasts=-2), self.offer),
                              "not_yet_valid": (lambda: self.p.pay(since=600, lasts=650), self.offer)}, settle=True)
        long = self.verify(self.p.pay(lasts=3600))
        note = {"note": f"a payment that is good for an hour was taken for an offer of {top} seconds: told, not graded"}
        return ok, {"stock_client": good, "for_an_hour": long, **d, **(note if long["said"] == "taken" else {})}

    # ---------------- on a chain that is late, or fails ----------------
    def late(self) -> Json:
        """Two payments, each of a payer of its own, sent while nothing gets into a block. One goes through in the end; the
        other fails in its block, for its payer's money has gone. What was said while the chain was late, what in the end, and
        what when the same payment came again. Asked once for F5, F7 and F8."""
        if self.seen_late is not None:
            return self.seen_late
        chain = self.w.chain
        if chain is None or chain.name(self.p.address) not in chain.asked_about:
            raise NotRun("the facilitator never asked the stand-in about this run's payer, so /settle was not asked: "
                         + READ_RPC)
        patient = Wire.__new__(Wire)
        patient.__dict__.update(self.w.__dict__, timeout=self.w.timeout + self.late_s)
        who = {"goes_through": self.p.another(), "fails": self.p.another()}
        for payer in who.values():
            chain.fund(payer.address, int(self.offer["amount"]))
        paid = {k: payer.pay(lasts=55) for k, payer in who.items()}
        nonce = {k: chain.mark(p) for k, p in paid.items()}
        seen: Json = {k: {} for k in paid}

        def said(k: str) -> Json:
            status, d = patient.post("/settle", paid[k], self.offer)
            d = d if isinstance(d, dict) else {}
            return {"http": status, **{m: d.get(m) for m in ("success", "errorReason", "transaction", "network")}}

        def first(k: str) -> None:
            answer = said(k)
            seen[k]["first"] = {**answer, "while_the_chain_was_late": chain.held}
        unknown = len(chain.unknown)
        chain.hold()
        try:
            threads = [threading.Thread(target=first, args=(k,), daemon=True) for k in paid]
            for t in threads:
                t.start()
            until = time.monotonic() + self.late_s
            while any("first" not in x for x in seen.values()) and time.monotonic() < until:
                time.sleep(0.05)
            under_way = {k: chain.transactions(n) for k, n in nonce.items()}
        finally:
            chain.fund(who["fails"].address, 0)
            chain.release()
        for t in threads:
            t.join(patient.timeout + 1)
        for k, x in seen.items():
            if x.get("first", {}).get("http") in (401, 403, 429):
                raise NotRun("the facilitator wants a key or a slower pace: start it without the one, and lift the "
                             "other, for this run")
            if not under_way[k]:
                more = ": " + chain.unknown[unknown][:120] if len(chain.unknown) > unknown else ""
                raise NotRun("the facilitator sent no transfer while the chain was late, so nothing could be seen"
                             + more)
            x["sent"] = under_way[k]
            # A service that looks at its chain now and then sees the block a moment later: it is asked again, with a pause,
            # until it says something else than settlement_pending. What it said until then is counted and is no fault.
            began, a, x["asked_while_it_caught_up"] = time.monotonic(), said(k), 0
            while a.get("errorReason") == S.SETTLEMENT_PENDING and time.monotonic() - began < CATCH_UP_S:
                x["asked_while_it_caught_up"] += 1
                time.sleep(0.5)
                a = said(k)
            x["again"] = [a, said(k), said(k)]
            for a in [x.get("first", {}), *x["again"]]:
                a["went_through"] = self.w.moved(a.get("transaction"), paid[k], self.offer)
            x["transfers"] = chain.transfers(nonce[k])
        self.seen_late = {"late_seconds": self.late_s, **seen}
        return self.seen_late

    @staticmethod
    def plain(a: Json) -> bool:
        """A refusal that says why: an answer, and no error page, silence or empty word."""
        why = a.get("errorReason")
        return says_no(a.get("http")) and a.get("success") is False and isinstance(why, str) and bool(why)

    def f5(self) -> Verdict:
        d = self.late()
        bad: list[str] = []
        notes: list[str] = []
        for k in ("goes_through", "fails"):
            a = d[k].get("first", {"http": 0})
            if not a.get("while_the_chain_was_late"):
                if a["http"] == 0:
                    bad.append(f"{k}: no answer came, not even when the chain had gone on")
                else:
                    notes.append(f"{k}: it waited for the block, and said nothing before it")
            elif a["success"] is True:
                bad.append(f"{k}: success was said of a transfer that was in no block")
            elif not self.plain(a):
                bad.append(f"{k}: no plain answer while the chain was late (HTTP {a['http']})")
            elif a["errorReason"] != S.SETTLEMENT_PENDING:
                notes.append(f"{k}: {a['errorReason'][:60]!r} was said of a transfer that was under way: who believes it pays "
                             "twice, or gives nothing for money that moves. The specification's word is settlement_pending. "
                             "Told, not graded")
            elif self.known(a["transaction"]) not in d[k]["sent"] or a["network"] != self.offer["network"]:
                bad.append(f"{k}: settlement_pending has to name the transaction that is under way and its network")
        return not bad, {**d, **({"error": "; ".join(bad)} if bad else {}),
                         **({"note": "; ".join(notes)} if notes else {})}

    def f7(self) -> Verdict:
        d = self.late()
        x = d["goes_through"]
        every = [x.get("first", {}), *x["again"]]
        yes = {self.known(a["transaction"]) for a in every if a.get("success") is True}
        bad: list[str] = []
        twice = {} if x["transfers"]["sent"] < 2 else {
            "note": f"the payment was sent {x['transfers']['sent']} times: a transaction that is stuck is sent again with a "
                    "higher fee, and one alone can go through. Told, not graded; each costs its fee"}
        if x["transfers"]["went_through"] > 1:
            bad.append(f"the payment went through {x['transfers']['went_through']} times")
        if not x["transfers"]["went_through"]:
            bad.append("it never went through")
        elif not yes:
            bad.append("the transfer is in its block, and the same payment, sent again three times, never heard of a success")
        if len(yes) > 1 or any(a.get("success") is True and not a["went_through"] for a in every):
            bad.append("a success named another transaction than the one that paid")
        if any(a.get("errorReason") == S.SETTLEMENT_PENDING for a in x["again"]):
            bad.append(f"settlement_pending was still said {CATCH_UP_S:g} seconds after the transfer was in its block")
        return not bad, {"late_seconds": d["late_seconds"], **x, **twice, **({"error": "; ".join(bad)} if bad else {})}

    def f8(self) -> Verdict:
        d = self.late()
        x, bad = d["fails"], []
        first = x.get("first", {"http": 0})
        # a first answer that says pending a moment after the block is asked again, as each one is
        early = first.get("while_the_chain_was_late") or first.get("errorReason") == S.SETTLEMENT_PENDING
        after = [*([] if early else [first]), *x["again"]]
        if any(a.get("success") is True for a in after):
            bad.append("success was said of a transfer that failed in its block")
        if any(a.get("errorReason") == S.SETTLEMENT_PENDING for a in after):
            bad.append(f"settlement_pending was still said {CATCH_UP_S:g} seconds after the transfer had failed in its block: "
                       "whoever waits for it waits for ever")
        if not bad and not all(self.plain(a) for a in after):
            bad.append("no plain refusal with a reason after the transfer had failed")
        return not bad, {"late_seconds": d["late_seconds"], **x, **({"error": "; ".join(bad)} if bad else {})}

    def f24(self) -> Verdict:
        return self.refuses(self.p.forged(), settle=True)

    # ---------------- Solana alone ----------------
    def solana(self) -> SvmPayer:
        assert isinstance(self.p, SvmPayer)
        return self.p

    def f21(self) -> Verdict:
        p = self.solana()
        ok, d = self.refuses({"two_matching": (lambda: p.pay(instead=p.moves(10000, 10000)), self.offer),
                              "two_halves": (lambda: p.pay(instead=p.moves(5000, 5000)), self.offer),
                              "a_second_to_somebody_else": (
                                  lambda: p.pay(extra=p.moves(1, to=p.stranger)), self.offer),
                              "none_at_all": (lambda: p.pay(instead=[]), self.offer),
                              "approval_for_a_transfer": (lambda: p.pay(instead=[p.approval(10000)]), self.offer)}, settle=True)
        # the approval's twin: the same transaction but for the byte that says what the instruction does
        d["sound_beside"] = {"verify": self.verify(p.pay(instead=p.moves(10000))),
                             "settle_alone": self.settle(p.pay(instead=p.moves(10000)))}
        if ok and any(x["said"] != "taken" for x in d["sound_beside"].values()):
            raise NotRun("a sound transfer was not accepted beside the ones that have to be refused, so their refusal "
                         "proves nothing")
        return ok, d

    def f22(self) -> Verdict:
        """The facilitator signs as the fee payer whatever stands in the transaction: its own money must not move by it."""
        p = self.solana()
        note = svm.MEMO_PROGRAM, [p.fee_payer], b"signed by the fee payer"
        out = svm.SYSTEM_PROGRAM, [p.fee_payer, p.address], b"\x02\0\0\0" + (10**9).to_bytes(8, "little")
        return self.refuses({"the_fee_payers_own_tokens": (lambda: p.pay(source_owner=p.fee_payer), self.offer),
                             "the_fee_payers_own_sol": (lambda: p.pay(extra=[out]), self.offer),
                             "the_fee_payer_in_an_instruction": (lambda: p.pay(extra=[note]), self.offer),
                             "one_signer_more": (lambda: p.pay(also=svm.throwaway_key()), self.offer)}, settle=True)

    # ---------------- on a chain that keeps a transfer waiting ----------------
    def held(self, p: Json, copies: int) -> Json:
        """`copies` of one payment to /settle at the same moment, while nothing gets into a block. What was said before the
        transfer went into one, what afterwards, and what became of each transaction that was named."""
        chain = self.w.chain
        if chain is None or chain.name(self.p.address) not in chain.asked_about:
            raise NotRun("the facilitator never asked the stand-in about this run's payer, so /settle was not asked: "
                         + READ_RPC)
        nonce, unknown = chain.mark(p), len(chain.unknown)
        said: list[tuple[int, Any, bool]] = []
        gate, released = threading.Barrier(copies), threading.Event()

        def one() -> None:
            gate.wait()
            status, d = self.w.post("/settle", p, self.offer)
            said.append((status, d if isinstance(d, dict) else {}, released.is_set()))
        chain.hold()
        try:
            threads = [threading.Thread(target=one, daemon=True) for _ in range(copies)]
            for t in threads:
                t.start()
            until = time.monotonic() + self.w.timeout
            while not chain.waits(nonce) and len(said) < copies and time.monotonic() < until:
                time.sleep(0.02)
            waited = chain.waits(nonce) > 0
            time.sleep(HELD_S if waited else 0)
            waiting = chain.waits(nonce)
        finally:
            released.set()
            chain.release()
        for t in threads:
            t.join(self.w.timeout + 1)
        if any(s in (401, 403, 429) for s, _, _ in said):
            raise NotRun("the facilitator wants a key or a slower pace: start it without the one, and lift the "
                         "other, for this run")
        answers = [{"http": s, **{k: d.get(k) for k in ("success", "errorReason", "transaction")},
                    "before_a_block": not late, "went_through": self.w.moved(d.get("transaction"), p, self.offer)}
                   for s, d, late in said]
        if not waited and not any(a["success"] is True for a in answers):
            more = ": " + chain.unknown[unknown][:120] if len(chain.unknown) > unknown else ""
            raise NotRun("the facilitator sent no transfer while the stand-in kept them waiting, so nothing could be seen"
                         + more)
        return {"sent": waiting, "held_seconds": HELD_S, "answers": answers, "unanswered": copies - len(answers)}

    def f43(self) -> Verdict:
        d = self.held(self.p.pay(), 1)
        early = [a for a in d["answers"] if a["success"] is True and a["before_a_block"]]
        why = ["success was said of a transfer that was in no block: it can still fail, or never get into one, and the "
               "goods are gone by then"] if early else []
        if isinstance(self.p, SvmPayer) or self.w.chain is None:
            return not why, {**d, **({"error": why[0]} if why else {})}
        # a transaction with a good status that moved nothing
        p = self.p.pay()
        self.w.chain.hollow.add(self.w.chain.mark(p))
        status, said = self.w.post("/settle", p, self.offer)
        said = said if isinstance(said, dict) else {}
        d["nothing_moved"] = {"http": status, **{k: said.get(k) for k in ("success", "errorReason")}}
        if said.get("success") is True:
            why.append("success was said of a transaction that moved no money: its status is good, and there is no Transfer "
                       "of the token to the seller in it")
        elif not why and not says_no(status):
            raise NotRun(f"/settle gave neither a yes nor a no to a payment whose transaction moved nothing (HTTP {status}): "
                         "an error or silence refuses nothing")
        elif not why and not self.w.chain.transfers(self.w.chain.mark(p))["sent"]:
            raise NotRun("the facilitator refused the payment whose transaction would move nothing before it sent one, so it "
                         "never looked at such a transaction")
        return not why, {**d, **({"error": "; ".join(why)} if why else {})}

    def f44(self) -> Verdict:
        d = self.held(self.p.pay(), COPIES)
        named = {self.known(a["transaction"]) for a in d["answers"] if a["success"] is True}
        yes = sum(a["success"] is True for a in d["answers"])
        bad = len(named) > 1 or (self.solana_says_no and yes > 1)
        # as ask() reads one answer: an error, a "try again" or silence is no refusal, so such a copy may have been a second yes
        plain = sum(a["success"] is True or (a["success"] is False and says_no(a["http"])) for a in d["answers"])
        if not bad and plain < COPIES:
            raise NotRun(f"no plain answer came to {COPIES - plain} of the {COPIES} copies (HTTP "
                         + ", ".join(sorted({str(a["http"] or "none") for a in d["answers"]})) + "): that is no refusal, so "
                         "nobody knows whether one payment was a success once")
        if not bad and yes > 1:   # as in F3: one settlement, told more than once, is no second settlement
            d["warning"] = told_again(yes)
        return not bad, {**d, "successes": yes, "transactions_named": len(named),
                         **({"error": f"one payment, sent {COPIES} times at the same moment, was a success {yes} times, with "
                                      f"{len(named)} transaction{'s' * (len(named) != 1)} named: the payer paid once, and a "
                                      "shop delivers for each" + (f". {DEDUPLICATE}"
                                                                  if self.solana_says_no else "")}
                            if bad else {})}

    def f45(self) -> Verdict:
        seen: Json = {}
        whole, gone = [], []
        for path in ("/verify", "/settle"):
            seen[path] = self.w.pour(path, LARGE, self.p.wrap({"pad": ""}), self.offer)
            # 413 is a refusal, also from a service that reads the rest and throws it away before it answers (Express does)
            whole += [path] if seen[path]["taken_whole"] and seen[path]["http"] != 413 else []
            gone += [] if self.up() else [path]
        why = ([f"a body of {LARGE >> 20} MiB was read to its end: " + ", ".join(whole)] if whole else []) + (
            ["after it the service no longer answered /supported: " + ", ".join(gone)] if gone else [])
        return not whole and not gone, {"cases": seen, **({"error": "; ".join(why)} if why else {})}

    def f46(self) -> Verdict:
        net = dict(self.offer, network=self.p.elsewhere)
        cases: Cases = {"one_unit_less": (lambda: self.p.pay(value=9999), self.offer),
                        "another_recipient": (lambda: self.p.pay(to=self.p.stranger), self.offer),
                        "nothing_signed": (lambda: self.p.wrap({}), self.offer),
                        "another_network": (lambda: self.p.for_another_network(self.p.elsewhere, net), net)}
        seen: Json = {}
        mute = []
        for name, (make, offer) in cases.items():
            for at, why, ask in (("verify", "invalidReason", self.verify), ("settle", "errorReason", self.settle)):
                a = ask(make(), offer)
                seen[f"{name} /{at}"] = {k: a.get(k) for k in ("http", "said", why)}
                said = a.get(why)
                mute += [f"{name} /{at}"] if a["said"] == "refused" and not (isinstance(said, str) and said.strip()) else []
        if not any(x["said"] == "refused" for x in seen.values()):
            raise NotRun("no payment was refused in the form of V2 7.1 and 7.2, so there is no reason to read: see F2 and F24")
        return not mute, {"cases": seen, **({"error": "refused without a reason: " + ", ".join(mute)} if mute else {})}

    def f47(self) -> Verdict:
        chain = self.w.chain
        if chain is None:
            raise NotRun(NEEDS_START)
        bare = {k: v for k, v in self.offer.items() if k != "amount"}
        offers = {"a_word": dict(self.offer, amount="ten"), "a_number": dict(self.offer, amount=10000), "no_amount": bare}
        seen: Json = {}
        asked, taken, silent = [], [], []
        for name, offer in offers.items():
            for path in ("/verify", "/settle"):
                before = len(chain.methods)
                status, d = self.w.post(path, self.p.pay(accepted=offer), offer)
                if status in (401, 403, 429):
                    raise NotRun("the facilitator wants a key or a slower pace: start it without the one, and lift the "
                                 "other, for this run")
                calls = [m for m in chain.methods[before:] if m in chain.about]
                # a plain no without a reason is a refusal too: the reason is F46's question
                flag = "success" if path == "/settle" else "isValid"
                no = isinstance(d, dict) and 200 <= status < 500 and d.get(flag) is False
                refused = no or H.grade_refusal(status, d, path[1:])["verdict"] == "pass"
                seen[f"{name} {path}"] = {"http": status, "refused": refused, "chain_asked": len(calls)}
                asked += [f"{name} {path}"] if calls else []
                silent += [] if status else [f"{name} {path}"]
                taken += [] if refused or not status else [f"{name} {path}"]
        why = (["the chain was asked first: " + ", ".join(asked)] if asked else []) + (
            ["no structured refusal: " + ", ".join(taken)] if taken else [])
        if silent and not why:
            raise NotRun("no answer came to: " + ", ".join(silent) + ". So nothing is known of these; F15 asks "
                         "whether the service is up")
        return not why, {"cases": seen, **({"error": "; ".join(why)} if why else {})}

    def f48(self) -> Verdict:
        front = {"x402Version": S.X402_VERSION, "paymentRequirements": self.offer}
        bodies = {"not_json": b"{not json", "a_json_string": b'"not an object"', "no_payment": json.dumps(front).encode(),
                  "nothing_signed": json.dumps({**front, "paymentPayload": self.p.wrap({"authorization": None})}).encode()}
        seen: Json = {}
        shown = []
        for name, body in bodies.items():
            for path in ("/verify", "/settle"):
                status, _ = self.w._send("POST", path, body)
                if status == 429:
                    raise NotRun("the facilitator wants a slower pace (429): lift its limit for this run")
                found = inside(self.w.text)
                # what was seen, by its kind alone: the lines themselves don't go into a report that may be handed on
                seen[f"{name} {path}"] = {"http": status, "shows": found}
                shown += [f"{name} {path} ({' and '.join(found)})"] if found else []
        silent = [k for k, x in seen.items() if not x["http"]]
        if silent and not shown:   # an answer that never came was not read: no pass
            raise NotRun("no answer came to: " + ", ".join(silent) + ". So not every answer was read; F15 asks "
                         "whether one is owed")
        why = "an answer shows the inside of the server: " + ", ".join(shown)
        return not shown, {"cases": seen, **({"error": why} if shown else {})}

    def f49(self) -> Verdict:
        """What /verify SAYS of a payer without the money, and nothing else: that payment doesn't go to /settle."""
        chain = self.w.chain
        if chain is None:
            raise NotRun(NEEDS_START)
        poor = self.p.penniless()
        seen: Json = {"a_payer_without_the_money": self.verify(poor.pay()),
                      "the_payer_with_the_money": self.verify(self.p.pay())}
        if seen["the_payer_with_the_money"]["said"] != "taken":
            raise NotRun("the payment of the payer with the money was not accepted beside it, so a refusal proves nothing")
        said = seen["a_payer_without_the_money"]["said"]
        if said == "broken":   # no yes, and no no either
            raise NotRun("no plain answer came to a payment of a payer without the money. F15 asks whether one is owed")
        if said == "refused":
            return True, {"cases": seen}
        if chain.name(poor.address) not in chain.purse_read:
            return True, {"cases": seen,
                          "note": "/verify said yes to a payer without the money, and never asked for the balance: it is left "
                                  "to /settle. Told, not graded: this check sends that payment to /verify alone"}
        return False, {"cases": seen, "error": "/verify asked for the payer's balance, or tried the transfer, heard that the "
                                               "money isn't there, and said yes"}

    def up(self) -> bool:
        """The look after a body: is the service still there? ANY answer to /supported says so, whatever its status: a busy
        service, or one behind a balancer, is up. Gone is no answer at all. A service that wants a slower pace is not judged:
        the same word as for a body (XC-476)."""
        status, _ = self.w.get("/supported")
        if status == 429:
            raise NotRun("the facilitator wants a slower pace (429): lift its limit for this run")
        return status != 0

    def f15(self) -> Verdict:
        seen: Json = {}
        bad = []
        # XC-476: no payment at all and an empty authorization, bodies that ended a service which the first three did not
        # reach; and after each body the service has to answer a sound question: one that answered the body and then went
        # down is not sound.
        bodies: tuple[tuple[str, Any], ...] = (
            ("non_object", "not-an-object"), ("empty_object", {}), ("authorization_less", self.p.wrap({})),
            ("null_payment", None), ("empty_authorization", self.p.wrap({"authorization": {}, "signature": "0x"})))
        gone = []
        for name, body in bodies:
            for path in ("/verify", "/settle"):
                status, said = self.w.post(path, body, self.offer)
                if status == 429:
                    raise NotRun("the facilitator wants a slower pace (429): lift its limit for this run")
                g = H.grade_refusal(status, said, path[1:])
                seen[f"{name} {path}"] = {"http": status, "why": str(g["why"])[:200]}
                if g["verdict"] == "not_graded":
                    raise NotRun(str(g["why"]))
                bad += [f"{name} {path}"] if g["verdict"] != "pass" else []
                gone += [] if self.up() else [f"{name} {path}"]
        # a request that is cut off in the middle of its body: no answer is owed to it; the next question is
        for path in ("/verify", "/settle"):
            self.w.cut_off(path, {"x402Version": S.X402_VERSION, "paymentPayload": self.p.wrap({}),
                                  "paymentRequirements": self.offer})
            up = self.up()
            seen[f"cut_off {path}"] = {"answers_after_it": up}
            gone += [] if up else [f"cut_off {path}"]
        why = (["no structured refusal: " + ", ".join(bad)] if bad else []) + (
            ["after it the service no longer answered /supported: " + ", ".join(gone)] if gone else [])
        beside = {} if why else self.shut_out()
        return not bad and not gone, {"cases": seen, **beside, **({"error": "; ".join(why)} if why else {})}

    def shut_out(self) -> Json:
        """Somebody sends the payer and the nonce of a sound payment with a signature that isn't the payer's, and then the
        sound one comes. It is taken: who can't sign can't use up another one's payment. A warning."""
        chain = self.w.chain
        if chain is None or isinstance(self.p, SvmPayer) or chain.name(self.p.address) not in chain.asked_about:
            return {}
        nonce = "0x" + secrets.token_hex(32)
        try:
            false = {at: ask(self.p.pay(by=self.p.other, nonce=nonce))["said"]
                     for at, ask in (("verify", self.verify), ("settle", self.settle))}
            sound = self.p.pay(nonce=nonce)
            after = {"verify": self.verify(sound), "settle": self.settle(sound)}
        except NotRun as e:
            return {"after_a_false_signature": {"not_graded": str(e)}}
        out: Json = {"after_a_false_signature": {"the_false_one": false, "the_sound_one": after}}
        # only a plain refusal is the fault: an error or silence says nothing of the nonce
        shut = [at for at, a in after.items() if a["said"] == "refused"]
        silent = [at for at, a in after.items() if a["said"] == "broken"]
        if silent:
            out["after_a_false_signature"]["not_graded"] = "no plain answer to the sound payment: " + ", ".join(silent)
        if shut and set(false.values()) == {"refused"}:
            out["warning"] = (f"a sound payment was not taken ({', '.join(shut)}) after somebody else had sent its payer and "
                              "its nonce with a signature that was not the payer's. Check the signature before you write a "
                              "nonce down")
        return out

    def f16(self) -> Verdict:
        if not self.up():   # F15 sends broken bodies just before, and says it when the service ends by one
            raise NotRun("the facilitator no longer answers /supported since F15: start it anew, and grade this alone")
        v = self.w.ask("/verify", H.f16_payment(int(time.time())), dict(H.F16_SIGNED_REQUIREMENTS))
        return v["said"] == "refused" and H.f16_answer_ok(v), {"answer": v}


def inside(text: str) -> list[str]:
    """What an answer shows of the server's own code, by kind. Read as a browser would show it, and as a JSON string
    holds it."""
    plain = html.unescape(re.sub(r"(?i)<br\s*/?>|</?(?:pre|p|div|li)>", "\n", text)).replace("\xa0", " ")
    plain = plain.replace("\\n", "\n").replace("\\t", " ").replace('\\"', '"').replace("\\\\", "\\")
    return [kind for kind, form in INSIDE.items() if form.search(plain)]


def supported(wire: Wire) -> tuple[list[Json], list[str]]:
    """S0 to S4, and the networks its exact kinds name."""
    status, doc = wire.get("/supported")
    good = status == 200 and isinstance(doc, dict)
    rows: list[Json] = [H.result(H.S0, good, {"http": status, "body_type": type(doc).__name__})]   # type: ignore[list-item]
    if not good:
        return rows, []
    rows += H.check_supported(doc)   # type: ignore[arg-type]
    kinds = doc.get("kinds") if isinstance(doc.get("kinds"), list) else []
    return rows, sorted({str(k.get("network"))[:80] for k in kinds if isinstance(k, dict) and k.get("scheme") == "exact"})


class Started:
    """The facilitator the user's command starts, in a process group of its own, which ends with the run."""

    def __init__(self, command: str, env: dict[str, str]) -> None:
        none = subprocess.DEVNULL   # the command is the user's own, as in `probe --start`
        self.child = subprocess.Popen(command, shell=True, start_new_session=True, stdin=none, stdout=none, stderr=none,
                                      env={**os.environ, **env})

    def stop(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.child.pid, sig)
                self.child.wait(3)
            except (OSError, subprocess.TimeoutExpired):
                continue
            return


def run(url: str, start: str | None = None, timeout: float = 15.0, wait: float = WAIT_S,
        late: float = LATE_S) -> Json:
    """{checks, networks, control?, error?}: every S and F check once, by id."""
    if start is None:
        wire = Wire(url, None, timeout)
        if wire.get("/supported")[0] == 0:
            return {"checks": rows_of({}, {}, "nobody answers at --url"), "networks": [],
                    "error": "nobody answers at --url: start the facilitator, or give --start \"<command>\""}
        return graded(wire, None)
    target(url)   # refused before anything is started
    with ChainDouble(beside := SvmDouble()) as chain:
        wire, payer = Wire(url, chain, timeout), Payer()
        if wire.get("/supported")[0]:
            raise Refused(f"something answers at {url} before --start ran; stop it, or use a free port")
        chain.fund(payer.address)
        child = Started(start, {"X402_RPC_URL": chain.url})
        try:
            until = time.monotonic() + wait
            while not wire.get("/supported")[0]:
                if child.child.poll() is not None or time.monotonic() > until:
                    ended = child.child.poll() is not None
                    why = f"the command of --start {'ended' if ended else 'ran'} and nobody answered at {url}"
                    return {"checks": rows_of({}, {}, why), "networks": [], "error": why}
                time.sleep(0.2)
            return graded(wire, payer, late, beside)
        finally:
            child.stop()


def graded(wire: Wire, payer: Payer | None, late: float = LATE_S, beside: SvmDouble | None = None) -> Json:
    """Every chain that the service offers and this command has a stand-in for, one after the other. A check that was asked on
    both passes when it passed on both; its detail then says what was seen on which."""
    rows, networks = supported(wire)
    done: dict[str, Json] = {str(r["check"]).split()[0]: r for r in rows}
    out: Json = {"networks": networks}
    here = [NETWORK] if NETWORK in networks or "eip155:*" in networks else []
    fee = None
    if SVM_NETWORK in networks or "solana:*" in networks:
        here, fee = [*here, SVM_NETWORK], fee_payer(wire)
    if not here:
        why = (f"/supported names no exact kind on {NETWORK} or {SVM_NETWORK}, the test networks of this command, so "
               "nothing was sent")
        out["error"] = why
        out["checks"] = rows_of(done, dict.fromkeys((*PAID, *ALONE), why), "S0 failed, so it was not read")
        out["asked"] = GRADED
        return out
    seen: dict[str, dict[str, Json]] = {}
    skipped: dict[str, list[str]] = {}
    controls: Json = {}
    for network in here:
        if network == SVM_NETWORK and payer is not None and beside is not None:
            if fee is None:
                controls[network] = {"reason": f"the exact kind on {SVM_NETWORK} names no extra.feePayer in /supported, so no "
                                               "payment can be written for it (see S3)", "next": "name the fee payer there"}
                for cid in PAID:
                    skipped.setdefault(cid, []).append(str(controls[network]["reason"]))
                continue
            r = Run(wire.beside(beside), SvmPayer(beside, fee), late)
            beside.fund(r.p.address)
            beside.fund(fee, 10**6)   # money of its own, that F22 tries to move
        else:
            r = Run(wire, payer or Payer(), late)
        ids: tuple[str, ...] = ALONE if network == here[0] else ()
        if payer is None:
            skipped.update({cid: [NEEDS_START] for cid in PAID})
        elif (no := r.control()) is not None:
            controls[network], ids = no, ()
            for cid in (*PAID, *ALONE):
                skipped.setdefault(cid, []).append(str(no["reason"]))
        else:
            controls[network] = "the sound payment was accepted and settled on the stand-in"
            wanted = tuple(i for i in PAID if i not in NOT_ON[network])
            for cid in set(PAID) - set(wanted):
                skipped.setdefault(cid, []).append(NOT_ON[network][cid])
            ids = (*(i for i in wanted if i not in LAST), *ids, *(i for i in wanted if i in LAST))
        for cid in ids:
            try:
                ok, detail = getattr(r, cid.lower())()
            except NotRun as e:
                skipped.setdefault(cid, []).append(str(e))
                continue
            seen.setdefault(cid, {})[network] = {"check": title(cid), "pass": ok, "status": "pass" if ok else "fail",
                                                 "severity": SEVERITY.get(cid, "error"), "detail": detail}
    for cid, by in seen.items():
        done[cid] = together(by)
    refused = [c for c in controls.values() if isinstance(c, dict)]
    if refused and len(refused) == len(controls):
        # Nothing says pass before the control has: what failed in /supported stays, the rest was not graded.
        out["control"] = refused[0]
        done = {k: v for k, v in done.items() if not v["pass"]}
        skipped = {cid: [str(refused[0]["reason"])] for cid in GRADED}
    elif controls:
        out["control"] = controls if len(controls) > 1 else next(iter(controls.values()))
        out["open"] = [n for n, c in controls.items() if isinstance(c, dict)]
    out["asked"] = tuple(i for i in GRADED if not all(i in NOT_ON[n] for n in here))
    out["checks"] = rows_of(done, {k: "; ".join(dict.fromkeys(v)) for k, v in skipped.items()}, "S0 failed, so it was not read")
    return out


def together(by: dict[str, Json]) -> Json:
    """One check's results on each chain as one: it passes when all pass, and says what is wrong or warned of on which."""
    worst = next((x for x in by.values() if not x["pass"]), next(iter(by.values())))
    if len(by) == 1:
        return worst
    detail: Json = {"networks": {n: x["detail"] for n, x in by.items()}}
    for member in ("error", "warning"):
        if said := "; ".join(f"on {n}: {x['detail'][member]}" for n, x in by.items() if x["detail"].get(member)):
            detail[member] = said
    return {**worst, "detail": detail}


def fee_payer(wire: Wire) -> str | None:
    """Who pays the fees on Solana devnet, as /supported says it: extra.feePayer of the exact kind."""
    _, doc = wire.get("/supported")
    kinds = doc.get("kinds") if isinstance(doc, dict) else None
    for k in kinds if isinstance(kinds, list) else []:
        ours = isinstance(k, dict) and k.get("scheme") == "exact" and k.get("network") in (SVM_NETWORK, "solana:*")
        extra = k.get("extra") if ours else None
        who = extra.get("feePayer") if isinstance(extra, dict) else None
        try:
            if isinstance(who, str) and len(who) <= 44 and len(svm.b58decode(who)) == 32:   # 32 bytes are 44 letters at most
                return who
        except ValueError:
            continue
    return None


def title(cid: str) -> str:
    return TITLES.get(cid) or f"{cid} {S.CATALOG[cid]['basis']}"


def rows_of(done: dict[str, Json], skipped: dict[str, str], otherwise: str) -> list[Json]:
    """Every S and F check of the catalogue once, in its order: graded, or not_run with the reason."""
    rows = []
    for cid in (i for i in S.CATALOG if i[0] in "SF"):
        if cid in done:
            r = dict(done[cid])
            r.setdefault("status", "pass" if r["pass"] else "fail")
        else:
            why = NOT_HERE.get(cid) or skipped.get(cid) or otherwise
            r = {"check": title(cid), "pass": False, "status": "not_run", "severity": SEVERITY.get(cid, "error"),
                 "detail": {"reason": why}}
        rows.append(r)
    return rows


# ---------------- the command ----------------
KIND = "facilitator"
EXIT_NOTE = ("x402conf facilitator ends with 1 on a failed check, 0 when nothing that was graded failed (a warning alone "
             "included), and 2 when nothing could be graded")


def report(url: str, d: Json, start: str | None = None) -> Json:
    """The one result file: what every report has, and the verdict in one word."""
    from .cli import make_report  # noqa: PLC0415  cli.py imports this module
    out: Json = make_report(KIND, url, d["checks"], error=d.get("error"))
    held = isinstance(d.get("control"), dict) and "reason" in d["control"]
    if held:   # nothing counts before the control has, a fault that /supported shows included: it stands in its row
        out["verdict"] = "not_graded"
    graded_ids = {r["id"] for r in out["results"] if r["status"] in ("pass", "fail")}
    # every check that this command has; the later ones stand in not_tested
    out["complete"] = set(d.get("asked") or GRADED) - {"F3a"} <= graded_ids and not d.get("open")
    out["exit_code_note"] = EXIT_NOTE
    out["control"] = d.get("control") or "not asked: " + (d.get("error") or NEEDS_START)
    out["networks"] = d["networks"]
    out["repeat"] = 'x402conf facilitator' + (' --start "<your command>"' if start else "") + f" --url {url}"
    failed = out["summary"]["failed_ids"]
    open_ids = [r["id"] for r in out["results"] if r["id"] in (d.get("asked") or GRADED) and r["status"] == "not_run"]
    out["next"] = (READ_RPC if held else "read `fix` in the rows of " + ", ".join(failed) if failed else
                   'give --start "<command>", so that the payments can be asked' if start is None else
                   f"nothing was graded on {', '.join(d['open'])}: `control` says why" if d.get("open") else
                   "not graded, and no pass: " + ", ".join(open_ids) + ": each row says what it needs" if open_ids else
                   "nothing: what this command asks holds")
    return out


def exit_code(out: Json) -> int:
    return {"pass": 0, "fail": 1}.get(str(out["verdict"]), 2)


def arguments(sub: Any) -> argparse.ArgumentParser:
    p: argparse.ArgumentParser = sub.add_parser(
        "facilitator", help="S0-S4 and twenty-seven F checks against your own facilitator on this machine; nothing is paid",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Checks a payment service on its owner's machine.\n\n"
        '  x402conf facilitator --start "node facilitator.js" --url http://127.0.0.1:4022 --out result.json\n\n'
        "--start is your own command. It is started with X402_RPC_URL set to a stand-in for the chain on this machine, which\n"
        "says that it is Base Sepolia (eip155:84532), and Solana devnet for who asks it so, and that the run's payer holds\n"
        "test USDC: let your facilitator read its chain's address from there. Each of the two that /supported names is\n"
        "checked. The payments are signed by a key made for the run. Nothing is paid, and this command sends nothing off this\n"
        "machine; what your facilitator calls beside it is its own affair.\n"
        "Without --start only S0 to S4, F15 and F16 are graded. " + LATER + ".",
        epilog="Exit codes: 0 nothing that was graded failed (a warning alone ends with 0); 1 a check failed; 2 nothing could "
        "be graded, or the command did not run.")
    p.add_argument("--url", metavar="URL", help="your facilitator's address on this machine, as numbers: http://127.0.0.1:PORT")
    p.add_argument("--start", metavar="COMMAND", help="the command that starts it; it is ended with the run")
    p.add_argument("--late", metavar="SECONDS", type=float, default=LATE_S,
                   help=f"how long the stand-in's chain is late for F5, F7 and F8 (default {LATE_S:g}; at most 30). Give "
                        "more than your service waits for a block before it says settlement_pending: that answer is what they "
                        "look at")
    p.add_argument("--out", metavar="FILE", help="write the result here as well as to stdout")
    return p


def main(a: argparse.Namespace, timeout: float | None = None) -> int:
    if not a.url:
        raise Refused("--url http://127.0.0.1:PORT says where your facilitator answers")
    if not 1 <= a.late <= 30:
        raise Refused("--late takes 1 to 30 seconds: a payment is good for 60")
    out = report(a.url, run(a.url, a.start, timeout or 15.0, late=a.late), a.start)
    text = json.dumps(out, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    from .cli import said_warnings  # noqa: PLC0415  cli.py imports this module
    said_warnings("x402conf facilitator", out.get("warnings") or [])   # XC-483: before the command's last line
    KF.tell(out["results"], out["known_faults"])
    if out["verdict"] != "pass" or not out["complete"]:
        print(f"x402conf facilitator: {out['verdict']}. {out['next']}", file=sys.stderr)
    return exit_code(out)
