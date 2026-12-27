"""Every shop under examples/, found by walking the folder and started as it stands: the first answer of /settle is lost, the
money has moved, and from then on /verify refuses the payment as used. No answer to that payment may carry a new offer. A
new folder is red until it is started here or named with its reason; a shop that doesn't start is red, never skipped."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tests.test_payment_record import NETWORK, free_port, payment_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "examples")
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "x402conf-examples")
# folder -> the file with the guard's one call
SHOPS = {"express": "server.mjs", "hono": "server.mjs", "next": "app/api/paid/route.js", "fastapi": "server.py",
         "flask": "server.py", "go": "main.go"}
# the shops with a guard of their own against the same payment header twice, and how it is taken out; the others need none
ONE_HEADER = {
    "fastapi": r"(?ms)^    # The same payment header twice.*?, 400\)\n",
    "flask": r"(?m)^app\.wsgi_app = one_payment.*\n",
    "go": r"(?ms)^\t// The same payment header twice.*?^\t\}\)\n",
}
# keepOpen gives back the client and an error; so does what stands in its place when the guard is taken out
GO_BARE = """
func unguarded(c x402.FacilitatorClient, _ ...string) (x402.FacilitatorClient, error) { return c, nil }
"""
# the shops whose guard keeps a file by itself, open-payments.jsonl in the working directory
KEEP_A_FILE = ("fastapi", "flask", "go")
NO_SHOP = {
    "buyer": "it buys: tests/test_buyer_example.py",
    "payment-record": "a record of its own, which does more: tests/test_payment_record.py",
    "python": "the packages as the compatibility matrix measures them; each file's head says that it is no shop to copy",
    "advertised": "a list of what a seller advertises, for P17: it answers the unpaid request alone and never asks /settle",
}


class Service:
    """The money moves with the first /settle, whose answer is dropped; then /verify refuses and /settle names a duplicate."""

    def __init__(self) -> None:
        self.settled = 0
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None: ...

            def say(self, v: Any) -> None:
                body = json.dumps(v).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                kind = {"x402Version": 2, "scheme": "exact", "network": NETWORK}
                self.say({"kinds": [kind], "extensions": [], "signers": {}})

            def do_POST(self) -> None:
                asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
                payer = asked["paymentPayload"]["payload"]["authorization"]["from"]
                if self.path.endswith("/verify"):
                    return self.say({"isValid": True, "payer": payer} if not service.settled else
                                    {"isValid": False, "invalidReason": "nonce_already_used", "payer": payer})
                service.settled += 1
                if service.settled == 1:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return None
                return self.say({"success": False, "errorReason": "duplicate_settlement", "transaction": "",
                                 "network": NETWORK})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def run(*argv: str, cwd: str) -> str:
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    if p.returncode:
        raise AssertionError(f"{' '.join(argv)}: rc {p.returncode}\n{(p.stdout + p.stderr)[-3000:]}")
    return p.stdout


def installed(kind: str) -> str:
    """The folder with the pinned packages of a Next or Python shop, made once for each set of pins."""
    from x402conf.parity.runner import kept_venv  # noqa: PLC0415
    pins = os.path.join(HERE, kind, "package-lock.json" if kind == "next" else "requirements.txt")
    with open(pins, "rb") as f:
        mark = hashlib.sha256(f.read()).hexdigest()[:12]
    where = os.path.join(CACHE, f"{kind}-{mark}" + ("" if kind == "next" else f"-{sys.version_info[0]}.{sys.version_info[1]}"))
    if kind == "next":
        if not os.path.exists(os.path.join(where, "node_modules", ".package-lock.json")):
            os.makedirs(where, exist_ok=True)
            for n in ("package.json", "package-lock.json"):
                shutil.copy(os.path.join(HERE, kind, n), where)
            run("npm", "ci", "--no-audit", "--no-fund", cwd=where)
        return where
    return kept_venv(where, ["-r", pins], ROOT)


@contextlib.contextmanager
def shop(kind: str, service: Service, guarded: bool, one_header: bool = True, folder: str | None = None,
         keeps: str | None = None) -> Iterator[str]:
    """The shop in a copy of its folder, with or without the guard's one call, and with or without the refusal of a payment
    header that comes twice; gives back its paid address. `folder`: started there and left there, for a second start.
    `keeps`: X402_OPEN_PAYMENTS; without it the shop has its own default, in its own folder."""
    d, port, path = folder or tempfile.mkdtemp(prefix=f"x402-{kind}-"), free_port(), "/paid"
    if kind == "next":   # its packages must lie in the folder itself
        shutil.rmtree(d)
        d, path = installed(kind), "/api/paid"
        shutil.rmtree(os.path.join(d, ".next"), True)
    shutil.copytree(os.path.join(HERE, kind), d, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns("node_modules", ".venv", ".next", "parity", "quickstart-*", "__pycache__",
                                                  "open-payments.jsonl*"))
    if not guarded:
        file = os.path.join(d, SHOPS[kind])
        with open(file, encoding="utf-8") as f:
            bare = "unguarded(" if kind == "go" else "("
            text, n = re.subn(r"\b(?:keepOpen|keep_open)\((?=new |HTTP|x402http)", bare, f.read())
        assert n == 1, f"{file}: the guard stands around the client {n} times, not once"
        with open(file, "w", encoding="utf-8") as f:
            f.write(re.sub(r"(?m)^(?:from open_payments import|import \{ keepOpen).*\n", "", text))
            f.write(GO_BARE if kind == "go" else "")
    if not one_header:
        file = os.path.join(d, SHOPS[kind])
        with open(file, encoding="utf-8") as f:
            text, n = re.subn(ONE_HEADER[kind], "", f.read())
        assert n == 1, f"{file}: the refusal of a second header stands there {n} times, not once"
        with open(file, "w", encoding="utf-8") as f:
            f.write(text)
    if kind in ("express", "hono"):
        os.symlink(os.path.join(ROOT, "ts", "node_modules"), os.path.join(d, "node_modules"))
        argv = ["node", "server.mjs"]
    elif kind == "next":
        argv = ["npx", "--no-install", "next", "dev", "-H", "127.0.0.1", "-p", str(port)]
    elif kind == "go":
        run("go", "build", "-o", "shop", ".", cwd=d)
        argv = [os.path.join(d, "shop")]
    else:
        argv = [installed(kind), "server.py"]
    env = {**{k: v for k, v in os.environ.items() if k != "X402_OPEN_PAYMENTS"},
           "X402_FACILITATOR_URL": service.url, "PORT": str(port), "EXAMPLE_NETWORK": NETWORK,
           "PAY_TO_EVM": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "NEXT_TELEMETRY_DISABLED": "1",
           **({} if keeps is None else {"X402_OPEN_PAYMENTS": keeps})}
    with tempfile.TemporaryFile() as said:
        p = subprocess.Popen(argv, cwd=d, env=env, stdout=said, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            url, until = f"http://127.0.0.1:{port}{path}", time.monotonic() + 120
            while time.monotonic() < until and p.poll() is None:
                with contextlib.suppress(OSError):
                    if ask(url)[0] == 402:
                        break
                time.sleep(0.2)
            else:
                said.seek(0)
                raise AssertionError(f"{kind} didn't open: {said.read().decode(errors='replace')[-2000:]}")
            yield url
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            if kind != "next" and folder is None:
                shutil.rmtree(d, True)


def ask(url: str, payment: dict | None = None) -> tuple[int, str | None, bytes]:
    headers = {"payment-signature": base64.b64encode(json.dumps(payment).encode()).decode()} if payment else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            return r.status, r.headers.get("payment-required"), r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers.get("payment-required"), e.read()


def receipt(url: str, payment: dict) -> dict:
    """What PAYMENT-RESPONSE says to a buyer whose settlement failed."""
    sent = base64.b64encode(json.dumps(payment).encode()).decode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"payment-signature": sent}), timeout=60) as r:
            raise AssertionError(f"served: {r.read()[:200]!r}")
    except urllib.error.HTTPError as e:
        with e:
            return json.loads(base64.b64decode(e.headers["payment-response"]))


def twice(url: str, *values: str) -> int:
    """The status of a request that carries the payment header once for each value."""
    u = urllib.parse.urlsplit(url)
    c = http.client.HTTPConnection(str(u.hostname), u.port, timeout=60)
    try:
        c.putrequest("GET", u.path)
        for v in values:
            c.putheader("PAYMENT-SIGNATURE", v)
        c.endheaders()
        return c.getresponse().status
    finally:
        c.close()


def served_for_two(kind: str, one_header: bool = True) -> dict[str, int]:
    """What the shop answers to two payment headers in one request, and how often it asked for the money."""
    service = Service()
    try:
        with shop(kind, service, True, one_header) as url:
            offer = ask(url)[1]
            assert offer
            said = json.loads(base64.b64decode(offer))
            one, two = (base64.b64encode(json.dumps(payment_for(said)).encode()).decode() for _ in range(2))
            pairs = {"sound, broken": (one, "x"), "broken, sound": ("x", one), "empty, sound": ("", one),
                     "two sound": (one, two)}
            return {**{name: twice(url, *v) for name, v in pairs.items()}, "settled": service.settled}
    finally:
        service.close()


def offers(kind: str, *, guarded: bool) -> list[str]:
    """The answers to one payment sent three times that carry a new offer."""
    service = Service()
    try:
        with shop(kind, service, guarded) as url:
            offer = ask(url)[1]
            assert offer
            payment = payment_for(json.loads(base64.b64decode(offer)))
            said = [ask(url, payment) for _ in range(3)]
        assert service.settled, f"{kind}: /settle was never asked, so nothing was shown: {said}"
        return [f"{n + 1}: {s[0]} {s[2][:120]!r}" for n, s in enumerate(said) if s[1]]
    finally:
        service.close()


class Walk(unittest.TestCase):
    def test_every_folder_under_examples_is_started_here_or_named_with_its_reason(self) -> None:
        folders = {n for n in os.listdir(HERE) if os.path.isdir(os.path.join(HERE, n))}
        self.assertEqual(folders - set(SHOPS) - set(NO_SHOP), set(), "start it here, or say why it is no shop")
        self.assertEqual((set(SHOPS) | set(NO_SHOP)) - folders, set(), "gone from examples/")

    def test_the_copies_of_the_guard_are_one_file(self) -> None:
        """Each folder is copied whole, so each has the guard beside its shop: the JavaScript ones are what tsc makes of
        ts/example/open-payments.ts."""
        def text(*p: str) -> str:
            with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
                return re.sub(r"(?m)^//# sourceMappingURL.*\n?", "", f.read())
        for name in ("open-payments", "payment-file"):   # a copy names its neighbour as a folder without a build has it
            built = text("ts", "dist", "example", f"{name}.js").replace('"./payment-file.js"', '"./payment-file.mjs"')
            for kind in ("express", "hono", "next"):
                self.assertEqual(text("examples", kind, f"{name}.mjs"), built, f"{kind}: copy ts/dist/example/{name}.js")
        self.assertEqual(text("examples", "flask", "open_payments.py"), text("examples", "fastapi", "open_payments.py"))

    def test_the_go_guard_by_its_own_tests(self) -> None:
        run("go", "test", ".", cwd=os.path.join(HERE, "go"))

    def test_the_python_guard_by_its_own_cases(self) -> None:
        """With stand-ins for the two answers of the SDK, so that it runs on any machine."""
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "x402"))
            for name, text in (("__init__.py", ""), ("schemas.py", STAND_IN)):
                with open(os.path.join(d, "x402", name), "w", encoding="utf-8") as f:
                    f.write(text)
            for name, case in GUARD_CASES.items():
                with self.subTest(name):
                    run(sys.executable, "-c", f"import sys; sys.path.insert(0, {d!r})\n{GUARD}\n{case}",
                        cwd=os.path.join(HERE, "fastapi"))

    def test_the_python_guard_by_its_own_cases_with_the_sdk(self) -> None:
        for kind in ("fastapi", "flask"):
            for name, case in GUARD_CASES.items():
                with self.subTest(kind=kind, case=name):
                    run(installed(kind), "-c", f"{GUARD}\n{case}", cwd=os.path.join(HERE, kind))

    def test_the_python_guard_holds_a_payment_to_its_terms_for_both_clients(self) -> None:
        for kind in ("fastapi", "flask"):
            with self.subTest(kind):
                run(installed(kind), "-c", TERMS, cwd=os.path.join(HERE, kind))


TERMS = '''
import asyncio
from types import SimpleNamespace as N
from open_payments import keep_open, payment_name

def pay(**p): return N(payload=p)
def terms(amount): return N(scheme="exact", network="eip155:84532", asset="0xA", pay_to="0xB", amount=amount)
LOST, POOR = OSError("no answer"), N(success=False, error_reason="insufficient_funds")
class Sync:
    def __init__(self, *says): self.asked, self.says = [], list(says)
    def verify(self, p, t):
        self.asked.append("verify " + t.amount)
        return N(is_valid=len(self.asked) == 1, payer="0x1")
    def settle(self, p, t):
        self.asked.append("settle " + t.amount)
        said = self.says.pop(0)
        if isinstance(said, Exception): raise said
        return said
class Async(Sync):
    async def verify(self, p, t): return Sync.verify(self, p, t)
    async def settle(self, p, t): return Sync.settle(self, p, t)
def end(x): return asyncio.run(x) if asyncio.iscoroutine(x) else x
def settle(g, p, t):
    try: end(g.settle(p, t))
    except OSError: pass
for kind in (Sync, Async):
    c = kind(LOST); g = keep_open(c)
    p = pay(authorization={"from": "0xAB", "nonce": "0x2"}, signature="0x3")
    assert end(g.verify(p, terms("1000"))).is_valid
    settle(g, p, terms("1000"))
    assert not end(g.verify(p, terms("1000000"))).is_valid, "at the dear route /verify is asked"
    other = pay(authorization={"from": "0xab", "nonce": "0x2"}, signature="0x4")
    assert not end(g.verify(other, terms("1000"))).is_valid, "another signature is verified like anybody"
    said = end(g.verify(pay(signature="0x3", authorization={"nonce": "0x2", "from": "0xab"}), terms("1000")))
    assert said.is_valid and said.payer == "0x1", "at its own route it is not asked again"
    assert c.asked == ["verify 1000", "settle 1000", "verify 1000000", "verify 1000"], c.asked
    for says, open_ in (([POOR], False), ([LOST, POOR], True)):   # nobody was charged: only as the one answer of the one call
        c = kind(*says); g = keep_open(c)
        for _ in says: settle(g, p, terms("1"))
        c.asked = ["", ""]
        assert end(g.verify(p, terms("1"))).is_valid is open_, says
one = payment_name(pay(transaction="AQID-_=="))
assert one == payment_name(pay(transaction="AQID+/")) != payment_name(pay(transaction="AQIE"))
'''


# the two answers as x402.schemas has them, as far as the guard uses them
STAND_IN = '''
from dataclasses import dataclass, replace
@dataclass
class VerifyResponse:
    is_valid: bool
    invalid_reason: str | None = None
    payer: str | None = None
@dataclass
class SettleResponse:
    success: bool
    transaction: str
    network: str
    error_reason: str | None = None
    error_message: str | None = None
    payer: str | None = None
    def model_copy(self, update): return replace(self, **update)
'''

GUARD = '''
import asyncio, base64, hashlib, json, os, re, tempfile, threading, time
from types import SimpleNamespace as N
from x402.schemas import SettleResponse, VerifyResponse
from open_payments import keep_open

EVM = "eip155:84532"
T = N(scheme="exact", network=EVM, asset="0xA", pay_to="0xB", amount="1000")
def pay(nonce, signature="0x5EC3E7"):
    return N(payload={"authorization": {"from": "0x1", "nonce": nonce}, "signature": signature})
def said(success, reason=None, transaction=""):
    return SettleResponse(success=success, error_reason=reason, transaction=transaction, network=EVM)
class Sync:
    """answer() is what /settle gives; `good` what /verify says."""
    def __init__(self, answer, good=True): self.asked, self.answer, self.good = [], answer, good
    def verify(self, p, t):
        self.asked.append("verify")
        return VerifyResponse(is_valid=self.good, invalid_reason=None if self.good else "nonce_already_used", payer="0x1")
    def settle(self, p, t):
        self.asked.append("settle")
        got = self.answer()
        if isinstance(got, BaseException): raise got
        return got
class Async(Sync):
    async def verify(self, p, t): return Sync.verify(self, p, t)
    async def settle(self, p, t): return await asyncio.to_thread(Sync.settle, self, p, t)
def end(x): return asyncio.run(x) if asyncio.iscoroutine(x) else x
def lost(): return OSError("no answer, and the payment 0x5EC3E7 in its text")
os.environ.pop("X402_OPEN_PAYMENTS", None)
folder = tempfile.mkdtemp(); FILE = os.path.join(folder, "open.jsonl")
def lines():
    with open(FILE, encoding="utf-8") as f: return [json.loads(x) for x in f]
'''

GUARD_CASES = {
    "an open payment is named": '''
for kind in (Sync, Async):
    refused = OSError("503"); refused.error_reason = "busy_now"
    for answer, reason in ((lost, "unexpected_settle_error"), (lambda: said(False, "settlement_pending"), "settlement_pending"),
                           (lambda: None, "unexpected_settle_error"), (lambda: refused, "busy_now")):
        g, p = keep_open(kind(answer)), pay("0xabc1")
        end(g.verify(p, T)); s = end(g.settle(p, T))
        assert s.success is False and s.error_reason == reason and s.network == EVM, s
        assert s.error_message == "payment 0xabc1 is not final; send the same one again and sign no new one", s
        assert "5ec3e7" not in repr(s).lower(), "the signature stands in the answer"
        assert g.is_open(p)
    # on Solana by the id of the transaction, or by a hash while every signature is missing; never by the transaction
    ids = {bytes([1]) + bytes(63) + bytes([1]) + b"m" * 100: "1" * 63 + "2",
           bytes([1]) + bytes(63) + bytes([58]) + b"m" * 100: "1" * 63 + "21",
           bytes([2]) + bytes(64 + 63) + bytes([2]) + b"m" * 100: "1" * 63 + "3"}   # the first one that is there
    for signed in (b"m" * 100, b"n" * 100):   # the hash is that of the message behind the signatures
        ids[bytes([2]) + bytes(128) + signed] = "sha256 " + hashlib.sha256(base64.b64encode(signed)).hexdigest()
    ids[b"short"] = "sha256 " + hashlib.sha256(base64.b64encode(b"short")).hexdigest()
    for raw, name in ids.items():
        tx = base64.b64encode(raw).decode()
        s = end(keep_open(kind(lost)).settle(N(payload={"transaction": tx}), T))
        assert s.error_message.startswith(f"payment {name} is not final"), s
        assert tx[:40] not in repr(s), "a signed payment is as good as money"
''',
    "one payment, however it is written": '''
def sol(places, message):
    raw = bytes([len(places)]) + b"".join(bytes([b]) * 64 for b in places) + message
    return N(payload={"transaction": base64.b64encode(raw).decode()})
def permit(nonce, member="permit2Authorization"):
    return N(payload={member: {"from": "0x1", "nonce": nonce}, "signature": "0x3"})
for kind in (Sync, Async):
    g = keep_open(kind(lost)); end(g.settle(sol((0, 5), b"m" * 100), T))
    assert g.is_open(sol((7, 5), b"m" * 100)), "anybody can write into the fee payer's empty place: it is the same payment"
    for other in (sol((0, 5), b"n" * 100), sol((0,), b"m" * 100 + b"5")): assert not g.is_open(other), "another message"
    # on the wire, legacy and version 0: header, two keys, blockhash, one instruction, and for version 0 a look-up table
    for versioned in (False, True):
        def message(n):
            head, table = (b"\\x80", b"\\x01" + b"t" * 32 + b"\\x01\\x02\\x00") if versioned else (b"", b"")
            return head + bytes([1, 0, 1, 2]) + b"k" * 64 + b"h" * 32 + bytes([1, 1, 1, 0, 3, 8, 9, n]) + table
        end(g.settle(sol((0,), message(3)), T))
        for same in (sol((0,), message(3) + b"\\0"), sol((9,), message(3) + b"more")):
            assert g.is_open(same), "a byte behind the message was signed by nobody: it is the same payment"
        for other in (sol((0,), message(4)), sol((0,), message(3)[:-1])): assert not g.is_open(other), "another message"
    end(g.settle(permit("1"), T))
    for same in ("01", "0x1", "0X01", 1): assert g.is_open(permit(same)), same
    for other in ("2", "0x10", "1x", "", "9" * 5000): assert not g.is_open(permit(other)), other
    end(g.settle(permit("0x01", "authorization"), T))
    assert not g.is_open(permit("0x1", "authorization")), "the nonce of EIP-3009 is 32 bytes and no number"
''',
    "copies that come together": '''
for kind in (Sync, Async):
    go, there = threading.Event(), threading.Event()
    def slow():
        there.set(); assert go.wait(20); return said(True, transaction="0x9")
    c = kind(slow); g, p = keep_open(c), pay("0xabc2")
    got = []
    first = threading.Thread(target=lambda: got.append(end(g.settle(p, T)))); first.start()
    assert there.wait(20)
    for _ in range(2):
        s = end(g.settle(pay("0xABC2"), T))
        assert s.success is False and s.error_reason == "duplicate_settlement" and "0xabc2" in s.error_message.lower(), s
    go.set(); first.join()
    assert got[0].success is True and c.asked == ["settle"], (got, c.asked)
    assert not g.is_open(p)
    end(g.settle(p, T)); assert c.asked == ["settle"], "it has bought: the service isn't asked again"
''',
    "nobody was charged": '''
for kind in (Sync, Async):
    c = kind(lambda: said(False, "insufficient_funds")); g, p = keep_open(c), pay("0xabc3")
    end(g.verify(p, T)); s = end(g.settle(p, T))
    assert s.success is False and s.error_reason == "insufficient_funds" and not g.is_open(p), s
    v = end(g.verify(p, T))
    assert (v.is_valid, v.invalid_reason, v.payer) == (
        False, "insufficient_funds: nobody was charged; sign a new payment when you can pay", "0x1"), v
    assert c.asked == ["verify", "settle"], "the guard answers it by itself"
    answers = [lost(), said(False, "insufficient_funds")]   # the second word of two says nothing about the first call
    g = keep_open(kind(lambda: answers.pop(0)))
    end(g.settle(p, T)); s = end(g.settle(p, T))
    assert g.is_open(p) and "is not final" in s.error_message, s
    assert s.error_reason == "unexpected_settle_error", "the first call may have taken the money: no word of 'no money'"
''',
    "a payment that went through": '''
def at(asset, network=EVM, nonce="0xabca"):
    return N(accepted=N(network=network, asset=asset),
             payload={"authorization": {"from": "0x1", "nonce": nonce}, "signature": "0x3"})
for kind in (Sync, Async):
    answers = [said(True, transaction="0x9"), said(False, "insufficient_funds")]   # a purse that holds one price, two copies
    c = kind(lambda: answers.pop(0)); g, p = keep_open(c), at("0xA")
    end(g.verify(p, T)); end(g.verify(p, T))
    assert end(g.settle(p, T)).success is True
    s = end(g.settle(p, T))
    assert s.success is False and s.error_reason == "duplicate_settlement" and s.transaction == "0x9", s
    assert "0xabca went through before" in s.error_message and "sign no new one" in s.error_message, s
    assert c.asked == ["verify", "verify", "settle"], "it buys once, and the service isn't asked about a purse it emptied"
    # paid, the line broke, the payment comes back to a service that refuses a used nonce: a refusal brings a new offer
    c.good = False
    assert end(g.verify(p, T)).is_valid is True, "who lost the first answer isn't asked to pay again"
    other = N(accepted=p.accepted, payload={**p.payload, "signature": "0x666"})
    dearer = N(scheme="exact", network=EVM, asset="0xA", pay_to="0xB", amount="9999")
    for x, t in ((other, T), (p, dearer)): assert not end(g.verify(x, t)).is_valid, "these are verified like anybody"
    # one nonce can be used once at each token, and on each network
    answers = [lost(), said(True, transaction="0x9"), said(True, transaction="0x8")]
    g = keep_open(kind(lambda: answers.pop(0)))
    for x in (at("0xA"), at("0xC"), at("0xA", "eip155:8453")): end(g.settle(x, T))
    assert [g.is_open(x) for x in (at("0xa"), at("0xC"), at("0xA", "eip155:8453"))] == [True, False, False]
''',
    "a file holds it over a restart": '''
for kind in (Sync, Async):
    seen = []
    def moved():
        seen.append(lines()); return lost()
    p, tx = pay("0xabc4"), N(payload={"transaction": base64.b64encode(b"x" * 200).decode()})
    g = keep_open(kind(moved), FILE)
    end(g.verify(p, T))
    for x in (p, tx, N(payload={"signature": "0x5EC3E7"})): end(g.settle(x, T))
    g.close_file()
    assert len(seen[0]) == 1, "the line stands in the file before /settle leaves"
    with open(FILE, encoding="utf-8") as f: text = f.read()
    assert "5ec3e7" not in text.lower() and tx.payload["transaction"][:40] not in text, text
    assert os.stat(FILE).st_mode & 0o077 == 0
    assert not end(keep_open(kind(lost, good=False)).verify(p, T)).is_valid, "without the file it is forgotten"
    os.environ["X402_OPEN_PAYMENTS"] = FILE   # the variable names it as well as the argument
    c = kind(lambda: said(True, transaction="0x9"), good=False); g = keep_open(c)
    v = end(g.verify(p, T)); assert v.is_valid and v.payer == "0x1", v
    assert not end(g.verify(pay("0xabc4", "0x666"), T)).is_valid, "another signature is verified like anybody"
    assert end(g.settle(p, T)).success is True and c.asked == ["verify", "settle"], c.asked
    g.close_file(); g = keep_open(c); assert not g.is_open(p) and g.is_open(tx), "a clear yes ends it"
    g.close_file(); os.environ["X402_OPEN_PAYMENTS"] = ""; keep_open(c)
    c.close = lambda: "the client's own"; assert g.close() == "the client's own"
    del os.environ["X402_OPEN_PAYMENTS"]; os.remove(FILE)
''',
    "a file that is damaged, old or held": '''
def fails(what, words):
    try: what()
    except (OSError, RuntimeError) as e: assert re.search(words, str(e)), e
    else: raise AssertionError(f"no refusal: {words}")
p, q = pay("0xabc5"), pay("0xabc6")
g = keep_open(Sync(lost), FILE); g.settle(p, T); g.settle(q, T); g.close_file()
with open(FILE, "rb") as f: whole = f.read()
def put(data):
    with open(FILE, "wb") as f: f.write(data)
put(whole[:-9]); g = keep_open(Sync(lost), FILE)
assert g.is_open(p) and not g.is_open(q), "a write that was cut off is left out"
g.close_file(); assert len(lines()) == 1
for bad in (b"{\\n", b"5\\n", b"{}\\n", b"\\xff\\n"):
    put(whole + bad); fails(lambda: keep_open(Sync(lost), FILE), "line 3 is damaged")
put(whole[9:]); fails(lambda: keep_open(Sync(lost), FILE), "line 1 is damaged")
rows = [json.loads(x) for x in whole.splitlines()]
rows[0]["at"] -= 31 * 24 * 3600 * 1000
put(b"".join(json.dumps(r).encode() + b"\\n" for r in rows)); g = keep_open(Sync(lost), FILE)
assert not g.is_open(p) and g.is_open(q), "after 30 days it may go"
fails(lambda: keep_open(Sync(lost), FILE), "in use by another shop")
g.close_file()
fails(lambda: keep_open(Sync(lost), os.path.join(folder, "no", "x")), "No such file")
# the disk is full: nothing goes to /settle, and nothing is left of the line
c = Sync(lost); g = keep_open(c, FILE); r = pay("0xabc7"); sync, before = os.fsync, lines()
def full(fd): raise OSError(28, "No space left on device")
os.fsync = full
s = g.settle(r, T); assert s.success is False and "0xabc7" in s.error_message, s
assert c.asked == [] and not g.is_open(r), c.asked
os.fsync = sync; assert lines() == before
# it is full when the clear yes comes: the buyer has paid and is served
c.answer = lambda: said(True, transaction="0x9")
def after():
    os.fsync = full; return said(True, transaction="0x9")
c.answer = after; assert g.settle(r, T).success is True
os.fsync = sync; g.close_file()
''',
}


def _case(kind: str) -> Any:
    def test(self: unittest.TestCase) -> None:
        self.assertEqual(offers(kind, guarded=True), [], "a new offer for a payment that may have gone through")
        self.assertNotEqual(offers(kind, guarded=False), [], "without the guard's one call this test must be red")
    return test


def _two(kind: str) -> Any:
    def test(self: unittest.TestCase) -> None:
        got = served_for_two(kind)
        self.assertEqual(got.pop("settled"), 0, got)
        self.assertEqual({k: v for k, v in got.items() if v not in (400, 402)}, {}, "neither of two payment headers counts")
        if kind in ONE_HEADER:
            bare = served_for_two(kind, one_header=False)
            self.assertGreater(bare["settled"], 0, "without its refusal this test must be red")
    return test


def _restart(kind: str) -> Any:
    def test(self: unittest.TestCase) -> None:
        folder = tempfile.mkdtemp(prefix=f"x402-{kind}-")
        self.addCleanup(shutil.rmtree, folder, True)
        for keeps, offers_again in ((None, False), ("", True)):
            with self.subTest(keeps=keeps):
                service = Service()
                self.addCleanup(service.close)
                with shop(kind, service, True, folder=folder, keeps=keeps) as url:
                    offer = ask(url)[1]
                    assert offer
                    payment = payment_for(json.loads(base64.b64decode(offer)))
                    signed = payment["payload"]
                    for reason in ("unexpected_settle_error", "duplicate_settlement"):
                        said = receipt(url, payment)
                        self.assertEqual((said["success"], said["errorReason"], said["errorMessage"]),
                                         (False, reason, f"payment {signed['authorization']['nonce']} is not final; "
                                                         "send the same one again and sign no new one"))
                        self.assertNotIn(signed["signature"][2:], json.dumps(said))
                # the shop was killed; it starts again in the same folder
                with shop(kind, service, True, folder=folder, keeps=keeps) as url:
                    self.assertEqual(ask(url, payment)[1] is not None, offers_again)
        with self.assertRaises(AssertionError) as e, shop(kind, service, True, keeps=os.path.join(folder, "no", "x")):
            pass
        self.assertIn("X402_OPEN_PAYMENTS", str(e.exception))
        self.assertNotRegex(str(e.exception), "Traceback|panic")
    return test


class Shops(unittest.TestCase):
    pass


for _kind in SHOPS:
    setattr(Shops, f"test_{_kind}_takes_no_payment_from_two_headers", _two(_kind))
    setattr(Shops, f"test_{_kind}_makes_no_new_offer_after_a_lost_answer", _case(_kind))
for _kind in KEEP_A_FILE:
    setattr(Shops, f"test_{_kind}_names_an_open_payment_and_knows_it_after_a_restart", _restart(_kind))


if __name__ == "__main__":
    unittest.main()
