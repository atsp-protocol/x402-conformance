"""eip712.py's faster paths give the same answers as before.

_mul (Jacobian coordinates, one inversion per multiplication) is held to _mul_affine (the plain double-and-add with
affine _add that it replaced) on fixed and random scalars and points, and to a known Ethereum key; recover's cache returns
what an uncached recovery returns, and an argument it cannot hash takes the uncached path as before."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from x402conf import eip712 as E  # noqa: E402


class Multiply(unittest.TestCase):
    def test_jacobian_mul_equals_affine_mul(self) -> None:
        rnd = random.Random(7)
        points = [E.G, E._mul_affine(12345, E.G), E._mul_affine(E.N - 1, E.G)]
        scalars = [0, 1, 2, 3, E.N - 1, E.N, E.N + 1, 2**255] + [rnd.randrange(1, 2**256) for _ in range(60)]
        for p in points:
            for k in scalars:
                with self.subTest(k=k):
                    self.assertEqual(E._mul(k, p), E._mul_affine(k, p))

    def test_private_key_one_has_its_known_address(self) -> None:
        self.assertEqual(E.address_of(E._mul(1, E.G)), "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf")


class RecoverCache(unittest.TestCase):
    def test_a_cached_recovery_equals_an_uncached_one(self) -> None:
        digest = bytes(range(32))
        sig = E.sign_digest(0xC0FFEE, digest)
        want = E.address_of(E._mul(0xC0FFEE, E.G))
        self.assertEqual(E._recover(digest, sig), want)
        self.assertEqual(E.recover(digest, sig), want)
        self.assertEqual(E.recover(digest, sig), want)
        self.assertIsNone(E.recover(digest, "0x" + "00" * 65))

    def test_an_unhashable_signature_is_refused_as_before(self) -> None:
        self.assertIsNone(E.recover(bytes(32), ["not", "a", "string"]))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
