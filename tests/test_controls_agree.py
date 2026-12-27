"""XC-451: the good example of one check must not fail the rule of another. F14a's control was valid until 2100, and F20
asks a facilitator to refuse just that."""
import unittest
from typing import Any
from unittest import mock

from x402conf import eip712
from x402conf import harness as H
from x402conf import mock as M

# the check that asks for the rule behind each refusal of the reference
ASKS = {"overlong window": "F20", "insufficient_funds": "F2", "invalid_exact_evm_payload_signature": "F24",
        "unsupported_network": "F12", "invalid_exact_evm_payload_authorization_valid_before": "F20",
        "invalid_exact_evm_payload_authorization_valid_after": "F20",
        "duplicate_settlement": "F3", "invalid_payload": "F1", "unsupported_scheme": "F23",
        "invalid_exact_svm_payload_transaction": "F21",
        "smart_wallet_fee_payer_not_isolated": "F22", "smart_wallet_unexpected_signer": "F22"}


class Strict(M.Reference):
    """The reference, which has the rule of every offline check, and holds an overlong window against an offer that names no
    time as well: 60 seconds then. It remembers why it refused a payment."""

    def __init__(self) -> None:
        super().__init__()
        self.why: dict[str, str] = {}

    def _payment_matches(self, p: Any, req: Any) -> Any:
        no = None
        if isinstance(p, dict) and isinstance(p.get("authorization"), dict):
            until = M.atomic_units((p["authorization"].get("message") or {}).get("validBefore"))
            if until is not None and until - self.now > int(req.get("maxTimeoutSeconds") or 60) + M.CLOCK_MARGIN_S:
                no = {"isValid": False, "invalidReason": "overlong window"}
        no = no or super()._payment_matches(p, req)
        if no is not None and isinstance(p, dict):
            self.why[str(p.get("tx"))] = str(no["invalidReason"])
        return no


def pairs(fac: Strict) -> list[str]:
    """'F14a's example fails F20' for each check whose sound payment the reference refused."""
    out = []
    for r in H.check_safety(fac, M.vectors()):
        if r["pass"] is False:
            cid = r["check"].split()[0]
            why = next((w for tx, w in fac.why.items() if tx.startswith(f"tx-{cid.lower()}-control")), "another reason")
            out.append(f"{cid}'s example fails {ASKS.get(why, why)}")
    return out


def old_f14a(priv: int, net: str, domain: Any, amount: str, tag: str, now: int = 0) -> Any:
    msg = {"from": eip712.key_address(priv), "to": H.F14A_PAYTO, "value": amount, "validAfter": "0",
           "validBefore": "4102444800", "nonce": "0x" + eip712.keccak256(f"old-{tag}".encode()).hex()}
    return {"tx": f"tx-f14a-{tag}", "memo": msg["nonce"], "mint": M.SAME_ADDRESS_TOKEN, "dest": H.F14A_PAYTO, "net": net,
            "amount": amount, "finalized": True, "authorization": {"domain": domain, "message": msg,
                                                 "signature": eip712.sign_digest(priv, eip712.transfer_digest(domain, msg))}}


class RefusesLongWindows(M.RegisteredNetwork):
    """Asks for the window first, then for the network."""

    def verify(self, p: Any, req: Any) -> Any:
        until = int(p["payload"]["authorization"]["validBefore"])
        if until - self.now > int(req["maxTimeoutSeconds"]) + M.CLOCK_MARGIN_S:
            return {"isValid": False, "invalidReason": "invalid_exact_evm_payload_authorization_valid_before"}
        return super().verify(p, req)

    now = M.REFERENCE_NOW


class Windows(unittest.TestCase):
    def test_a_facilitator_that_refuses_a_long_window_passes_f14a_and_f16(self) -> None:
        got = {r["check"].split()[0]: r for r in H.check_safety(Strict(), M.vectors())}
        self.assertTrue(got["F14a"]["pass"], got["F14a"])
        self.assertTrue(got["F20"]["pass"], got["F20"])
        ok, answer = H.f16_rejects_unregistered(RefusesLongWindows(H.F16_REGISTERED))
        self.assertTrue(ok, answer)

    def test_the_faulty_builds_of_both_still_fail(self) -> None:
        red = {r["check"].split()[0] for r in H.check_safety(M.FAULTS["chainless_domain"](), M.vectors()) if r["pass"] is False}
        self.assertEqual(red, {"F14a"})
        ok, answer = H.f16_rejects_unregistered(M.WildcardFamily("eip155"))
        self.assertFalse(ok, answer)


class Pairs(unittest.TestCase):
    def test_no_good_example_fails_another_check(self) -> None:
        self.assertEqual(pairs(Strict()), [])

    def test_the_old_date_is_named_as_a_pair(self) -> None:
        with mock.patch.object(H, "_f14a_payment", old_f14a):
            self.assertEqual(pairs(Strict()), ["F14a's example fails F20"])


if __name__ == "__main__":
    unittest.main()
