"""x402conf.eip712: k times a point is worked out in one way for the points of the curve, and by plain adding for
anything else. Both say the same, and the numbers held here come from another library."""

from __future__ import annotations

import random
import unittest

from x402conf import eip712 as E

# @noble/curves 1.9.7 (secp256k1): k, and x and y of k*G; for k = N - 1 it is -G.
FROM_ANOTHER_LIBRARY = [
    (0xC0FFEE254729296A45A3885639AC7E10F9D54979A0D2B5C6C1C9C8E1F2D3C4B5,
     0x6F36CFEA4D8923B0639C394CD6D58A8538E32E98BE7C27E41D46EA2FC0D03F6C,
     0x45A27D5D82C2D9C89AFD64097B4F225E6697D3F663EEE91A5626B7D0F3A4026),
    (E.N - 1,
     0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0xB7C52588D95C3B9AA25B0403F1EEF75702E84BB7597AABE663B82F6F04EF2777),
    (0x100000000000000000000000000000000000000000000003039,
     0xB0196B5626542726873B6F71B7373FDCFE7B7CAA6CF8B2027D712AF839A5133B,
     0x2F2409C2ED56C4FAA4F0152535628F61ECF66EAF77E77AA8EFAE83996AD41F14),
]


class Points(unittest.TestCase):
    def test_the_same_as_plain_adding(self) -> None:
        rnd = random.Random(712)
        points = [E.G, E._mul(E.N - 1, E.G), *(E._mul(rnd.randrange(1, E.N), E.G) for _ in range(3))]
        for p in points:
            for k in (0, 1, 2, 3, 4, 5, E.N - 1, E.N, E.N + 1, 2 * E.N, 2**256 - 1, rnd.randrange(E.N), rnd.randrange(E.N)):
                self.assertEqual(E._mul(k, p), E._mul_by_adding(k, p), (k, p))

    def test_the_numbers_of_another_library(self) -> None:
        for k, x, y in FROM_ANOTHER_LIBRARY:
            self.assertEqual(E._mul(k, E.G), (x, y), k)

    def test_a_negative_number_is_refused_at_every_way_in(self) -> None:
        for call in (lambda: E._mul(-1, E.G), lambda: E._mul(-1, None), lambda: E.key_address(-1)):
            with self.assertRaises(ValueError):
                call()
        with self.assertRaises((ValueError, OverflowError)):
            E.sign_digest(-1, b"\x01" * 32)

    def test_what_is_no_point_of_the_curve_goes_the_old_way(self) -> None:
        x, y = E.G
        for p in ((x + E.P, y), (x, y + E.P), (x + E.P, y + E.P), (x, y + 1), (1, 1), (5, 7)):
            for k in (0, 1, 2, 3, 6, 77):
                self.assertEqual(E._mul(k, p), E._mul_by_adding(k, p), (k, p))
        self.assertEqual(E._mul(1, (x + E.P, y)), (x + E.P, y), "handed back as it came")


if __name__ == "__main__":
    unittest.main()
