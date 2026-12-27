"""What a check needs to pay on Solana by itself, with nothing but the standard library: a key made for the run (Ed25519,
RFC 8032), base58, the address of a token account, and one version 0 transaction as the packages of x402 write it: the two
compute budget instructions, TransferChecked, and a memo that makes it one of its kind.

NEVER for real money: the arithmetic here takes a different time for different keys. A key lives as long as the run."""

from __future__ import annotations

import base64
import hashlib
import secrets
import struct

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
BUDGET_PROGRAM = "ComputeBudget111111111111111111111111111111"
MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
SYSTEM_PROGRAM = "1" * 32
DECIMALS = 6


def b58encode(raw: bytes) -> str:
    n, out = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def b58decode(text: str) -> bytes:
    n = 0
    for c in text:
        n = n * 58 + _B58.index(c)   # ValueError: no base58
    return b"\0" * (len(text) - len(text.lstrip("1"))) + n.to_bytes((n.bit_length() + 7) // 8, "big")


# ---------------- Ed25519 (RFC 8032, section 6) ----------------
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)
Point = tuple[int, int, int, int]


def _x_of(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


def _add(p: Point, q: Point) -> Point:
    a, b = (p[1] - p[0]) * (q[1] - q[0]) % _P, (p[1] + p[0]) * (q[1] + q[0]) % _P
    c, d = 2 * p[3] * q[3] * _D % _P, 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _mul(n: int, p: Point) -> Point:
    q: Point = (0, 1, 1, 0)
    while n:
        if n & 1:
            q = _add(q, p)
        p = _add(p, p)
        n >>= 1
    return q


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _x_of(_GY, 0) or 0
_G: Point = (_GX, _GY, 1, _GX * _GY % _P)


def _pack(p: Point) -> bytes:
    z = pow(p[2], _P - 2, _P)
    x, y = p[0] * z % _P, p[1] * z % _P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _unpack(raw: bytes) -> Point | None:
    if len(raw) != 32:
        return None
    y = int.from_bytes(raw, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _x_of(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def on_curve(raw: bytes) -> bool:
    return _unpack(raw) is not None


def _hash(*parts: bytes) -> int:
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little")


def _expand(seed: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(seed).digest()
    return (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254), h[32:]


def public(seed: bytes) -> bytes:
    return _pack(_mul(_expand(seed)[0], _G))


def sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _expand(seed)
    key = _pack(_mul(a, _G))
    r = _hash(prefix, message) % _L
    big_r = _pack(_mul(r, _G))
    return big_r + ((r + _hash(big_r, key, message) % _L * a) % _L).to_bytes(32, "little")


def verify(key: bytes, message: bytes, signature: bytes) -> bool:
    a, r = _unpack(key), _unpack(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or len(signature) != 64 or s >= _L:
        return False
    left, right = _mul(s, _G), _add(r, _mul(_hash(signature[:32], key, message) % _L, a))
    return (left[0] * right[2] - right[0] * left[2]) % _P == 0 and (left[1] * right[2] - right[1] * left[2]) % _P == 0


def throwaway_key() -> bytes:
    """A seed for this run only, from the system's random source. Never funded; never written down."""
    return secrets.token_bytes(32)


# ---------------- addresses and one transaction ----------------
def token_account(owner: str, mint: str) -> str:
    """The associated token account of `owner` for `mint` (the classic token program)."""
    seeds = b58decode(owner) + b58decode(TOKEN_PROGRAM) + b58decode(mint)
    for bump in range(255, -1, -1):
        raw = hashlib.sha256(seeds + bytes([bump]) + b58decode(ATA_PROGRAM) + b"ProgramDerivedAddress").digest()
        if not on_curve(raw):
            return b58encode(raw)
    raise ValueError("no address off the curve")


def short(n: int) -> bytes:
    """Solana's compact-u16."""
    out = b""
    while n > 0x7F:
        out += bytes([n & 0x7F | 0x80])
        n >>= 7
    return out + bytes([n])


Instruction = tuple[str, list[str], bytes]


def transfer(source: str, mint: str, dest: str, authority: str, amount: int) -> Instruction:
    return TOKEN_PROGRAM, [source, mint, dest, authority], b"\x0c" + struct.pack("<QB", amount, DECIMALS)


def approve(source: str, mint: str, delegate: str, authority: str, amount: int) -> Instruction:
    """ApproveChecked: `delegate` may take the amount later, and nothing moves now. It is a TransferChecked in all but its
    first byte: the same four accounts in the same order, the same amount and decimals."""
    return TOKEN_PROGRAM, [source, mint, delegate, authority], b"\x0d" + struct.pack("<QB", amount, DECIMALS)


def message(fee_payer: str, signers: list[str], writable: set[str], instructions: list[Instruction], blockhash: str) -> bytes:
    """A version 0 message. `signers` sign beside the fee payer and pay for nothing: they are read only."""
    named = [k for program, accounts, _ in instructions for k in (*accounts, program)]
    rest = [k for k in dict.fromkeys(named) if k != fee_payer and k not in signers]
    write, read = [k for k in rest if k in writable], [k for k in rest if k not in writable]
    keys = [fee_payer, *signers, *write, *read]
    body = b"".join(bytes([keys.index(program)]) + short(len(accounts)) + bytes(keys.index(a) for a in accounts)
                    + short(len(data)) + data for program, accounts, data in instructions)
    return (b"\x80" + bytes([1 + len(signers), len(signers), len(read)]) + short(len(keys))
            + b"".join(b58decode(k).rjust(32, b"\0") for k in keys) + b58decode(blockhash).rjust(32, b"\0")
            + short(len(instructions)) + body + short(0))


def payment(fee_payer: str, seed: bytes, signed_by: bytes, mint: str, to: str, amount: int, blockhash: str,
            extra: list[Instruction] | None = None, source_owner: str | None = None, also: bytes | None = None,
            instead: list[Instruction] | None = None) -> str:
    """The base64 of a transaction that pays `to`, signed by `signed_by` for the payer; the fee payer's place is left empty.
    `extra` stands after the transfer, `instead` replaces it, `also` is one signer more, `source_owner` whose money moves."""
    payer = b58encode(public(seed))
    owner = source_owner or payer
    source, dest = token_account(owner, mint), token_account(to, mint)
    moves = instead if instead is not None else [transfer(source, mint, dest, owner, amount)]
    signers = [k for k in (payer, b58encode(public(also)) if also else None) if k and k != fee_payer]
    ixs = [(BUDGET_PROGRAM, [], b"\x02" + struct.pack("<I", 20000)), (BUDGET_PROGRAM, [], b"\x03" + struct.pack("<Q", 1)),
           *moves, *(extra or []), (MEMO_PROGRAM, [], secrets.token_hex(16).encode())]
    held = {a for program, accounts, _ in moves if program == TOKEN_PROGRAM for a in (accounts[0], accounts[2])}
    raw = message(fee_payer, signers, held, ixs, blockhash)
    signatures = [b"\0" * 64, sign(signed_by, raw), *([sign(also, raw)] if also else [])]
    return base64.b64encode(short(len(signatures)) + b"".join(signatures) + raw).decode()
