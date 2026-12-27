"""XC-454: F24, what the payer signed has to be the offer: payer, recipient, amount and token."""
import unittest
from typing import Any

from x402conf import harness as H
from x402conf import mock as M

LEFT_OUT = {"any_signer": "another_signer", "any_signed_recipient": "another_recipient", "any_signed_amount": "one_unit_less",
            "any_signed_token": "another_token", "any_signed_network": "another_network",
            "any_transfer_recipient": "svm_another_recipient"}
UNSIGNED = {"nothing_signed", "no_signature", "broken_signature", "no_recipient_signed"}


def run(fac: Any) -> dict[str, Any]:
    return {r["check"].split()[0]: r for r in H.check_safety(fac, M.vectors())}


def red(fac: Any) -> set[str]:
    return {i for i, r in run(fac).items() if r["pass"] is False}


class RefusesAll(M.Reference):
    """Says no to every payment, sound ones too."""

    def verify(self, p: Any, req: Any) -> Any:
        return {"isValid": False, "invalidReason": "invalid_payload"}


class Signed(unittest.TestCase):
    def test_each_rule_left_out_is_caught_by_f24_alone(self) -> None:
        for fault in LEFT_OUT:
            with self.subTest(fault):
                self.assertEqual(red(M.FAULTS[fault]()), {"F24"})

    def test_the_result_names_what_got_through(self) -> None:
        for fault, case in LEFT_OUT.items():
            with self.subTest(fault):
                d = run(M.FAULTS[fault]())["F24"]["detail"]
                self.assertEqual(d["error"], f"taken, though it isn't what the offer asks: {case}")
                self.assertIs(d["cases"][case]["verify"]["isValid"], True)
                self.assertIs(d["cases"][case]["settle"]["success"], True)

    def test_the_reference_passes(self) -> None:
        r = run(M.Reference())["F24"]
        self.assertTrue(r["pass"], r)
        self.assertEqual(set(r["detail"]["cases"]), {"control", "svm_control", *LEFT_OUT.values(), *UNSIGNED})
        self.assertEqual(red(M.Reference()), set())

    def test_a_payment_that_nobody_signed_is_named(self) -> None:
        class TakesItAnyway(M.Reference):
            """Reads the signature where there is one it can read, and takes the outer members where there is none."""

            def _evm_authorization(self, p: Any, req: Any, required: int) -> Any:
                a = p.get("authorization")
                if not isinstance(a, dict) or a.get("signature") in (None, "0x00"):
                    return None
                return super()._evm_authorization(p, req, required)

        got = run(TakesItAnyway())["F24"]
        self.assertEqual(got["detail"].get("error"),
                         "taken, though it isn't what the offer asks: nothing_signed, no_signature, broken_signature")

    def test_a_transfer_of_another_kind_is_no_matching_transfer(self) -> None:
        class CountsAny(M.Reference):
            """Counts a transfer by its amount alone."""

            def _payment_matches(self, p: Any, req: Any) -> Any:
                if isinstance(p, dict) and isinstance(p.get("transfers"), list):
                    p = dict(p, transfers=[dict(t, mint=req["asset"], dest=req["payTo"]) for t in p["transfers"]])
                return super()._payment_matches(p, req)

        self.assertEqual(red(CountsAny()), {"F21"})

    def test_a_settle_that_never_looked_is_caught(self) -> None:
        class RemembersRefusals(M.Reference):
            """Its /settle refuses what its /verify refused, and takes what it has never seen."""

            def __init__(self) -> None:
                super().__init__()
                self.seen: set[str] = set()

            def verify(self, p: Any, req: Any) -> Any:
                if isinstance(p, dict):
                    self.seen.add(str(p.get("tx")))
                return super().verify(p, req)

            def settle(self, p: Any, req: Any) -> Any:
                if isinstance(p, dict) and str(p.get("tx")) not in self.seen:
                    return {"success": True, "transaction": p["tx"], "network": req["network"]}
                return super().settle(p, req)

        got = run(RemembersRefusals())["F24"]
        self.assertIs(got["pass"], False)
        for case in (*LEFT_OUT.values(), *UNSIGNED):
            self.assertIn(f"{case} (by /settle, asked without a /verify before it)", got["detail"]["error"])

    def test_one_that_refuses_everything_fails_the_control(self) -> None:
        r = run(RefusesAll())["F24"]
        self.assertIs(r["pass"], False)
        self.assertIn("the sound payment (control) did not verify and settle", r["detail"]["error"])

    def test_the_older_checks_give_the_verdicts_they_gave(self) -> None:
        for fault, check in (("accept_dust", "F2"), ("trust_asset", "F13"), ("chainless_domain", "F14a")):
            with self.subTest(fault):
                self.assertIn(check, red(M.FAULTS[fault]()))
        self.assertEqual(red(M.FAULTS["trust_asset"]()), {"F13"})
        self.assertEqual(red(M.FAULTS["chainless_domain"]()), {"F14a"})


if __name__ == "__main__":
    unittest.main()
