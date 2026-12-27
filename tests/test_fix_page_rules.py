"""Two sentences of docs/FIXES.md that said what is not so (found by reading, 24 December 2026). F10 said to record the
requirements hash 'at first verification' while F11 says that /verify records nothing: whoever did F10 word for word failed
F11. R18 said to find a lost Solana payment 'by the memo': no run of ours shows that, and one transaction can carry several
memos and one transfer. Each rule is held here against the page, and F10's against what our own reference does."""
from __future__ import annotations

import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def entry(check: str) -> str:
    with open(os.path.join(ROOT, "docs", "FIXES.md"), encoding="utf-8") as f:
        page = f.read()
    found = re.search(rf"(?ms)^## {re.escape(check)}\n(.*?)(?=^## |\Z)", page)
    assert found, f"docs/FIXES.md has no entry {check}"
    return " ".join(found.group(1).split())


def writes_of_the_hash(source: str, cls: str) -> dict[str, int]:
    """In the class `cls`: how often each method writes self.req_hash: an assignment to or into it, setdefault, update, pop."""
    out: dict[str, int] = {}
    tree = ast.parse(source)
    for node in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls):
        for method in (m for m in node.body if isinstance(m, ast.FunctionDef)):
            n = 0
            for x in ast.walk(method):
                target = None
                writes = ("setdefault", "update", "pop")
                if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in writes:
                    target = x.func.value
                elif isinstance(x, ast.Assign | ast.AugAssign | ast.AnnAssign):
                    t = x.targets[0] if isinstance(x, ast.Assign) else x.target
                    target = t.value if isinstance(t, ast.Subscript) else t
                if isinstance(target, ast.Attribute) and target.attr == "req_hash" and method.name != "__init__":
                    n += 1
            out[method.name] = n
    return out


class Rules(unittest.TestCase):
    def test_f10_and_f11_say_one_thing_and_our_reference_does_it(self) -> None:
        f10, f11 = entry("F10"), entry("F11")
        self.assertNotIn("first verification", f10, "F10 says to record at /verify, which F11 forbids")
        self.assertIn("at its first `/settle`", f10)
        self.assertIn("`/verify` itself records nothing", f10)
        self.assertRegex(f11, r"record nothing\. Record the transaction, nonce and requirements hash in `/settle` only")
        # what the page says, our own reference does: the hash is written when a payment settles, never in verify
        with open(os.path.join(ROOT, "src", "x402conf", "mock.py"), encoding="utf-8") as f:
            writes = writes_of_the_hash(f.read(), "Reference")
        self.assertEqual(writes.get("verify"), 0, writes)
        self.assertGreaterEqual(writes.get("settle", 0), 1, writes)
        self.assertEqual({m: n for m, n in writes.items() if n and m != "settle"}, {})

    def test_the_rule_reads_a_reference_that_records_at_verify_as_such(self) -> None:
        # the control: the same class with the one line moved into verify
        planted = ("class Reference:\n    def verify(self, p, req):\n        self.req_hash.setdefault(p['tx'], 1)\n"
                   "        return {}\n    def settle(self, p, req):\n        return {}\n")
        self.assertEqual(writes_of_the_hash(planted, "Reference"), {"verify": 1, "settle": 0})

    def test_r18_does_not_tell_a_seller_to_find_a_solana_payment_by_its_memo(self) -> None:
        r18 = entry("R18")
        self.assertNotRegex(r18, r"otherwise by the memo|by the memo that the client's transaction carries")
        self.assertIn("on Solana by the transaction's signature where the facilitator has named it.", r18)
        self.assertIn("the memo is no name for a payment", r18)
        self.assertIn("The transaction that lands holds the very message that the payer signed", r18)
        self.assertIn("run against a stand-in node, and on 25 December 2026, read-only, against Solana devnet, "
                      "where it found a real transfer by its message", r18)


if __name__ == "__main__":
    unittest.main()
