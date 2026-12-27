"""The fee payer of the suite's own stand-in for a payment service has a KEY. Until 2.1.0 it was the System Program's
address, which has none: P5 warns of that address in an offer, so every server behind the stand-in carried a warning that
was ours. The address is the public half of a test key whose seed the source publishes. This test makes the key from the
seed in plain Python, with no library, and holds the address against the constant: the constant can never again be an
address without a key. ts/test/stand-in-fee-payer.test.ts does the same with Node's own crypto."""
from __future__ import annotations

import hashlib
import os
import re
import sys
import unittest

from x402conf import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import corpus_admit  # noqa: E402

P = 2**255 - 19
D = -121665 * pow(121666, P - 2, P) % P
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _inv(x: int) -> int:
    return pow(x, P - 2, P)


def _x_of(y: int) -> int:
    xx = (y * y - 1) * _inv(D * y * y + 1)
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P:
        x = x * pow(2, (P - 1) // 4, P) % P
    return P - x if x % 2 else x


def _add(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    (x1, y1), (x2, y2) = a, b
    t = D * x1 * x2 * y1 * y2
    return (x1 * y2 + x2 * y1) * _inv(1 + t) % P, (y1 * y2 + x1 * x2) * _inv(1 - t) % P


def public_key(seed: bytes) -> bytes:
    """The Ed25519 public key of a 32-byte seed (RFC 8032, 5.1.5), by the curve's own arithmetic."""
    a = int.from_bytes(hashlib.sha512(seed).digest()[:32], "little") & ((1 << 254) - 8) | (1 << 254)
    base_y = 4 * _inv(5) % P
    point, out = (_x_of(base_y), base_y), (0, 1)
    while a:
        if a & 1:
            out = _add(out, point)
        point, a = _add(point, point), a >> 1
    return (out[1] | ((out[0] & 1) << 255)).to_bytes(32, "little")


def base58(raw: bytes) -> str:
    n, out = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = ALPHABET[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def source() -> tuple[str, str]:
    with open(os.path.join(ROOT, "ts", "src", "double.ts"), encoding="utf-8") as f:
        text = f.read()
    sentence = re.search(r'^export const DOUBLE_FEE_PAYER_SEED_SENTENCE = "([^"]+)";$', text, re.M)
    address = re.search(r'^export const DOUBLE_FEE_PAYER = "([1-9A-HJ-NP-Za-km-z]{32,44})";$', text, re.M)
    assert sentence and address, "ts/src/double.ts names the sentence and the address"
    return sentence.group(1), address.group(1)


class StandInFeePayer(unittest.TestCase):
    def test_the_arithmetic_here_is_the_standards(self) -> None:
        # RFC 8032, 7.1, test 1: a key that everybody can look up
        seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        self.assertEqual(public_key(seed).hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")

    def test_the_address_is_the_public_half_of_the_published_seed(self) -> None:
        sentence, address = source()
        seed = hashlib.sha256(sentence.encode()).digest()
        self.assertEqual(address, base58(public_key(seed)), "the constant is the address of that key")
        self.assertNotEqual(address, base58(seed), "not the hash read as an address: nobody would have a key for that")
        self.assertNotEqual(address, harness.SYSTEM_PROGRAM, "and not the address P5 warns of")
        # the corpus tool knows it as ours, beside the old one that older cases hold
        self.assertIn(address, corpus_admit.OURS)
        self.assertIn(harness.SYSTEM_PROGRAM, corpus_admit.OURS)


if __name__ == "__main__":
    unittest.main()
