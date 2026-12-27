"""--start of `x402conf resource` and `x402conf live`: the user's server and the stand-in for the payment service it asks
when it starts, both started for one unpaid run and ended with it. ts/src/start-option.ts, ts/src/handed.ts and the list in
ts/src/double.ts are its twins, and say the same words.

Nothing is paid: these two commands send no payment, so the stand-in is asked what it supports and nothing else. It never
says yes to a /verify or a /settle; each one is refused, counted and told in the report. It needs no Node."""
from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import IO, Any, Final

from . import pacing as PG

VARIABLE: Final = "X402_FACILITATOR_URL"
MARK: Final = "[your server] "
WAIT_S: float = 60.0    # how long the server may take until its address answers
GRACE_S: float = 3.0    # between SIGTERM and SIGKILL
LONGEST: Final = 65_536   # a line without an end is passed on in pieces

# The networks the stand-in names, as ts/src/double.ts has them: the two the suite grades first, then every one the stock
# packages know. Named is not paid. A test holds the two lists against each other.
GRADED: Final = ("solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "eip155:84532")
CHAINS: Final = (
    1, 10, 14, 50, 51, 56, 130, 137, 143, 146, 196, 480, 988, 999, 1328, 1329, 1439, 1514, 1776, 2201, 2741, 3338, 4326, 4663,
    4689, 4801, 5042, 8453, 10143, 11124, 31611, 31612, 36900, 38833, 41923, 42161, 42220, 43111, 43113, 43114, 57073, 59144,
    72344, 80002, 81224, 98866, 181228, 190415, 421614, 723487, 743111, 5042002, 11142220, 11155111, 11155420, 324705682)
LISTED: Final = (*GRADED, "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z",
                 *(f"eip155:{c}" for c in CHAINS))
FEE_PAYER: Final = "7qh9desy2heGLYjuajFizUcK47AKxBXWBVFu7GgLU6XS"   # a published test key: see double.ts
EVM_SIGNER: Final = "0x000000000000000000000000000000000000dEaD"
UNLISTED: Final = (
    f"If its error says that the payment service does not support a network: the suite's stand-in lists {len(LISTED)} "
    "networks, every one the stock x402 packages know among them, and a network outside that list, one of your own for "
    "example, can't be listed in advance. Name it to probe, live or resource with --offers NETWORK, or leave it out of the "
    "route for this run (the run sets X402_FACILITATOR_URL, which your server can go by) and keep one the suite "
    "grades beside it")


class NotStarted(Exception):
    """The run could not be made: nothing was graded, and the message says why."""


def arguments(p: argparse.ArgumentParser, what: str) -> None:
    p.add_argument("--start", metavar="COMMAND", default=None,
                   help=f"the command that starts {what}, for an address on this machine. A stand-in for its payment service "
                        f"is started beside it and its address given in {VARIABLE}; nothing is paid. The run waits up to "
                        f"{WAIT_S:g} s for an answer, asking with unpaid GETs, and ends the command and all it started. What "
                        f"it prints goes to stderr, with {MARK.strip()} before each line")
    p.add_argument("--facilitator-env", metavar="NAME", action="append", default=None,
                   help="with --start: a variable your server reads its payment service's address from, when it isn't "
                        f"{VARIABLE}; as often as you need. A name such as PATH is refused")
    p.add_argument("--offers", metavar="CAIP-2", action="append", default=None,
                   help="with --start: a network your route offers that the stand-in doesn't list, e.g. eip155:31337, so that "
                        "your server starts; as often as you need")


def variable_problem(name: str) -> str | None:
    said = json.dumps(name[:60], ensure_ascii=False)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        return (f"--facilitator-env {said} is no variable name: letters, digits and underscores alone, and no digit first. "
                "Nothing was started")
    if name in ("PATH", "NODE_OPTIONS") or name.startswith(("LD_", "DYLD_", "PYTHON")):
        return (f"--facilitator-env {said} is refused: a loader reads that variable to find or change the programs it runs, "
                "so it can't hold an address. Name the variable your server reads its payment service from. "
                "Nothing was started")
    return None


def network_problem(network: str) -> str | None:
    if re.fullmatch(r"[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}", network):
        return None
    return (f"--offers {json.dumps(network[:60], ensure_ascii=False)} is no network name as an offer has it, e.g. eip155:8453. "
            "Nothing was started")


def problem(command: str | None, names: Sequence[str] | None, offers: Sequence[str] | None,
            urls: Sequence[str]) -> str | None:
    """Why the three options can't be used as they were given; said before anything is started or sent."""
    if command is None:
        given = "--facilitator-env" if names else "--offers" if offers else None
        return f"{given} goes with --start" if given else None
    if not command.strip() or not all(_here(u) for u in urls):
        return ("--start goes with an address on this machine, and with a command: the run starts it and waits until it "
                "answers there. Nothing was started")
    return next((p for p in (*map(variable_problem, names or ()), *map(network_problem, offers or ())) if p), None)


def _here(url: str) -> bool:
    try:
        u = urllib.parse.urlsplit(url)
        return u.scheme in ("http", "https") and u.port != 0 and PG.is_loopback(url)
    except ValueError:
        return False


class StandIn:
    """GET /supported, and a no to everything else, on 127.0.0.1."""

    def __init__(self, offers: Sequence[str] = (), not_on: Sequence[int] = ()) -> None:
        kinds = [{"x402Version": 2, "scheme": "exact", "network": n,
                  **({"extra": {"feePayer": FEE_PAYER}} if n.startswith("solana:") else {})}
                 for n in dict.fromkeys((*LISTED, *offers))]
        supported = {"kinds": kinds, "extensions": [], "signers": {"solana:*": [FEE_PAYER], "eip155:*": [EVM_SIGNER]}}
        self.calls: list[str] = []
        calls = self.calls

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802
                calls.append(self.path)
                self._say(200, supported) if self.path == "/supported" else self._say(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                calls.append(self.path)
                try:
                    size = min(max(0, int(self.headers.get("content-length") or 0)), 1 << 20)
                    asked = json.loads(self.rfile.read(size))
                    network = str(asked["paymentRequirements"]["network"])[:100]
                except (ValueError, KeyError, TypeError):
                    network = GRADED[0]
                if self.path == "/verify":
                    return self._say(200, {"isValid": False, "invalidReason": "unpaid_run"})
                if self.path == "/settle":
                    return self._say(200, {"success": False, "errorReason": "unpaid_run", "transaction": "",
                                           "network": network})
                return self._say(404, {"error": "not found"})

            def _say(self, status: int, body: Any) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        held = []   # the system may hand out the port the user's server is about to take: it is kept until another is there
        try:
            while True:
                self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                if self.httpd.server_port not in not_on:
                    break
                held.append(self.httpd)
        finally:
            for h in held:
                h.server_close()
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def told(self) -> dict[str, Any]:
        verify, settle = self.calls.count("/verify"), self.calls.count("/settle")
        return {"url": self.url, "supported": self.calls.count("/supported"), "verify": verify, "settle": settle,
                **({"note": f"the server asked the suite's stand-in {verify} time(s) to /verify and {settle} time(s) to "
                            "/settle a payment, and this run sends no payment: each was refused"} if verify + settle else {})}

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def _pass_on(out: IO[bytes]) -> None:
    """What the server prints, to stderr, with a mark before each line: stdout is the report's. A log breaks a line at a bare
    carriage return too, so what follows one has the mark as well."""
    with contextlib.suppress(ValueError, OSError):
        while line := out.readline(LONGEST):
            text = line.decode("utf-8", "replace").removesuffix("\n").removesuffix("\r")
            sys.stderr.write(MARK + text.replace("\r", "\n" + MARK) + "\n")
            sys.stderr.flush()


class Command:
    """The user's command, in a process group of its own. The group is known by the number the start gave back: no process is
    looked for by its name, and once nothing of the group is left nothing is sent to that number again."""

    def __init__(self, command: str, env: dict[str, str]) -> None:
        self.child = subprocess.Popen(command, shell=True, start_new_session=True, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, **env})
        self.over = False
        self.readers = [threading.Thread(target=_pass_on, args=(s,), daemon=True)
                        for s in (self.child.stdout, self.child.stderr)]
        for r in self.readers:
            r.start()

    def left(self) -> bool:
        """Whether anything of the group is left."""
        if self.over:
            return False
        ended = self.child.poll() is not None
        try:
            os.killpg(self.child.pid, 0)
        except OSError:
            self.over = ended
        return not self.over

    def send(self, sig: int) -> None:
        if self.left():
            with contextlib.suppress(OSError):
                os.killpg(self.child.pid, sig)

    def ended(self) -> str | None:
        code = self.child.poll()
        how = signal.Signals(-code).name if code is not None and code < 0 else f"code {code}"
        return None if code is None else f"your server (--start) exited with {how}"

    def end(self) -> None:
        for sig, wait in ((signal.SIGTERM, GRACE_S), (signal.SIGKILL, 5.0)):
            self.send(sig)
            until = time.monotonic() + wait
            while self.left() and time.monotonic() < until:
                time.sleep(0.02)
        for r in self.readers:
            r.join(1.0)


class Started:
    def __init__(self) -> None:
        self.command: Command | None = None
        self.stand_in: StandIn | None = None
        self.said: dict[str, Any] = {}
        self.before: dict[int, Any] = {}
        self.early: int | None = None

    def begin(self, command: str, urls: Sequence[str], names: Sequence[str], offers: Sequence[str]) -> None:
        for u in urls:
            if _taken(u):
                raise NotStarted(f"something is already answering at {u} before --start ran; refusing to grade a server this "
                                 "run did not start. Stop it or use a free port")
        self.stand_in = StandIn(offers, [_port(u) for u in urls])
        self._until_done()
        # A signal between the start and the assignment is kept for the line after it: the group's number is not known before.
        self.command = Command(command, dict.fromkeys((VARIABLE, *names), self.stand_in.url))
        if self.early is not None:
            self._stopped(self.early)
        until = time.monotonic() + WAIT_S
        for u in urls:
            while not _answers(u, max(0.05, min(2.0, until - time.monotonic()))):
                if why := self.command.ended():
                    raise NotStarted(f"{why} before it answered at {u}" + (f". {UNLISTED}" if self.stand_in.calls else ""))
                if time.monotonic() >= until:
                    raise NotStarted(f"no answer from {u} within {WAIT_S:g} s of --start")
                time.sleep(0.2)
            if why := self.command.ended():
                raise NotStarted(f"{why} before it answered at {u}")

    def _until_done(self) -> None:
        """A group of its own would outlive this program: when it is told to stop, the group is ended first."""
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                self.before[sig] = signal.signal(sig, lambda s, _f: self._stopped(s))

    def _stopped(self, sig: int) -> None:
        if self.command is None:
            self.early = sig
            return
        self.command.send(signal.SIGKILL)
        signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)

    def end(self) -> dict[str, Any]:
        """Ends the command with all it started, and the stand-in; the second time it does nothing."""
        command, stand_in = self.command, self.stand_in
        try:
            if command:
                command.end()
        finally:
            if stand_in:
                self.said = stand_in.told()
                stand_in.close()
                self.stand_in = None
            for sig, was in self.before.items():
                signal.signal(sig, was)
            self.before = {}
        return self.said


def _port(url: str) -> int:
    u = urllib.parse.urlsplit(url)
    return u.port or (443 if u.scheme == "https" else 80)


def _taken(url: str) -> bool:
    """Whether anything takes a connection there, also a server that is slow to answer."""
    try:
        with socket.create_connection((urllib.parse.urlsplit(url).hostname or "", _port(url)), 1.5):
            return True
    except TimeoutError:
        return True
    except OSError:
        return False


def _answers(url: str, timeout: float) -> bool:
    try:
        with PG.urlopen_no_redirect(url, timeout=timeout):
            return True
    except urllib.error.HTTPError as e:
        e.close()
        return True
    except (OSError, http.client.HTTPException):
        return False


_open: list[Started] = []


def start(command: str | None, urls: Sequence[str], names: Sequence[str] | None,
          offers: Sequence[str] | None) -> None:
    """Starts what --start names, and does nothing without it. finish() or close() ends it."""
    if command is None:
        return
    s = Started()
    _open.append(s)   # before it begins: close() has to find what a start that broke off left behind
    s.begin(command, urls, names or (), offers or ())


def finish() -> dict[str, Any]:
    """After the last question: ends both, and gives what the report says of the stand-in. NotStarted when the server had
    ended by itself."""
    if not _open:
        return {}
    s = _open[-1]
    why = s.command.ended() if s.command else None
    told = close()
    if why:
        raise NotStarted(f"{why} during the run; the results are not trustworthy")
    return told


def close() -> dict[str, Any]:
    """Ends what is open, whatever came of the run; {"stand_in": ...} for the report, or {}."""
    said: dict[str, Any] = {}
    while _open:
        said = _open.pop().end() or said
    if said.get("note"):
        print(f"x402conf: {said['note']}", file=sys.stderr)
    return {"stand_in": said} if said else {}
