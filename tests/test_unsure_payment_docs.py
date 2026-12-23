"""XC-442: what docs/FIXES.md tells a seller about a payment that may have settled."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECTIONS = ("R8", "R18", "R20b", "R23")


def fix(rid: str) -> str:
    """The 'How to fix it' part of one section, on one line."""
    with open(os.path.join(ROOT, "docs", "FIXES.md"), encoding="utf-8") as f:
        text = f.read()
    section = re.search(rf"^## {rid}\n((?:(?!^## ).*\n?)+)", text, re.M)
    assert section, rid
    part = section.group(1).split("**How to fix it.**", 1)[1].split("**In a working server.**", 1)[0]
    return " ".join(part.split())


class Advice(unittest.TestCase):
    def test_a_refusal_after_settle_was_asked_frees_nothing(self) -> None:
        self.assertIn("no other refusal by a later `/settle` proves that nothing was charged", fix("R18"))
        self.assertIn("doesn't free the payment", fix("R8"))
        self.assertIn("a refusal now doesn't free the payment", fix("R20b"))
        self.assertIn("no refusal frees it", fix("R23"))
        for rid in ("R8", "R20b", "R23"):
            self.assertIn("R18", fix(rid), f"{rid} says where the whole answer stands")
        for rid in SECTIONS:
            self.assertNotIn("keep retrying", fix(rid))

    def test_no_new_offer_while_the_payment_is_unsure(self) -> None:
        for rid in SECTIONS:
            self.assertRegex(fix(rid), r"[Nn]o fresh offer", rid)
        for words in ("no `PAYMENT-REQUIRED`", "name the payment", "send the same one again", "`Retry-After`"):
            self.assertIn(words, fix("R18"))

    def test_how_it_ends_on_evm_and_on_solana(self) -> None:
        text = fix("R18")
        for words in ("on EVM by the payer and the authorization's nonce",
                      "on Solana by the transaction's signature where the facilitator has named it",
                      "by the memo", "Found: serve once", "not by your own clock", "release it and say so"):
            self.assertIn(words, text)

    def test_when_a_refusal_is_final(self) -> None:
        text = fix("R18")
        for words in ("only when you never asked `/settle` for this payment before",
                      "you got the answer yourself", "`insufficient_funds`", "the empty string",
                      "`settlement_pending`, `unexpected_settle_error` and any reason you don't know say nothing "
                      "about the money"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
