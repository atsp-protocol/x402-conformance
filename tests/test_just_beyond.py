"""XC-448: a check that asks for a limit plants a value right beyond it, and has a control on it (F2, F20); C2 is in ts/test."""
import json
import os
import unittest
from collections.abc import Callable
from typing import Any

from x402conf import eip712
from x402conf import harness as H
from x402conf import mock as M

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def graded(fac: Any, check: str) -> Any:
    return next(r for r in H.check_safety(fac, M.vectors()) if r["check"].startswith(check + " "))


class TakesLess(M.Reference):
    """Its price rule is off by a chosen share: it takes whatever is at least `least` of the price."""

    def __init__(self, least: Callable[[int], int]) -> None:
        super().__init__()
        self.least = least

    def _payment_matches(self, p: Any, req: Any) -> Any:
        return super()._payment_matches(p, dict(req, amount=str(self.least(int(req["amount"])))))


class Allows(M.Reference):
    """Its window rule counts from now, and allows a chosen number of seconds."""

    def __init__(self, seconds: int) -> None:
        super().__init__()
        self.seconds = seconds

    def _payment_matches(self, p: Any, req: Any) -> Any:
        return super()._payment_matches(p, dict(req, maxTimeoutSeconds=self.seconds - M.CLOCK_MARGIN_S)
                                        if "maxTimeoutSeconds" in req else req)


class Paid(unittest.TestCase):
    def test_a_price_paid_short_is_caught(self) -> None:
        for name, least in (("one unit", lambda n: n - 1), ("half", lambda n: n // 2),
                            ("a thousandth", lambda n: max(n // 1000, 2))):
            with self.subTest(name):
                r = graded(TakesLess(least), "F2")
                self.assertIs(r["pass"], False, r)
                self.assertIn("was accepted", r["detail"]["error"])

    def test_the_exact_price_passes(self) -> None:
        r = graded(TakesLess(lambda n: n), "F2")
        self.assertIs(r["pass"], True, r)
        self.assertIs(r["detail"]["one_unit_below"]["isValid"], False)


class Window(unittest.TestCase):
    def test_the_stock_clients_window_and_a_margin_pass(self) -> None:
        for seconds in (60, 65, 90):   # exactly the offer's, and two margins for clocks
            with self.subTest(seconds):
                r = graded(Allows(seconds), "F20")
                self.assertIs(r["pass"], True, r)
                self.assertIs(r["detail"]["cases"]["stock_client"]["verify"]["isValid"], True)

    def test_twice_the_window_is_caught(self) -> None:
        r = graded(Allows(120), "F20")
        self.assertIs(r["pass"], False, r)
        cases = r["detail"]["cases"]
        self.assertIs(cases["twice_as_long"]["verify"]["isValid"], True, "this is what got through")
        self.assertIs(cases["over_long"]["verify"]["isValid"], False, "an hour is refused by this rule, too")

    def test_the_advice_counts_from_now(self) -> None:
        catalog = next(c for c in json.loads(read("agent", "catalog.json"))["checks"] if c["id"] == "F20")
        for text in (read("docs", "FIXES.md").split("\n## F20\n", 1)[1].split("\n## ", 1)[0], json.dumps(catalog["fix"])):
            self.assertIn("validBefore <= now + maxTimeoutSeconds", text)
            self.assertNotIn("validBefore - validAfter <= maxTimeoutSeconds", text)

        class CountsTheWholeWindow(M.Reference):   # what the page said until 2.1.0
            def _payment_matches(self, p: Any, req: Any) -> Any:
                m = p.get("authorization", {}).get("message", {})
                if int(m.get("validBefore", 0)) - int(m.get("validAfter", 0)) > req.get("maxTimeoutSeconds", 1 << 62):
                    return {"isValid": False, "invalidReason": "invalid_payment_requirements"}
                return super()._payment_matches(p, req)
        r = graded(CountsTheWholeWindow(), "F20")
        self.assertIs(r["pass"], False, r)
        self.assertIn("counted from now", r["detail"]["error"])

    def test_the_example_of_the_specification_passes_the_reference(self) -> None:
        # x402 v2, exact on EVM: validAfter 1740672089, validBefore 1740672154: 65 seconds, where the offer allows 60
        fac = M.Reference()
        priv, now = eip712.throwaway_key(), int(fac.now)
        domain = dict(M.EVM_TOKEN_DOMAIN, chainId=M.evm_chain_id(M.EVM_NETWORK_A), verifyingContract=M.SAME_ADDRESS_TOKEN)
        req = {"scheme": "exact", "network": M.EVM_NETWORK_A, "amount": "10000", "asset": M.SAME_ADDRESS_TOKEN,
               "payTo": H.F14A_PAYTO, "maxTimeoutSeconds": 60, "extra": dict(M.EVM_TOKEN_DOMAIN)}
        p = H._evm_window_payment(priv, M.EVM_NETWORK_A, domain, "10000", now, now + (1740672154 - 1740672089), "spec")
        self.assertIs(fac.verify(p, req)["isValid"], True)


class Page(unittest.TestCase):
    def test_the_page_says_the_rule(self) -> None:
        text = " ".join(read("docs", "CHECK-ADMISSION.md").split())
        for words in ("plants a value right beyond it", "a control on it", "leaves room for software that is right",
                      "what the stock software does"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
