"""One guard around the facilitator client, in one line: keep_open(HTTPFacilitatorClient({...})), or the same around the
Sync client. Once /settle was asked for a payment and gave no clear yes, the money may have moved: the payment is OPEN.
If /verify is then asked again it can refuse a payment that went through, and a refusal is answered with a new offer: a
buyer who takes that pays twice. So an open payment is not verified again for the terms it was verified for. It goes to
/settle once more: a yes serves, and anything else ends the request without an offer. The answer names the payment, in
PAYMENT-RESPONSE, and says to send the same one again. Of copies that come together one goes to /settle.

WHAT IT HOLDS. The payments that are open now: in memory, or, with a file's name as the second argument or in
X402_OPEN_PAYMENTS, in that file as well, so that a restart doesn't forget them. No signature stands there, only hashes, the
payer and the time. One process for each file: the operating system's lock on <file>.lock says so, and lets go when the
process ends (Linux and macOS, on a disk of their own; on Windows it is msvcrt's lock, which was not tried). Several workers
need a store that they share in its place. Each payment waits for the disk. After 30 days an entry may go.

WHAT IT DOESN'T. It doesn't look at the chain: a payment stays open until the service says yes. It does nothing for a
payment that got its clear yes and whose buyer hung up before the content came. A shop that sells takes
examples/payment-record, which does both. The same guard in TypeScript: ts/example/open-payments.ts."""

from __future__ import annotations

import base64
import hashlib
import inspect
import json
import logging
import os
import re
import threading
import time
from typing import Any

from x402.schemas import SettleResponse, VerifyResponse

log = logging.getLogger("open-payments")
# As the ONE answer of the ONE call for a payment these say that nobody was charged: then the payment is not open. It is
# refused from then on with that reason, without a question to the service, so that its buyer gets the offer again.
NOBODY_CHARGED = {"insufficient_funds", "invalid_exact_evm_insufficient_balance", "invalid_exact_evm_insufficient_funds"}
DAYS_30 = 30 * 24 * 3600 * 1000
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _solana(text: str) -> bytes:
    """The signed transaction, however its base64 is written."""
    kept = re.sub(r"[^A-Za-z0-9+/]", "", text.split("=")[0].replace("-", "+").replace("_", "/"))
    kept = kept[:-1] if len(kept) % 4 == 1 else kept
    return base64.b64decode(kept + "=" * (-len(kept) % 4))


def _number(text: str) -> str:
    """The nonce of Permit2 is a number, and "1", "01" and "0x1" are one."""
    m = re.fullmatch(r"0[xX]0*([0-9a-fA-F]{1,64})|0*([0-9]{1,78})", text)
    return text if m is None else str(int(m[1], 16) if m[1] else int(m[2]))


def _signed_part(raw: bytes) -> bytes:
    """Of a Solana transaction what was SIGNED: the message behind the signatures, to its own end. The first signature is the
    fee payer's, and anybody can write into its place while it is empty; a byte behind the message was signed by nobody, and a
    reader drops it. What can't be walked is taken whole."""
    start = 1 + 64 * (raw[0] if raw else 0)
    if not raw or not 1 <= raw[0] <= 127 or len(raw) <= start:
        return raw
    at = start

    def count() -> int:
        """Solana's short form: seven bits in a byte, three bytes at most, the shortest form alone."""
        nonlocal at
        n = 0
        for i in range(3):
            b = raw[at]
            at += 1
            if i and not b:
                break
            n += (b & 127) << 7 * i
            if b < 128:
                return n
        raise ValueError

    try:
        versioned = raw[start] >= 128
        if versioned:
            if raw[start] != 128:
                raise ValueError
            at += 1
        at += 3  # the header, then the keys and the blockhash
        n = count()
        at += 32 * n + 32
        for before in (1, 32) if versioned else (1,):  # the instructions, and the look-up tables of version 0
            for _ in range(count()):
                at += before
                for _ in range(2):
                    n = count()
                    at += n
        return raw[start:at] if at <= len(raw) else raw[start:]
    except (IndexError, ValueError):
        return raw[start:]


def payment_name(payment: Any) -> str:
    """What one payment is, however its header is written: the network, the token, and what its payer signed."""
    accepted = getattr(payment, "accepted", None)
    network = getattr(accepted, "network", None) or getattr(payment, "network", None)
    return f"{network or ''} {getattr(accepted, 'asset', None) or ''} ".lower() + _signed_name(payment)


def _signed_name(payment: Any) -> str:
    """The payer and the nonce, the signed message on Solana, else its text."""
    p = getattr(payment, "payload", None) or {}
    a = p.get("authorization") or p.get("permit2Authorization") or {}
    if isinstance(a, dict) and isinstance(a.get("from"), str) and a.get("nonce") is not None:
        return f"{a['from']} {a['nonce'] if p.get('authorization') else _number(str(a['nonce']))}".lower()
    tx = p.get("transaction")
    if not isinstance(tx, str):
        return json.dumps(p, sort_keys=True, default=str)
    return base64.b64encode(_signed_part(_solana(tx))).decode()


def _key(payment: Any) -> str:
    """What the guard and its file know a payment by. A hash: on Solana the name is what was signed."""
    return _sha256(payment_name(payment))


def _shown(payment: Any) -> str:
    """The payment by a name that is safe to show: the nonce of an authorization, or on Solana the first signature that is
    there, in base58. The very first is the fee payer's, often the payment service's own, and its place is empty until
    /settle; where no place is filled, the hash of what was signed names it. Never the transaction itself: a signed payment
    is as good as money until it is settled."""
    p = getattr(payment, "payload", None) or {}
    a = p.get("authorization") or p.get("permit2Authorization") or {}
    if isinstance(a, dict) and a.get("nonce") is not None:
        return str(a["nonce"])
    tx = p.get("transaction")
    raw = _solana(tx) if isinstance(tx, str) else b""
    for i in range(raw[0] if raw else 0):
        signature = raw[1 + 64 * i:65 + 64 * i]
        if len(signature) < 64:
            break
        if any(signature):
            n, name = int.from_bytes(signature, "big"), ""
            while n:
                n, rest = divmod(n, 58)
                name = BASE58[rest] + name
            return "1" * (64 - len(signature.lstrip(b"\0"))) + name
    return f"sha256 {_sha256(_signed_name(payment))}"


def _opened_by(payment: Any, terms: Any) -> str:
    """The signature that paid, and the terms, as a hash: who sends only the payer and the nonce is verified like anybody, and
    a payment left open at a cheap route is no payment for a dearer one."""
    signature = (getattr(payment, "payload", None) or {}).get("signature")
    price = getattr(terms, "amount", None) or getattr(terms, "max_amount_required", None)
    of_terms = (getattr(terms, n, None) for n in ("scheme", "network", "asset", "pay_to"))
    return _sha256(json.dumps([str(x).lower() for x in (signature or _signed_name(payment), *of_terms, price)]))


def _hold(path: str) -> int:
    """The lock beside the file, held until this process ends."""
    fd = os.open(f"{path}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    # A shop is started again the moment it was ended: the one before it may be on its way out.
    patience = time.monotonic() + 5
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined,unused-ignore]
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if time.monotonic() > patience:
                os.close(fd)
                raise RuntimeError(f"{path} is in use by another shop: one process for each file") from None
        time.sleep(0.1)


class _File:
    """One line of JSON for each change, on the disk before the call returns; the last line of a payment is what holds."""

    def __init__(self, path: str) -> None:
        self.path, self.rows, self._pid = path, {}, os.getpid()
        self._fd: int | None = None
        self._lock: int | None = _hold(path)
        try:
            self._read()
            self._sweep()
        except BaseException:
            self.close()
            raise

    def _read(self) -> None:
        data = b""
        if os.path.exists(self.path):
            with open(self.path, "rb") as f:
                data = f.read()
        lines = data.split(b"\n")
        for i, line in enumerate(lines):
            if not line:
                continue
            try:
                row = json.loads(line)
                if row.get("gone") is True:
                    self.rows.pop(row["key"], None)
                else:
                    if not isinstance(row["key"], str) or not isinstance(row["opened"], str):
                        raise TypeError("no payment")
                    self.rows[row["key"]] = {**{n: row[n] for n in ("key", "opened", "payer")}, "at": int(row["at"])}
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                if i == len(lines) - 1:
                    break  # no line end behind it: the write that a crash cut off
                raise RuntimeError(f"{self.path} line {i + 1} is damaged") from e

    def _sweep(self) -> None:
        """Leaves out what is too old, and writes the file anew beside the old one."""
        now = time.time() * 1000
        self.rows = {k: r for k, r in self.rows.items() if now - r["at"] <= DAYS_30}
        fd = os.open(f"{self.path}.tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(b"".join(self._line(r) for r in self.rows.values()))
            f.flush()
            os.fsync(f.fileno())
        self._shut()
        os.replace(f"{self.path}.tmp", self.path)
        if os.name != "nt":  # there a folder can't be opened
            folder = os.open(os.path.dirname(os.path.abspath(self.path)), os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
        self._fd = os.open(self.path, os.O_WRONLY | os.O_APPEND, 0o600)
        self._next_sweep = now + 3600 * 1000

    @staticmethod
    def _line(row: dict[str, Any]) -> bytes:
        return json.dumps(row, separators=(",", ":")).encode() + b"\n"

    def _append(self, row: dict[str, Any]) -> None:
        """Raises when the line isn't safely on the disk."""
        if self._lock is None or os.getpid() != self._pid:
            raise RuntimeError(f"{self.path} is closed, or held by the process that started this one")
        if self._fd is None or time.time() * 1000 > self._next_sweep:
            self._sweep()
        assert self._fd is not None
        size = os.fstat(self._fd).st_size
        try:
            left = memoryview(self._line(row))
            while left:
                left = left[os.write(self._fd, left):]
            os.fsync(self._fd)
        except OSError:
            try:
                os.ftruncate(self._fd, size)
            except OSError:
                self._shut()  # the next write makes the file anew
            raise

    def write(self, row: dict[str, Any]) -> None:
        self._append(row)
        self.rows[row["key"]] = row

    def forget(self, key: str) -> None:
        if key in self.rows:
            self._append({"key": key, "gone": True})
            del self.rows[key]

    def _shut(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
        self._fd = None

    def close(self) -> None:
        self._shut()
        if self._lock is not None:
            os.close(self._lock)
        self._lock = None


class _Kept:
    def __init__(self, client: Any, file: str | None) -> None:
        self._client, self._lock = client, threading.Lock()
        self._file = _File(file) if file else None
        rows = self._file.rows.values() if self._file else ()
        self._open: dict[str, str] = {r["key"]: r["opened"] for r in rows}
        self._payers: dict[str, str | None] = {r["key"]: r["payer"] for r in rows}
        self._verified: dict[str, str] = {}
        self._unpaid: dict[str, str] = {}
        self._paid: dict[str, tuple[str, str]] = {}  # who opened it and for what, and its transaction
        self._busy: set[str] = set()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    def is_open(self, payment: Any) -> bool:
        """For a shop that settles by itself: whether it must not answer with an offer."""
        with self._lock:
            return _key(payment) in self._open

    def close_file(self) -> None:
        """Not "close": that is the client's own."""
        if self._file:
            self._file.close()

    def _known(self, payment: Any, terms: Any) -> VerifyResponse | None:
        key = _key(payment)
        with self._lock:
            # One that went through is not asked about again either: the service would say "used", and that refusal goes out
            # with a new offer. settle() says what it is.
            if (self._open.get(key) or self._paid.get(key, ("",))[0]) == _opened_by(payment, terms):
                return VerifyResponse(is_valid=True, payer=self._payers.get(key))
            if key in self._unpaid and key not in self._open:
                reason = f"{self._unpaid[key]}: nobody was charged; sign a new payment when you can pay"
                return VerifyResponse(is_valid=False, invalid_reason=reason, payer=self._payers.get(key))
            return None

    def _seen(self, payment: Any, terms: Any, said: Any) -> Any:
        if said.is_valid:
            with self._lock:
                self._verified[_key(payment)], self._payers[_key(payment)] = _opened_by(payment, terms), said.payer
        return said

    def _failed(self, payment: Any, terms: Any, said: Any, reason: str, message: str | None) -> SettleResponse:
        """Never a success, whatever came. Of an exception only the reason is taken, never its text."""
        if not isinstance(said, SettleResponse):
            said = SettleResponse(success=False, transaction=getattr(said, "transaction", None) or "",
                                  network=getattr(said, "network", None) or terms.network)
        new = {"success": False, "error_reason": reason, "payer": said.payer or self._payers.get(_key(payment))}
        return said.model_copy(update={**new, "error_message": message} if message else new)

    def _held(self, payment: Any, terms: Any, said: Any = None, reason: str | None = None) -> SettleResponse:
        """No clear yes: the payment by its name, and what to do. "No money" for a payment that was open before says nothing
        about its first call: that word isn't handed on, or a shop would read it as "nobody was charged" and offer again."""
        reason = reason or getattr(said, "error_reason", None)
        if not reason or reason in NOBODY_CHARGED:
            reason = "unexpected_settle_error"
        return self._failed(payment, terms, said, reason,
                            f"payment {_shown(payment)} is not final; send the same one again and sign no new one")

    def _start(self, payment: Any, terms: Any) -> tuple[bool, SettleResponse | None]:
        """Whether this is the first try; and the answer, when /settle is not to be asked."""
        key = _key(payment)
        with self._lock:
            if key in self._busy:
                return False, self._held(payment, terms, reason="duplicate_settlement")
            if key in self._paid:  # it got its yes: no later try of it is a first one, and it buys once
                return False, self._failed(
                    payment, terms, SettleResponse(success=False, transaction=self._paid[key][1], network=terms.network),
                    "duplicate_settlement",
                    f"payment {_shown(payment)} went through before and has bought what it pays for; sign no new one for it")
            first = key not in self._open
            if first:  # the terms it was verified for: a scheme like upto settles for less
                opened = self._verified.get(key) or _opened_by(payment, terms)
                try:  # in the file before /settle leaves: a shop that ends now knows of it when it starts again
                    if self._file:
                        at = int(time.time() * 1000)
                        self._file.write({"key": key, "opened": opened, "payer": self._payers.get(key), "at": at})
                except Exception:
                    log.exception("open payments: NOT WRITTEN, so /settle was not asked: %s", _shown(payment))
                    return True, self._held(payment, terms)
                self._open[key] = opened
            self._busy.add(key)
            return first, None

    def _end(self, payment: Any, terms: Any, first: bool, said: Any) -> Any:
        key, reason = _key(payment), getattr(said, "error_reason", None)
        paid = getattr(said, "success", None) is True
        if not paid and not (first and reason in NOBODY_CHARGED):
            return self._held(payment, terms, said)
        with self._lock:
            opened = self._open.pop(key, "")
            if paid:
                self._paid[key] = opened, str(getattr(said, "transaction", None) or "")
                if len(self._paid) > 100_000:
                    del self._paid[next(iter(self._paid))]
            else:
                self._unpaid[key] = str(reason)
            try:
                if self._file:
                    self._file.forget(key)
            except Exception:  # what the service said still holds; after a restart the payment is asked for once more
                log.exception("open payments: the end was not written: %s", _shown(payment))
        return said if paid else self._failed(payment, terms, said, str(reason), None)

    def _leave(self, payment: Any) -> None:
        with self._lock:
            self._busy.discard(_key(payment))


class _Async(_Kept):
    async def verify(self, payload: Any, requirements: Any) -> Any:
        return self._known(payload, requirements) or self._seen(
            payload, requirements, await self._client.verify(payload, requirements))

    async def settle(self, payload: Any, requirements: Any) -> Any:
        first, refused = self._start(payload, requirements)
        if refused is not None:
            return refused
        try:
            try:
                said = await self._client.settle(payload, requirements)
            except Exception as e:  # a lost answer: the payment stays open
                said = e
            return self._end(payload, requirements, first, said)
        finally:
            self._leave(payload)


class _Sync(_Kept):
    def verify(self, payload: Any, requirements: Any) -> Any:
        return self._known(payload, requirements) or self._seen(
            payload, requirements, self._client.verify(payload, requirements))

    def settle(self, payload: Any, requirements: Any) -> Any:
        first, refused = self._start(payload, requirements)
        if refused is not None:
            return refused
        try:
            try:
                said = self._client.settle(payload, requirements)
            except Exception as e:  # a lost answer: the payment stays open
                said = e
            return self._end(payload, requirements, first, said)
        finally:
            self._leave(payload)


def keep_open(client: Any, file: str | None = None) -> Any:
    """The same client with the guard around it, for the async server and for the sync one. `file`: where the open payments
    are kept over a restart, X402_OPEN_PAYMENTS when it isn't given; an empty name keeps them in memory alone."""
    file = os.environ.get("X402_OPEN_PAYMENTS") if file is None else file
    return (_Async if inspect.iscoroutinefunction(client.verify) else _Sync)(client, file)
