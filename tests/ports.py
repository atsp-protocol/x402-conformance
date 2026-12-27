"""Ports of 127.0.0.1 for a server that is started later, by a command that takes the number.

A number that the system hands out is free only until something else takes it: any connection that goes out and any
other test's port 0 is numbered from the same range, and a shop needs a second or more to start. test_payment_record
met that on 26 Dec 2026: "address already in use". So these ports come from below that range, as ts/test/ports.ts does it
for Node. A process claims a window by a socket that it keeps for as long as it lives, so no two processes hold one, and a
killed one leaves nothing behind. Its ports are handed out in turn: one comes again only after the whole window was used.

Who has which: 12000 to 19999 here, 20000 to 29999 ts/test/ports.ts, 30000 to 32767 tools/catalog_walk.py, and from 32768
the system (Linux; 49152 on macOS). tests/test_ports.py holds them apart."""
from __future__ import annotations

import os
import socket
import threading

BASE, WINDOW, WINDOWS = 12000, 80, 100   # a window's first port is its claim, and is never handed out

_lock = threading.Lock()
_held: dict[int, tuple[socket.socket, int]] = {}   # by process: a forked one claims a window of its own
_turn = 0


def _window() -> int:
    """The first port of this process's window."""
    pid = os.getpid()
    if pid not in _held:
        for i in range(WINDOWS):
            first, s = BASE + (pid + i) % WINDOWS * WINDOW, socket.socket()
            try:
                s.bind(("127.0.0.1", first))
                s.listen(1)
            except OSError:
                s.close()
                continue
            _held[pid] = (s, first)
            break
        else:
            raise RuntimeError(f"no free window of ports between {BASE} and {BASE + WINDOW * WINDOWS - 1}")
    return _held[pid][1]


def _free(port: int, just_closed: bool) -> bool:
    with socket.socket() as s:
        if just_closed:   # a server that has ended leaves its port waiting for a while: the next one may have it
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def free_port() -> int:
    global _turn
    with _lock:
        first = _window()
        for just_closed in (False, True):
            for _ in range(WINDOW - 1):
                port = first + 1 + _turn % (WINDOW - 1)
                _turn += 1
                if _free(port, just_closed):
                    return port
    raise RuntimeError(f"no free port in this process's window, {first + 1} to {first + WINDOW - 1}")
