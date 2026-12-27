"""P4 warns of a pay-to that is known to be dead. The zero address was warned of; the burn address 0x...dEaD and Solana's
incinerator were not, though a payment to either is gone as surely: both are valid addresses, so nothing fails and a
stock client pays. Each address stands in the list with a source that says nobody can spend from it; the list is the
same in both languages; and a warning stays a warning: P4 passes."""
from __future__ import annotations

import base64
import json
import os
import re
import unittest

from x402conf import cli, harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BURN, INCINERATOR = "0x000000000000000000000000000000000000dEaD", "1nc1nerator11111111111111111111111111111111"
SPEC_EVM, SPEC_SOLANA = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4"
# the address of the key sha256("x402-conformance: an address for tests")
SOMEBODY = "0x789Df09f16803E86c01b6DF944eDB852504a1510"
SEPOLIA, DEVNET = "eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"


def offer(network: str, pay_to: str, scheme: str = "exact") -> dict[str, object]:
    return {"scheme": scheme, "network": network, "payTo": pay_to}


class DeadPayTo(unittest.TestCase):
    def test_each_known_dead_address_is_warned_of_with_its_reason(self) -> None:
        said = str(harness._pay_to_warning(offer(SEPOLIA, BURN)))
        self.assertEqual(said, f'payTo "{BURN}" is the burn address 0x...dEaD, for which nobody holds a key: a payment to it '
                               "is lost. It is a valid address, so nothing fails and a stock client pays to it. Put your "
                               "own address there")
        for spelled in (BURN.lower(), BURN.upper().replace("0X", "0x")):   # an EVM address is one whatever its letters' case
            self.assertIn("is the burn address 0x...dEaD", str(harness._pay_to_warning(offer("eip155:8453", spelled))))
        self.assertIn("is Solana's incinerator, which burns what it is credited: a payment to it is lost",
                      str(harness._pay_to_warning(offer(DEVNET, INCINERATOR))))
        # the zero addresses as before, an address of somebody not at all, and each list for its own family alone
        self.assertIn("is the zero address of", str(harness._pay_to_warning(offer(SEPOLIA, "0x" + "0" * 40))))
        self.assertIn("is the zero address of", str(harness._pay_to_warning(offer(DEVNET, "1" * 32))))
        self.assertIsNone(harness._pay_to_warning(offer(SEPOLIA, SOMEBODY)))
        self.assertIsNone(harness._pay_to_warning(offer(DEVNET, "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin")))
        self.assertIn("is no address on", str(harness._pay_to_warning(offer(SEPOLIA, INCINERATOR))))

    def test_every_scheme_that_pays_to_the_pay_to_is_warned_of(self) -> None:
        # An upto and a batch-settlement offer to the burn address had no warning and a green badge: the rule read exact alone.
        # The payment goes to the offer's payTo in all three (the permit's witness 'to', the channel's receiver).
        for scheme in ("exact", "upto", "batch-settlement"):
            for network, to, word in ((SEPOLIA, BURN, "is the burn address 0x...dEaD"), (DEVNET, INCINERATOR, "incinerator"),
                                      (SEPOLIA, "0x" + "0" * 40, "is the zero address of"),
                                      (SEPOLIA, "merchant", "is no address on")):
                with self.subTest(scheme=scheme, to=to):
                    self.assertIn(word, str(harness._pay_to_warning(offer(network, to, scheme))))
            self.assertIsNone(harness._pay_to_warning(offer(SEPOLIA, SOMEBODY, scheme)))
        for unknown in ("a-scheme-of-its-own", "", None, ["upto"]):   # what its payTo means is not known: nothing is said
            self.assertIsNone(harness._pay_to_warning({**offer(SEPOLIA, BURN), "scheme": unknown}))

    def test_it_is_a_warning_and_p4_passes(self) -> None:
        full = {**offer(SEPOLIA, BURN), "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "amount": "10000",
                "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}}
        raw = json.dumps({"x402Version": 2, "error": "Payment required", "resource": {"url": "http://127.0.0.1/paid"},
                          "accepts": [full]}).encode()
        results = harness.check_402({"status": 402, "body": raw, "ms": 1, "url": "http://127.0.0.1/paid", "headers": {
            "content-type": "application/json", "payment-required": base64.b64encode(raw).decode()}})
        p4 = next(r for r in results if r["check"].startswith("P4 "))
        self.assertTrue(p4["pass"], p4)
        warned = cli.warnings_of(results)
        self.assertEqual([w["check"] for w in warned], ["P4"])
        self.assertTrue(warned[0]["warning"].startswith(f'payTo "{BURN}" is the burn address 0x...dEaD, for which nobody'))

    def test_the_list_is_the_same_in_both_languages_and_each_entry_has_its_source(self) -> None:
        with open(os.path.join(ROOT, "ts", "src", "resource.ts"), encoding="utf-8") as f:
            ts = f.read()
        block = ts[ts.index("export const DEAD_PAY_TO"):].split("};", 1)[0]
        in_ts = {family: dict(re.findall(r'"([^"]+)": "([^"]+)"', body))
                 for family, body in re.findall(r"(\w+): \{([^}]*)\}", block)}
        self.assertEqual(in_ts, harness.DEAD_PAY_TO)
        self.assertEqual({k: sorted(v) for k, v in harness.DEAD_PAY_TO.items()},
                         {"eip155": [BURN.lower()], "solana": [INCINERATOR]}, "an address is added with its source")
        with open(os.path.join(ROOT, "src", "x402conf", "harness.py"), encoding="utf-8") as f:
            py = f.read()
        for text in (py, ts):
            plain = " ".join(re.sub(r"(?m)^\s*(#|//)", " ", text).split())   # the comment's words, its line marks taken off
            for source in ("https://doc.aurora.dev/blog/practical-erc20-burning", "solana-program 2.0.2, src/incinerator.rs",
                           "no private key can control the burn", "will be removed from the total supply (burned)"):
                self.assertIn(source, plain)
        with open(os.path.join(ROOT, "docs", "FIXES.md"), encoding="utf-8") as f:
            fixes = f.read()
        p4 = fixes[fixes.index("\n## P4\n"):].split("\n## ", 2)[1]
        for address in (BURN, INCINERATOR):
            self.assertIn(f"`{address}`", p4)

    def test_an_address_the_specification_prints_is_warned_of(self) -> None:
        # Whoever copies the specification's example is paid into somebody else's address: nothing fails, and P4 said nothing.
        for network, to in ((SEPOLIA, SPEC_EVM), ("eip155:8453", SPEC_EVM.lower()), (DEVNET, SPEC_SOLANA)):
            for scheme in ("exact", "upto", "batch-settlement"):
                with self.subTest(to=to, scheme=scheme):
                    self.assertEqual(harness._pay_to_warning(offer(network, to, scheme)),
                                     f'payTo "{to}" is an address the x402 specification prints as an example: a payment to it '
                                     "goes to whoever holds it, not to you. Put your own address there")
        self.assertIsNone(harness._pay_to_warning(offer(SEPOLIA, SPEC_EVM, "a-scheme-of-its-own")))
        self.assertIn("is no address on", str(harness._pay_to_warning(offer(DEVNET, "constructor"))))

    def test_the_specifications_addresses_are_the_same_in_both_languages_and_stand_in_the_snapshot(self) -> None:
        with open(os.path.join(ROOT, "ts", "src", "resource.ts"), encoding="utf-8") as f:
            ts = f.read()
        block = ts[ts.index("export const SPEC_EXAMPLE_PAY_TO"):].split("};", 1)[0]
        root = re.findall(r'const SPEC_SNAPSHOT = "([^"]+)"', ts)[0]
        in_ts = {family: {a: root + path for a, path in re.findall(r'"([^"]+)": SPEC_SNAPSHOT \+ "([^"]+)"', body)}
                 for family, body in re.findall(r"(\w+): \{([^}]*)\}", block)}
        self.assertEqual(in_ts, harness.SPEC_EXAMPLE_PAY_TO)
        self.assertEqual({k: sorted(v) for k, v in in_ts.items()}, {"eip155": [SPEC_EVM.lower()], "solana": [SPEC_SOLANA]})
        for family, listed in harness.SPEC_EXAMPLE_PAY_TO.items():
            for address, source in listed.items():
                with open(os.path.join(ROOT, source), encoding="utf-8") as f:
                    printed = re.findall(r'"payTo": "([^"]+)"', f.read())
                self.assertIn(address, [a.lower() if family == "eip155" else a for a in printed], source)
                self.assertNotIn(address, harness.DEAD_PAY_TO[family])
        with open(os.path.join(ROOT, "docs", "FIXES.md"), encoding="utf-8") as f:
            fixes = f.read()
        p4 = fixes[fixes.index("\n## P4\n"):].split("\n## ", 2)[1]
        for address in (SPEC_EVM, SPEC_SOLANA):
            self.assertIn(f"`{address}`", p4)


if __name__ == "__main__":
    unittest.main()
