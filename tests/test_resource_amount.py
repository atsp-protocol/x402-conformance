"""XC-264: P4 flags a leading zero in an amount, as F1 has a facilitator refuse one."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from x402conf import harness as H  # noqa: E402
from x402conf import mock  # noqa: E402

EVM = {"scheme": "exact", "network": "eip155:84532"}


def finding(amount: Any, version: int = 2, **entry: str) -> tuple[str | None, str | None]:
    key = "amount" if version == 2 else "maxAmountRequired"
    return H._amount_finding({**EVM, **entry, key: amount}, key, version)


class LeadingZero(unittest.TestCase):
    def test_a_leading_zero_is_a_problem_in_both_versions_and_on_every_network(self) -> None:
        for amount in ("010000", "0010", "01"):
            for version, net in ((2, "eip155:84532"), (2, "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"), (2, "example:1"),
                                 (1, "base-sepolia")):
                problem, warning = finding(amount, version, network=net)
                self.assertIsNone(warning)
                self.assertIn(f"'{amount}' has a leading zero", str(problem), (amount, net))
        self.assertLess(len(str(finding("0" + "1" * 9999)[0])), 200, "what the server sent is cut")

    def test_an_amount_without_one_is_as_it_was(self) -> None:
        self.assertEqual(finding("10000"), (None, None))
        problem, warning = finding("0")
        self.assertIsNone(problem)
        self.assertIn("the value zero", str(warning))
        self.assertIn("the value zero", str(finding("000")[1]), "zero is told as zero, however it is written")
        self.assertEqual(finding("10.5", network="xrpl:1", asset="USD"), (None, None), "XRPL's own rule stays")

    def test_p4_and_the_strict_parser_agree_on_every_whole_number_above_zero(self) -> None:
        for amount in ("1", "10", "10000", "010000", "0010", "01", "00001"):
            self.assertEqual(finding(amount)[0] is None, mock.atomic_units(amount) is not None, amount)


if __name__ == "__main__":
    unittest.main()
