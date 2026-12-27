"""XC-449: examples/payment-record, one file to copy for a shop on Express and one for FastAPI. The shops run as they stand
there, against a payment service and a node of this test's own on 127.0.0.1. No money, no key: the payments are signed with
nonsense, which the service here takes; the long run is the suite's own, with real signatures."""
from __future__ import annotations

import base64
import concurrent.futures
import contextlib
import json
import os
import re
import resource
import secrets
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
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from tests.ports import free_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "examples", "payment-record")
TS = os.path.join(ROOT, "ts")
NETWORK, TX = "eip155:84532", "0x" + "ab" * 32
# the address of the key sha256("x402-conformance: an address for tests")
PAY_TO = "0x789Df09f16803E86c01b6DF944eDB852504a1510"
# They need the payment-identifier extension, which neither shop declares. Each says so itself: "not applicable", read from
# the shop's own 402, and no longer "unsupported", which would leave the run incomplete.
NOT_OFFERED = ["R12", "R20a", "R20c"]
Answer = tuple[int, dict[str, str], bytes]


def python_with_x402() -> str:
    """An interpreter that has the packages of the FastAPI example, once for each set of pins (as the parity runner)."""
    from x402conf.parity.runner import kept_venv  # noqa: PLC0415
    wanted = os.path.join(HERE, "fastapi", "requirements.txt")
    with open(wanted, encoding="utf-8") as f:
        name = re.sub(r"[^A-Za-z0-9.]+", "-", f.read()).strip("-")
    version = f"{sys.version_info[0]}.{sys.version_info[1]}"
    where = os.path.join(os.path.expanduser("~"), ".cache", "x402conf-examples", f"{name}-{version}")
    return kept_venv(where, ["-r", wanted], HERE)


def shop_folder(kind: str) -> str:
    """A copy of the example, so that nothing is written into the tree; Express finds its packages where ts/ has them."""
    d = tempfile.mkdtemp(prefix=f"x402-{kind}-")
    for n in os.listdir(os.path.join(HERE, kind)):
        if os.path.isfile(os.path.join(HERE, kind, n)):
            shutil.copy(os.path.join(HERE, kind, n), d)
    if kind == "express":
        os.symlink(os.path.join(TS, "node_modules"), os.path.join(d, "node_modules"))
    return d


def command(kind: str, script: str | None = None) -> list[str]:
    return ["node", script or "server.mjs"] if kind == "express" else [python_with_x402(), script or "server.py"]


class Service:
    """A payment service that says yes to every /verify, counts, and answers /settle as `settle(n, payment)`; and a node."""

    def __init__(self) -> None:
        self.settled = 0
        self.lock = threading.Lock()
        self.settle: Callable[[int, dict], dict | None] = lambda n, p: {"success": True, "transaction": TX}
        self.transfer: dict | None = None   # the payment whose transfer the node shows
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
                if self.path == "/rpc":
                    return self.say({"jsonrpc": "2.0", "id": 1, "result": service.node(asked["method"])})
                payment = asked["paymentPayload"]
                if self.path == "/verify":
                    return self.say({"isValid": True, "payer": payment["payload"]["authorization"]["from"]})
                with service.lock:
                    service.settled += 1
                    n = service.settled
                said = service.settle(n, payment)
                if said is None:   # the answer that never comes
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return None
                return self.say({"network": NETWORK, "transaction": "", **said})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def node(self, method: str) -> Any:
        if method == "eth_chainId":
            return "0x14a34"
        if method == "eth_blockNumber":
            return "0x100"
        if self.transfer is None:
            return []
        a, asset = self.transfer["payload"]["authorization"], self.transfer["accepted"]["asset"]
        word = lambda x: "0x" + x[2:].lower().rjust(64, "0")  # noqa: E731
        used = {"address": asset, "logIndex": "0x1", "transactionHash": TX, "data": "0x",
                "topics": ["0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5", word(a["from"]), a["nonce"]]}
        moved = {"address": asset, "logIndex": "0x2", "transactionHash": TX, "data": "0x" + format(int(a["value"]), "064x"),
                 "topics": ["0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef", word(a["from"]),
                            word(a["to"])]}
        return [used] if method == "eth_getLogs" else {"status": "0x1", "logs": [used, moved]}

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class Shop:
    def __init__(self, kind: str, service: Service, record: str, *, node: bool = False, most: int | None = None,
                 script: str | None = None, prepare: Callable[[str], None] | None = None) -> None:
        self.kind, self.service, self.record, self.port = kind, service, record, free_port()
        self.folder = shop_folder(kind)
        if prepare:   # a server of the test's own beside the example's, written into the copy
            prepare(self.folder)
        env = {**os.environ, "PAY_TO_EVM": PAY_TO, "X402_FACILITATOR_URL": service.url, "PORT": str(self.port),
               "PAYMENTS_FILE": record,
               **({"RPC_URL": service.url + "/rpc"} if node else {}),
               # a python under such a limit would store a module cut in the middle, and no program after it could load that one
               **({"PYTHONDONTWRITEBYTECODE": "1"} if most is not None else {})}

        def small_files() -> None:   # a disk that is full after `most` bytes: the write fails, and nothing ends the program
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (most, most))

        self.process = subprocess.Popen(command(kind, script), cwd=self.folder, env=env, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE,
                                        preexec_fn=small_files if most is not None else None)
        self.said = b""
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        assert self.process.stderr
        for line in self.process.stderr:
            self.said += line

    def ask(self, payment: dict | None = None, path: str = "/paid") -> Answer:
        headers = {"payment-signature": base64.b64encode(json.dumps(payment).encode()).decode()} if payment else {}
        try:
            asked = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers)
            with urllib.request.urlopen(asked, timeout=30) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()

    def open(self) -> dict:
        """Waits until the shop asks for money, and gives back its offer."""
        until = time.monotonic() + 60
        while time.monotonic() < until and self.process.poll() is None:
            with contextlib.suppress(OSError):
                status, headers, _ = self.ask()
                if status == 402:
                    return json.loads(base64.b64decode(headers["payment-required"]))
            time.sleep(0.1)
        raise AssertionError(f"the {self.kind} shop didn't open: {self.said.decode(errors='replace')[-1500:]}")

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()
        self.reader.join(5)
        assert self.process.stderr
        self.process.stderr.close()
        shutil.rmtree(self.folder, True)


def payment_for(offer: dict) -> dict:
    o, now = offer["accepts"][0], int(time.time())
    a = {"from": "0x" + secrets.token_hex(20), "to": o["payTo"], "value": o["amount"], "validAfter": str(now - 60),
         "validBefore": str(now + 300), "nonce": "0x" + secrets.token_hex(32)}
    return {"x402Version": 2, "resource": offer["resource"], "accepted": o,
            "payload": {"signature": "0x" + secrets.token_hex(65), "authorization": a}}


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.mkdtemp(prefix="x402-record-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    @contextlib.contextmanager
    def shop(self, kind: str, service: Service | None = None, **more: Any) -> Iterator[Shop]:
        own = service or Service()
        s = Shop(kind, own, os.path.join(self.dir, kind + ".jsonl"), **more)
        try:
            yield s
        finally:
            s.kill()
            if service is None:
                own.close()

    def both(self) -> Iterator[str]:
        for kind in ("express", "fastapi"):
            with self.subTest(kind):
                yield kind

    def names_it(self, got: Answer, payment: dict) -> None:
        """A refusal that names the payment and makes no new offer."""
        self.assertIn(got[0], (402, 409), got)
        self.assertNotIn("payment-required", got[1])
        self.assertEqual(json.loads(got[2])["payment"], payment["payload"]["authorization"]["nonce"])

    def long_run(self, kind: str, script: str | None = None) -> tuple[int, dict]:
        """probe --full --retry --crash --extended of the suite as built in ts/, on Base Sepolia behind its own stand-in."""
        cli = os.path.join(TS, "dist", "src", "cli.js")
        self.assertTrue(os.path.exists(cli), "build ts/ first: cd ts && npm ci && npm run build")
        folder, port = shop_folder(kind), free_port()
        self.addCleanup(shutil.rmtree, folder, True)
        for n in ("stock.mjs", "stock.py"):
            shutil.copy(os.path.join(ROOT, "tests", "fixtures", "payment-record", n), folder)
        out = os.path.join(self.dir, f"{kind}.json")
        env = {**os.environ, "PAY_TO_EVM": PAY_TO, "PORT": str(port),
               "PAYMENTS_FILE": os.path.join(self.dir, f"{kind}-long.jsonl")}
        p = subprocess.run(["node", cli, "probe", "--resource", f"http://127.0.0.1:{port}/paid",
                            "--start", " ".join(command(kind, script)), "--port", str(free_port()), "--network", NETWORK,
                           "--full", "--retry", "--crash", "--extended", "--out", out],
                           cwd=folder, env=env, capture_output=True, text=True, timeout=600)
        self.assertTrue(os.path.exists(out), p.stderr[-2000:])
        with open(out, encoding="utf-8") as f:
            return p.returncode, {r["check"].split(" ")[0]: r for r in json.load(f)["results"]}

    def green(self, kind: str) -> None:
        rc, results = self.long_run(kind)
        states = {i: r["status"] for i, r in results.items()}
        self.assertEqual({i: r.get("detail") for i, r in results.items() if r["status"] == "fail"}, {})
        self.assertEqual(sorted(i for i, s in states.items() if s == "unsupported"), [], "nothing is left open")
        self.assertEqual([i for i in NOT_OFFERED if states.get(i) != "not_applicable"], [])
        self.assertEqual(rc, 0)
        wanted = ("R14", "R16", "R17", "R18", "R20b", "R23", "R27", "R30", "R35")
        self.assertEqual([i for i in wanted if states.get(i) != "pass"], [])

    def red_without(self, kind: str) -> None:
        rc, results = self.long_run(kind, "stock.mjs" if kind == "express" else "stock.py")
        self.assertEqual([i for i in ("R14", "R20b", "R23") if results[i]["status"] != "fail"], [])
        self.assertEqual(rc, 1)


class Express(Case):
    def test_the_long_run_is_green_and_what_is_ungraded_is_listed(self) -> None:
        self.green("express")

    def test_without_the_record_three_checks_fail_by_name(self) -> None:
        self.red_without("express")


class FastApi(Case):
    def test_the_long_run_is_green_and_what_is_ungraded_is_listed(self) -> None:
        self.green("fastapi")

    def test_without_the_record_three_checks_fail_by_name(self) -> None:
        self.red_without("fastapi")


class Broken(Case):
    def test_killed_between_settle_and_the_answer(self) -> None:
        """The payment settles and the shop dies before it hears so. Without a node it names the payment; with one it finds the
        transfer and hands the goods over, once made; a node that shows no transfer changes nothing. Never a second offer."""
        for kind in self.both():
            for node, on_chain in ((False, True), (True, True), (True, False)):
                service = Service()
                self.addCleanup(service.close)
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(self.dir, kind + ".jsonl"))
                with self.shop(kind, service) as first:
                    payment = payment_for(first.open())

                    def settle(n: int, _p: dict, dying: Shop = first) -> dict | None:
                        if n == 1:
                            dying.process.kill()
                            return None
                        return {"success": False, "errorReason": "duplicate_settlement"}
                    service.settle = settle
                    with self.assertRaises(OSError):
                        first.ask(payment)
                if on_chain:
                    service.transfer = payment
                with self.shop(kind, service, node=node) as second:
                    second.open()
                    got = [second.ask(payment) for _ in range(2)]
                if node and on_chain:
                    self.assertEqual([g[0] for g in got], [200, 200])
                    self.assertEqual(got[0][2], got[1][2])
                    self.assertEqual(json.loads(base64.b64decode(got[0][1]["payment-response"]))["transaction"], TX)
                else:
                    for g in got:
                        self.names_it(g, payment)

    def test_a_torn_and_a_damaged_line(self) -> None:
        for kind in self.both():
            path = os.path.join(self.dir, kind + ".jsonl")
            with self.shop(kind) as s:
                payment = payment_for(s.open())
                bought = s.ask(payment)
                self.assertEqual(bought[0], 200)
            with open(path, "ab") as f:
                f.write(b'{"key":"0x00:0x00","ref":"0x')   # a crash cut this line off
            with self.shop(kind) as s:
                s.open()
                self.assertEqual(s.ask(payment)[2], bought[2], "the bought answer is still there")
            with open(path, "rb") as f:
                lines = f.read().split(b"\n")
            with open(path, "wb") as f:
                f.write(b"\n".join([lines[0], b'{"key":', *lines[1:]]))
            with self.shop(kind) as s:
                self.assertNotEqual(s.process.wait(60), 0)
                s.reader.join(5)
                self.assertIn("line 2 is damaged", s.said.decode())

    def test_a_python_on_a_full_disk_stores_no_module(self) -> None:   # 3.10 stores it cut in the middle, and says nothing
        def asks(folder: str) -> None:
            Path(folder, "asks.py").write_text("import sys\nsys.exit(0 if sys.dont_write_bytecode else 3)\n", "utf-8")
        with mock.patch.dict(os.environ):
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
            for most, says in ((1600, 0), (None, 3)):
                with self.shop("fastapi", most=most, script="asks.py", prepare=asks) as s:
                    self.assertEqual(s.process.wait(60), says, most)

    def test_a_full_disk_before_and_after_the_settlement(self) -> None:
        for kind in self.both():
            with self.shop(kind, most=1600) as s:
                payment = payment_for(s.open())
                status, headers, body = s.ask(payment, "/paid?" + "x" * 2000)   # its line doesn't fit: nobody is charged
                self.assertEqual((status, s.service.settled), (503, 0), body)
                self.assertIn(b"nothing was charged", body)
                self.assertNotIn("payment-required", headers)
                served, wrote = 0, b"NOT WRITTEN"
                for _ in range(4):   # until the line after a settlement is the one that doesn't fit
                    if wrote in s.said:
                        break
                    before = s.service.settled
                    got = s.ask(payment_for(s.open()))
                    self.assertEqual(got[0], 200 if s.service.settled > before else 503, got)
                    served += got[0] == 200
                    time.sleep(0.2)
                self.assertIn(wrote, s.said, "the log says that a settled payment was not written")
                self.assertEqual(served, s.service.settled, "whoever was charged was served")

    def test_a_second_shop_on_one_file_refuses_to_start(self) -> None:
        for kind in self.both():
            with self.shop(kind) as first:
                first.open()
                with self.shop(kind) as second:
                    self.assertNotEqual(second.process.wait(60), 0)
                    second.reader.join(5)
                    self.assertIn("in use by another shop", second.said.decode())
                self.assertEqual(first.ask(payment_for(first.open()))[0], 200, "the first one goes on")
            with self.shop(kind) as third:   # its holder was killed: the next one may
                third.open()

    def test_a_shop_that_is_started_while_the_one_before_it_is_leaving_opens(self) -> None:
        """A supervisor starts a shop again the moment it was killed: the old process can be there for a moment more."""
        for kind in self.both():
            if kind == "express":   # its lock names a process: one that ends in a second
                leaving = subprocess.Popen(["sleep", "1"])
                threading.Thread(target=leaving.wait, daemon=True).start()
                with open(os.path.join(self.dir, "express.jsonl.lock"), "w", encoding="utf-8") as f:
                    json.dump({"host": socket.gethostname(), "pid": leaving.pid, "id": "the shop before"}, f)
            else:   # its lock is the system's: a holder that lets go after a second
                hold = ("import fcntl, os, sys, time; f = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT); fcntl.flock(f, 2); "
                        "print(1, flush=True); time.sleep(1)")
                leaving = subprocess.Popen([sys.executable, "-c", hold, os.path.join(self.dir, "fastapi.jsonl.lock")],
                                           stdout=subprocess.PIPE)
                assert leaving.stdout
                leaving.stdout.readline()
                self.addCleanup(leaving.stdout.close)
                self.addCleanup(leaving.wait)
            with self.shop(kind) as s:
                self.assertEqual(s.ask(payment_for(s.open()))[0], 200)

    def test_a_number_that_another_program_has_now_holds_no_shop_back(self) -> None:
        """After a restart of the machine the number in the lock can be anybody's: a holder that lives touches its lock."""
        lock = os.path.join(self.dir, "express.jsonl.lock")
        with open(lock, "w", encoding="utf-8") as f:
            json.dump({"host": socket.gethostname(), "pid": os.getpid(), "id": "a shop of last week"}, f)
        os.utime(lock, (time.time() - 60, time.time() - 60))
        with self.shop("express") as s:
            self.assertEqual(s.ask(payment_for(s.open()))[0], 200)

    def test_a_shop_on_another_machine_holds_the_file_only_while_it_touches_its_lock(self) -> None:
        """A container that is made anew has another name than the one that was killed: only the lock tells."""
        lock = os.path.join(self.dir, "express.jsonl.lock")
        for lives in (True, False):
            with open(lock, "w", encoding="utf-8") as f:
                json.dump({"host": "the-container-before", "pid": 1, "id": "the shop before"}, f)
            stop = threading.Event()

            def touch(stop: threading.Event = stop) -> None:
                while not stop.wait(1):
                    os.utime(lock)

            if lives:
                threading.Thread(target=touch, daemon=True).start()
            with self.subTest(lives=lives), self.shop("express") as s:
                if lives:
                    self.assertNotEqual(s.process.wait(60), 0)
                    s.reader.join(5)
                    self.assertIn("in use by another shop", s.said.decode())
                else:
                    self.assertEqual(s.ask(payment_for(s.open()))[0], 200)
            stop.set()

    def test_two_express_shops_that_start_together_never_lose_a_payment(self) -> None:
        """By order and not by luck: the first is stopped at one line of its start, and the second one takes a payment."""
        folder, script = shop_folder("express"), os.path.join(ROOT, "tests", "lock_order.mjs")
        self.addCleanup(shutil.rmtree, folder, True)
        for order, why in (("judged", "in use by another shop"), ("written", "taken this file over"), ("renamed", "ENOENT")):
            with self.subTest(order):
                file = os.path.join(self.dir, order + ".jsonl")
                p = subprocess.run(["node", script, os.path.join(folder, "payment-record.mjs"), file, order],
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                said = json.loads(p.stdout)
                self.assertEqual((said["stopped"], said["holds"], said["kept"]), (True, False, True), said)
                self.assertIn(why, said["why"])

    def test_an_express_shop_takes_nothing_away_of_a_shop_after_it(self) -> None:
        folder, file = shop_folder("express"), os.path.join(self.dir, "swept.jsonl")
        self.addCleanup(shutil.rmtree, folder, True)
        for n in (0, 9):   # 9: a shop that took the file over is writing while this one is stopped in its start
            with open(f"{file}.tmp.{n}", "w", encoding="utf-8"):
                pass
        module = json.dumps(Path(folder, "payment-record.mjs").as_uri())
        code = f"const m = await import({module}); m.openPayments({json.dumps(file)}); process.exit(0)"
        p = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([os.path.exists(f"{file}.tmp.{n}") for n in (0, 9)], [False, True])

    def test_eight_copies_make_one_settlement(self) -> None:
        for kind in self.both():
            with self.shop(kind) as s:
                payment = payment_for(s.open())
                s.service.settle = lambda n, p: (time.sleep(0.5), {"success": True, "transaction": TX})[1]
                with concurrent.futures.ThreadPoolExecutor(8) as pool:
                    got = list(pool.map(lambda _, s=s, payment=payment: s.ask(payment), range(8)))
                self.assertEqual(s.service.settled, 1)
                self.assertEqual({(g[0], g[2]) for g in got}, {(200, got[0][2])})


class Seen(Case):
    """A word of the payment service is no payment, and one payment buys one thing."""

    def test_a_buyer_who_hung_up_before_the_content_gets_it_with_the_same_payment(self) -> None:
        """/settle says a clear yes, and the buyer is gone by then: the same payment brings the goods, and nobody is
        charged again. The shops of ts/example that show one point can't do this; their heads lead here."""
        for kind in self.both():
            service, asked, gone = Service(), threading.Event(), threading.Event()
            self.addCleanup(service.close)

            def settle(n: int, p: dict, asked: threading.Event = asked, gone: threading.Event = gone) -> dict:
                asked.set()
                gone.wait(20)
                return {"success": True, "transaction": TX}
            service.settle = settle
            with self.shop(kind, service) as s:
                payment = payment_for(s.open())
                with socket.create_connection(("127.0.0.1", s.port)) as c:
                    header = base64.b64encode(json.dumps(payment).encode()).decode()
                    c.sendall(f"GET /paid HTTP/1.1\r\nhost: 127.0.0.1\r\npayment-signature: {header}\r\n\r\n".encode())
                    self.assertTrue(asked.wait(20), "/settle was never asked")
                time.sleep(0.5)   # the shop sees that the connection is closed
                gone.set()
                until = time.monotonic() + 20
                while (got := s.ask(payment))[0] != 200 and time.monotonic() < until:
                    self.assertNotIn("payment-required", got[1], "a new offer for a payment that went through")
                    time.sleep(0.2)
                self.assertEqual(got[0], 200, got)
                self.assertIn(b"content", got[2])
                self.assertEqual(service.settled, 1, "charged once")

    def test_only_the_transfer_hands_the_goods_over(self) -> None:
        words = ("duplicate_settlement", "invalid_exact_evm_nonce_already_used", "invalid_exact_evm_transaction_failed")
        firsts: tuple[dict | None, ...] = (None, {"success": True},
                                           {"success": True, "transaction": TX, "network": "eip155:8453"},
                                           {"success": False, "errorReason": "insufficient_funds"})
        for kind in self.both():
            with self.shop(kind, node=True) as s:
                offer = s.open()
                for first in firsts:
                    for word in words:
                        for on_chain in (False, True):
                            payment = payment_for(offer)
                            s.service.settled, s.service.transfer = 0, payment if on_chain else None
                            no = {"success": False, "errorReason": word}
                            s.service.settle = lambda n, p, a=first, no=no: a if n == 1 else no
                            self.assertNotEqual(s.ask(payment)[0], 200, (first, word))
                            got = s.ask(payment)
                            if on_chain:
                                self.assertEqual(got[0], 200, (first, word, got))
                            else:
                                self.names_it(got, payment)

    def test_what_was_bought_at_one_shop_buys_nothing_at_another(self) -> None:
        """Two shops, one address to be paid at, a record each. The second hears "seen before" on its own first try, and goes on
        refusing after a restart, though the transfer to its address is on the chain."""
        for kind in self.both():
            for word in ("duplicate_settlement", "invalid_exact_evm_nonce_already_used"):
                service = Service()
                self.addCleanup(service.close)
                path = os.path.join(self.dir, kind + ".jsonl")
                with contextlib.suppress(FileNotFoundError):
                    os.remove(path)
                with self.shop(kind, service, node=True) as other:
                    payment = payment_for(other.open())   # bought at a shop that isn't here: its transfer is on the chain
                    service.transfer = payment
                    service.settle = lambda n, p, w=word: {"success": False, "errorReason": w}
                    for _ in range(2):
                        self.names_it(other.ask(payment), payment)
                with self.shop(kind, service, node=True) as again:
                    again.open()
                    for _ in range(2):
                        self.names_it(again.ask(payment), payment)

    def test_a_payment_in_another_spelling_buys_nothing_more(self) -> None:
        for kind in self.both():
            with self.shop(kind, node=True) as s:
                payment = payment_for(s.open())
                bought = s.ask(payment)
                self.assertEqual(bought[0], 200)
                s.service.transfer = payment
                s.service.settle = lambda n, p: {"success": False, "errorReason": "duplicate_settlement"}
                a, sig = payment["payload"]["authorization"], payment["payload"]["signature"]
                big = {**a, "from": "0x" + a["from"][2:].upper(), "nonce": "0x" + a["nonce"][2:].upper()}
                again = [(p, payment) for p in ("/paid/", "/PAID", "/%70aid", "//paid", "/paid?x=1")] + [
                    ("/paid", {**payment, "payload": {**payment["payload"], "extra": 1}}),
                    ("/paid", {**payment, "payload": {"authorization": dict(reversed(a.items())), "signature": sig}}),
                    ("/paid", {**payment, "payload": {"signature": "0x" + sig[2:].upper(), "authorization": big}}),
                    ("/paid", {**payment, "payload": {"signature": sig, "authorization": {**a, "value": "0" + a["value"]}}})]
                for path, p in again:
                    for _ in range(3):
                        got = s.ask(p, path)
                        self.assertTrue(got[0] != 200 or got[2] == bought[2], (path, got))
                self.assertEqual(s.service.settled, 1, "and nobody was asked again")


class Refused(Case):
    """XC-498: a buyer who was never charged is given the offer again; a buyer who may have been charged never is."""

    def test_no_money_at_the_one_call_of_a_try_brings_the_offer_again(self) -> None:
        # /verify said yes, and the payer's money went before /settle: the one call of the try says so. Nobody was charged, so
        # the answer carries the offer and says it, with and without a look-up, in both languages. The record keeps the payment
        # all the same, and a word other than "no money" about it ends the offers for good.
        # The words: the specification's own, and the stock packages' in the scheme exact (TypeScript 2.34.0, Python 2.32.0).
        for kind in self.both():
            for word in ("insufficient_funds", "invalid_exact_evm_insufficient_balance"):
                for node in (False, True):
                    with self.shop(kind, node=node) as s:
                        payment = payment_for(s.open())
                        s.service.settle = lambda n, p, word=word: {"success": False, "errorReason": word}
                        # the same answer each time the same payment comes: no money is no case for the seller's desk
                        for which in ("the first try", "the second", "the third"):
                            with self.subTest(kind=kind, word=word, node=node, which=which):
                                got = s.ask(payment)
                                self.assertEqual(got[0], 402, got)
                                self.assertIn("payment-required", got[1], "nobody was charged: the offer again")
                                said = json.loads(got[2])
                                self.assertIn("nobody was charged", said["error"])
                                self.assertEqual(said["payment"], payment["payload"]["authorization"]["nonce"])
                        # once another word comes, the record holds the payment as before: named, no offer
                        s.service.settle = lambda n, p: {"success": False, "errorReason": "duplicate_settlement"}
                        self.names_it(s.ask(payment), payment)
                        s.service.settle = lambda n, p, word=word: {"success": False, "errorReason": word}
                        self.names_it(s.ask(payment), payment)

    def test_no_money_after_a_pending_answer_inside_the_same_try_brings_no_offer(self) -> None:
        # the package asks /settle a second time by itself after "pending" and hands on the second answer alone: the money
        # may have moved at the first call, so "no money" is not the first word about this payment, and no offer goes out
        for kind in self.both():
            with self.shop(kind) as s:
                payment = payment_for(s.open())
                s.service.settled = 0
                s.service.settle = lambda n, p: ({"success": False, "errorReason": "settlement_pending", "transaction": TX}
                                                 if n == 1 else {"success": False, "errorReason": "insufficient_funds"})
                first = s.ask(payment)
                self.assertIn(first[0], (402, 409), (kind, first))
                self.assertNotIn("payment-required", first[1], (kind, "the money may have moved: no offer"))
                self.assertEqual(s.service.settled, 2, "the package asked /settle again by itself inside the one try")
                self.names_it(s.ask(payment), payment)

    def test_pending_with_a_transaction_and_then_no_money_names_the_payment_at_once(self) -> None:
        # "pending" WITH a transaction, then "no money", inside one try: the money may have moved at the first call. No offer,
        # and the FIRST answer is the record's own: it names the payment and says what to do, with and without a look-up that
        # finds nothing. (It was the SDK's bare 402 with the body {}: the one buyer whose money may have moved had no name
        # to ask with.)
        for kind in self.both():
            for node in (False, True):
                with self.subTest(kind=kind, node=node), self.shop(kind, node=node) as s:
                    payment = payment_for(s.open())
                    s.service.settled = 0
                    s.service.settle = lambda n, p: ({"success": False, "errorReason": "settlement_pending", "transaction": TX}
                                                     if n == 1 else {"success": False, "errorReason": "insufficient_funds"})
                    first = s.ask(payment)
                    self.assertEqual(s.service.settled, 2, "the package asked /settle again by itself inside the one try")
                    self.names_it(first, payment)
                    self.assertIn("send the same one again", json.loads(first[2])["error"])
                    self.names_it(s.ask(payment), payment)

    def test_a_shop_that_gives_no_count_of_its_settle_calls_names_the_payment_and_makes_no_offer(self) -> None:
        # the file is copied without the server beside it: sell() gets no count of the /settle calls. "No money" can then not
        # be told from the second word about a call that moved the payment: no offer, and the answer is the record's own, named
        def without_the_count(folder: str) -> None:
            for name, new, cut in (("server.mjs", "no-count.mjs", ", settleCalls: counted.calls }"),
                                   ("server.py", "no_count.py", ",\n     settle_calls=counted.calls)")):
                if os.path.exists(os.path.join(folder, name)):
                    with open(os.path.join(folder, name), encoding="utf-8") as f:
                        text = f.read()
                    self.assertEqual(text.count(cut), 1, f"{name} gives the count in other words than this test cuts")
                    with open(os.path.join(folder, new), "w", encoding="utf-8") as f:
                        f.write(text.replace(cut, " }" if name.endswith(".mjs") else ")"))
        for kind in self.both():
            script = "no-count.mjs" if kind == "express" else "no_count.py"
            with self.shop(kind, script=script, prepare=without_the_count) as s:
                payment = payment_for(s.open())
                s.service.settle = lambda n, p: {"success": False, "errorReason": "insufficient_funds"}
                first, second = s.ask(payment), s.ask(payment)
                self.names_it(first, payment)
                self.assertIn("send the same one again", json.loads(first[2])["error"])
                self.names_it(second, payment)   # as every open payment at its next try: "not confirmed; ask us about it"

    def test_a_write_that_fails_before_the_call_asks_nobody_and_names_the_payment_in_one_voice(self) -> None:
        # the mark that a call is on its way can't be written: nobody is asked, and both languages answer 503 with the SAME
        # words and the payment's name: it was asked about here before, so it is not called uncharged
        said = {}
        for kind in self.both():
            with self.shop(kind) as measure:   # how large the file is after one "no money" try: two lines
                payment = payment_for(measure.open())
                measure.service.settle = lambda n, p: {"success": False, "errorReason": "insufficient_funds"}
                self.assertEqual(measure.ask(payment)[0], 402)
                two_lines = os.path.getsize(measure.record)
            os.remove(os.path.join(self.dir, kind + ".jsonl"))
            with self.shop(kind, most=two_lines + 200) as s:   # the third line, the mark, doesn't fit
                payment = payment_for(s.open())
                s.service.settle = lambda n, p: {"success": False, "errorReason": "insufficient_funds"}
                first = s.ask(payment)
                self.assertEqual((first[0], "payment-required" in first[1], s.service.settled), (402, True, 1), first)
                status, headers, body = s.ask(payment)
                self.assertEqual((status, s.service.settled), (503, 1), (kind, body, "nobody is asked without the mark"))
                self.assertNotIn("payment-required", headers)
                said[kind] = json.loads(body)
                self.assertEqual(said[kind].get("payment"), payment["payload"]["authorization"]["nonce"], (kind, body))
                said[kind].pop("payment")
        if len(said) == 2:
            self.assertEqual(said["express"], said["fastapi"])
            words = "the request could not be handled; the payment is not final; send the same one again"
            self.assertEqual(said["express"], {"error": words})

    def test_no_money_before_and_after_the_shop_starts_anew_brings_the_offer(self) -> None:
        # the file holds, in the payment's own line, that every word about it so far was "no money": a shop that starts anew
        # gives the buyer who was never charged the same answer as before, each time, and doesn't send them to the seller's desk
        for kind in self.both():
            for node in (False, True):
                service = Service()
                self.addCleanup(service.close)
                service.settle = lambda n, p: {"success": False, "errorReason": "insufficient_funds"}
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(self.dir, kind + ".jsonl"))
                with self.shop(kind, service, node=node) as first:
                    payment = payment_for(first.open())
                    before = first.ask(payment)
                    self.assertEqual((before[0], "payment-required" in before[1]), (402, True), (kind, node, before))
                for start in ("the first start anew", "the second"):
                    with self.shop(kind, service, node=node) as later:
                        later.open()
                        for which in ("the first try", "the second"):
                            with self.subTest(kind=kind, node=node, start=start, which=which):
                                got = later.ask(payment)
                                self.assertEqual(got[0], 402, got)
                                self.assertIn("payment-required", got[1], "nobody was charged, the file says so: the offer")
                                said = json.loads(got[2])
                                self.assertIn("nobody was charged", said["error"])
                                self.assertEqual(said["payment"], payment["payload"]["authorization"]["nonce"])

    def test_a_call_without_an_answer_while_the_shop_falls_over_ends_the_offers(self) -> None:
        # no money; then the same payment again, and the shop falls over while its call of /settle has no answer yet: that call
        # may have moved the money. The file said that a call was on its way BEFORE it left, so the shop that starts anew
        # makes no offer, whatever is said about the payment afterwards
        for kind in self.both():
            for node in (False, True):
                service = Service()
                self.addCleanup(service.close)
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(self.dir, kind + ".jsonl"))
                with self.shop(kind, service, node=node) as first:
                    payment = payment_for(first.open())

                    def settle(n: int, _p: dict, dying: Shop = first) -> dict | None:
                        if n == 2:
                            dying.process.kill()
                            return None
                        return {"success": False, "errorReason": "insufficient_funds"}
                    service.settle = settle
                    before = first.ask(payment)
                    self.assertEqual((before[0], "payment-required" in before[1]), (402, True), (kind, node, before))
                    with self.assertRaises(OSError):
                        first.ask(payment)
                self.assertEqual(service.settled, 2, "the second call left before the shop fell over")
                with self.shop(kind, service, node=node) as second:
                    second.open()
                    for which in ("the first try", "the second"):
                        with self.subTest(kind=kind, node=node, which=which):
                            self.names_it(second.ask(payment), payment)


class File(Case):
    def test_no_signature_no_header_and_0600(self) -> None:
        for kind in self.both():
            with self.shop(kind) as s:
                payment = payment_for(s.open())
                self.assertEqual(s.ask(payment)[0], 200)
                with open(s.record, encoding="utf-8") as f:
                    text = f.read().lower()
                self.assertIn(payment["payload"]["authorization"]["nonce"].lower(), text)
                self.assertNotIn(payment["payload"]["signature"][2:].lower(), text)
                self.assertNotIn(base64.b64encode(json.dumps(payment).encode()).decode()[:200].lower(), text)
                for path in (s.record, s.record + ".lock"):
                    self.assertEqual(os.stat(path).st_mode & 0o777, 0o600, path)

    def test_how_long_and_how_large(self) -> None:
        """Both files' own functions: an old payment goes when its time and keepSeconds are over, and a full file takes no new
        one."""
        script = {"express": """
import { openPayments } from "./payment-record.mjs";
const [file, keepSeconds, maxBytes, age] = process.argv.slice(2), now = Math.floor(Date.now() / 1000);
const r = openPayments(file, { keepSeconds: Number(keepSeconds), maxBytes: Number(maxBytes) });
const p = { key: "a:b", ref: "b", validBefore: now - Number(age), state: "settled", requirements: {}, body: "x".repeat(200) };
if (age) r.write(p, { room: true });
console.log(r.payments.size); process.exit(0);""", "fastapi": """
import sys, time
from payment_record import Payments
file, keep, most, *age = sys.argv[1:]
r = Payments(file, keep_seconds=int(keep), max_bytes=int(most))
p = {"key": "a:b", "ref": "b", "state": "settled", "requirements": {"a": 1}, "body": "x" * 200}
if age: r.write({**p, "valid_before": int(time.time()) - int(age[0])}, room=True)
print(len(r.known))"""}
        for kind in self.both():
            folder = shop_folder(kind)
            self.addCleanup(shutil.rmtree, folder, True)
            name = "options.mjs" if kind == "express" else "options.py"
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(script[kind])

            def run(*args: str, folder: str = folder, name: str = name, kind: str = kind) -> subprocess.CompletedProcess[str]:
                return subprocess.run([*command(kind, name), "r.jsonl", *args], cwd=folder, capture_output=True,
                                      text=True, timeout=120)
            self.assertEqual(run("3600", "100000", "100").returncode, 0)
            self.assertEqual(run("3600", "100000").stdout.strip(), "1", "100 seconds over its time, kept for an hour")
            self.assertEqual(run("50", "100000").stdout.strip(), "0", "kept for 50 seconds alone")
            full = run("3600", "100", "0")
            self.assertNotEqual(full.returncode, 0)
            self.assertIn("is full (100 bytes)", full.stderr)


class Page(Case):
    def test_the_limits_are_said_first(self) -> None:
        for name in ("README.md", "express/payment-record.mjs", "fastapi/payment_record.py"):
            with self.subTest(name), open(os.path.join(HERE, name), encoding="utf-8") as f:
                head = " ".join(re.sub(r"^(//|#) ?", "", x) for x in f.read().split("\n")[:45])
                for said in ("does not do", "one process for each file", "shared store", "in clear", "holds the signed payment",
                             "not audited", "no load was measured", "that you were paid",
                             "an address of its own"):
                    self.assertIn(said, re.sub(r"\s+", " ", head).lower())

    def test_a_shop_is_paid_at_the_address_it_is_given_and_does_not_start_without_one(self) -> None:
        # Both were paid at the address the specification prints. A shop that remembers over a restart can't make up a new one.
        for kind in ("express", "fastapi"):
            with self.subTest(kind=kind):
                folder, service = shop_folder(kind), Service()
                self.addCleanup(shutil.rmtree, folder, True)
                env = {**os.environ, "PAY_TO_EVM": "", "X402_FACILITATOR_URL": service.url, "PORT": str(free_port())}
                p = subprocess.run(command(kind), cwd=folder, env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual((p.returncode, p.stderr.strip()),
                                 (1, "Set PAY_TO_EVM to your own address on Base Sepolia: this shop is paid there."))
                self.assertFalse(os.path.exists(os.path.join(folder, "payments.jsonl")))
                shop = Shop(kind, service, os.path.join(self.dir, kind + "-paid.jsonl"))
                self.addCleanup(shop.kill)
                self.assertEqual([a["payTo"] for a in shop.open()["accepts"]], [PAY_TO])

    def test_ci_runs_both(self) -> None:
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("python -m unittest -v tests.test_payment_record", text)
        for kind in ("Express", "FastApi"):
            self.assertTrue(hasattr(sys.modules[__name__], kind))


if __name__ == "__main__":
    unittest.main()
