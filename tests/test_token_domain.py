"""XC-353, P15: an EVM exact offer states its token's own EIP-712 domain name and version.

The exact scheme on EVM signs over the token contract's domain. The same token signs under another name on another
network (USDC is "USD Coin" on Base and "USDC" on Base Sepolia), so a seller that copies the name from an example is
right on the example's network and refused everywhere else. P15 holds an offer to the table of src/x402conf/
token_domains.py, each row read from its contract; a token the table does not hold is not graded."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import unittest
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from x402conf import eip712  # noqa: E402
from x402conf import harness as H  # noqa: E402
from x402conf import spec as S  # noqa: E402
from x402conf import token_domains as TD  # noqa: E402

BASE = ("eip155:8453", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")            # signs as "USD Coin", version "2"
BASE_SEPOLIA = ("eip155:84532", "0x036CbD53842c5426634e7929541eC2318f3dCF7e")    # signs as "USDC", version "2"
PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"


def offer(token: tuple[str, str], name: Any = "USDC", version: Any = "2", **extra: Any) -> dict[str, Any]:
    return {"scheme": "exact", "network": token[0], "amount": "10000", "asset": token[1], "payTo": PAY_TO,
            "maxTimeoutSeconds": 60, "extra": {"name": name, "version": version, **extra}}


def graded(*offers: dict[str, Any]) -> list[dict[str, Any]]:
    """The P15 lines of a 402 that carries these offers in its PAYMENT-REQUIRED header: one, or none when not graded."""
    pr = {"x402Version": 2, "resource": {"url": "http://127.0.0.1:1/paid"}, "accepts": list(offers)}
    answer = {"status": 402, "headers": {"payment-required": base64.b64encode(json.dumps(pr).encode()).decode()},
              "body": b"{}"}
    return [c for c in H.check_402(answer) if c["check"].split()[0] == "P15"]


class TokenDomain(unittest.TestCase):
    def test_a_name_or_version_other_than_the_tokens_own_fails_p15(self) -> None:
        # the name of the testnet example on mainnet: the fault agents report
        (p15,) = graded(offer(BASE, name="USDC"))
        self.assertEqual((p15["pass"], p15["severity"]), (False, "error"))
        (w,) = p15["detail"]["problems"]
        self.assertEqual((w["offered"], w["token"]), ({"name": "USDC", "version": "2"}, {"name": "USD Coin", "version": "2"}))
        self.assertEqual((w["index"], w["network"], w["asset"]), (0, *BASE))
        for said in ('"USDC"', '"USD Coin"', BASE[1], BASE[0]):     # the message names both values and the token
            self.assertIn(said, p15["detail"]["error"])
        # the name is a seller's text: in the message it is quoted in ASCII, so nothing of it reaches a terminal raw
        (odd,) = graded(offer(BASE, name="US\u202eDC \U0001f600\ud800\x7f\x1b"))
        self.assertIn(r'"US\u202eDC \ud83d\ude00\ud800\u007f\u001b"', odd["detail"]["error"])
        self.assertTrue(odd["detail"]["error"].isascii() and odd["detail"]["error"].isprintable())
        for other in (offer(BASE_SEPOLIA, name="USD Coin"), offer(BASE_SEPOLIA, version="1"),
                      offer(BASE, name="usd coin"), offer(BASE, name="USD Coin ", version="2"),
                      offer(BASE, name="USD Coin", version="2.0")):
            with self.subTest(extra=other["extra"], network=other["network"]):
                (p15,) = graded(other)
                self.assertFalse(p15["pass"])
        # one wrong offer among right ones fails, and its place in accepts[] is named
        (p15,) = graded(offer(BASE_SEPOLIA), offer(BASE, name="USD Coin"), offer(BASE, name="USDC"))
        self.assertEqual((p15["pass"], p15["detail"]["graded"], [w["index"] for w in p15["detail"]["problems"]]),
                         (False, 3, [2]))

    def test_the_recorded_name_and_version_pass_p15(self) -> None:
        for row in TD.TOKEN_DOMAINS:
            with self.subTest(network=row["network"]):
                token = (row["network"], row["asset"])
                (p15,) = graded(offer(token, name=row["name"], version=row["version"]))
                self.assertEqual((p15["pass"], p15["detail"]), (True, {"graded": 1, "problems": []}))
                # an address means the same in any letter case
                (low,) = graded(offer((token[0], token[1].lower()), name=row["name"], version=row["version"]))
                self.assertTrue(low["pass"])
        # the two networks the suite's own examples offer on name the token differently, and each is right at home
        self.assertEqual((TD.domain_of(*BASE)["name"], TD.domain_of(*BASE_SEPOLIA)["name"]), ("USD Coin", "USDC"))

    def test_a_token_the_table_does_not_hold_is_not_graded(self) -> None:
        unknown = ("eip155:8453", "0x" + "11" * 20)
        other_network = ("eip155:480", BASE[1])                # the same address on a network the table has no row for
        for case in (offer(unknown, name="Anything", version="9"), offer(other_network, name="Anything"),
                     offer(BASE, name="Anything", assetTransferMethod="permit2"),   # not signed over the token's domain
                     offer(BASE, name=None), offer(BASE, name="USD Coin", version=2),   # P5's to fail, not P15's
                     {**offer(BASE, name="Anything"), "scheme": "upto"},
                     {**offer(("solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", BASE[1])), "extra": {"feePayer": "x"}}):
            with self.subTest(case=case):
                self.assertEqual(graded(case), [])
        self.assertIsNone(TD.domain_of(*unknown))
        self.assertIsNone(TD.domain_of(None, 7))
        # a known token beside an unknown one: the known one alone is graded
        (p15,) = graded(offer(unknown, name="Anything"), offer(BASE, name="USD Coin"))
        self.assertEqual((p15["pass"], p15["detail"]["graded"]), (True, 1))

    def test_every_row_of_the_table_records_where_it_was_read(self) -> None:
        self.assertGreaterEqual(len(TD.TOKEN_DOMAINS), 2)
        seen = set()
        for row in TD.TOKEN_DOMAINS:
            with self.subTest(network=row["network"], asset=row["asset"]):
                self.assertEqual(set(row), {"network", "asset", "name", "version", "block", "read", "separator"})
                self.assertTrue(S.CAIP2.match(row["network"]) and row["network"].startswith("eip155:"))
                self.assertRegex(row["asset"], r"^0x[0-9a-fA-F]{40}\Z")
                self.assertTrue(row["name"] and row["version"] and isinstance(row["block"], int) and row["block"] > 0)
                self.assertRegex(row["read"], r"^20\d\d-\d\d-\d\d\Z")
                self.assertRegex(row["separator"], r"^0x[0-9a-f]{64}\Z")
                # the proof that name and version are the contract's own: with the chain id and the address they hash,
                # as EIP-712 says, to the DOMAIN_SEPARATOR() read from the contract at that block
                domain = {"name": row["name"], "version": row["version"],
                          "chainId": int(row["network"].split(":")[1]), "verifyingContract": row["asset"]}
                self.assertEqual("0x" + eip712.domain_separator(domain).hex(), row["separator"])
                self.assertNotEqual("0x" + eip712.domain_separator({**domain, "name": row["name"] + "x"}).hex(),
                                    row["separator"], "the proof cannot fail")
                seen.add((row["network"], row["asset"].lower()))
        self.assertEqual(len(seen), len(TD.TOKEN_DOMAINS), "one row for a token on a network")
        # the TypeScript suite grades from the same rows
        with open(os.path.join(ROOT, "ts", "src", "token-domains.ts"), encoding="utf-8") as h:
            block = re.search(r"TOKEN_DOMAINS: TokenDomain\[\] = (\[.*?\n\]);", h.read(), re.S)
        self.assertIsNotNone(block)
        self.assertEqual(json.loads(block.group(1)), [dict(r) for r in TD.TOKEN_DOMAINS])  # type: ignore[union-attr]


if __name__ == "__main__":
    unittest.main()
