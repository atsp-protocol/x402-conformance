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
                      "the memo is no name for a payment", "Found: serve once", "not by your own clock",
                      "release it and say so"):
            self.assertIn(words, text)

    def test_when_a_refusal_is_final(self) -> None:
        text = fix("R18")
        for words in ("only when you never asked `/settle` for this payment before",
                      "you got the answer yourself", "`insufficient_funds`", "the empty string",
                      "`settlement_pending`, `unexpected_settle_error` and any reason you don't know say nothing "
                      "about the money"):
            self.assertIn(words, text)

    def test_the_pages_name_the_reasons_that_free_a_payment_as_the_files_do(self) -> None:
        lists = {}
        for path in ("ts/example/hardened-server.ts", "examples/payment-record/express/payment-record.mjs",
                     "examples/payment-record/fastapi/payment_record.py"):
            with open(os.path.join(ROOT, path), encoding="utf-8") as f:
                found = re.search(r"NOBODY_CHARGED\b[^\n]*?=(.*?)(?:\n\n|;\n|\n[^\s)])", f.read(), re.S)
            assert found, path
            lists[path] = set(re.findall(r"insufficient_funds|invalid_exact_evm_insufficient_\w+", found.group(1)))
        words = lists["ts/example/hardened-server.ts"]
        self.assertEqual(len(words), 3)
        self.assertEqual(set(map(frozenset, lists.values())), {frozenset(words)}, lists)
        for rid in ("R9", "R18"):
            with open(os.path.join(ROOT, "docs", "FIXES.md"), encoding="utf-8") as f:
                section = re.search(rf"^## {rid}\n((?:(?!^## ).*\n?)+)", f.read(), re.M)
            assert section
            for word in words:
                self.assertIn(f"`{word}`", section.group(1), rid)
        self.assertIn("No other reason frees a payment.", " ".join(open_text("docs/FIXES.md").split()))

    def test_the_change_note_says_what_the_look_up_returns_now(self) -> None:
        note = " ".join(re.search(r"(?ms)^- XC-487: (.*?)(?=^- |^## )", open_text("CHANGELOG.md"))[1].split())  # type: ignore[index]
        for words in ("IF YOU COPIED `ts/example/find-transfer.ts`", '`"never"`', "or null for everything else",
                      "TREAT `\"never\"` AS NOT PAID", "your own clock decides nothing"):
            self.assertIn(words, note)


def open_text(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    unittest.main()
