"""XC-349, F3a: a facilitator gives a refused duplicate settlement a reason of its own.

F3 holds that one payment settles at most once and does not read what the facilitator says about the second attempt.
F3a reads it: a reason the specification lists, and not the one the same facilitator gives a payment that was never
valid. The specification names a reason for a duplicate on two schemes only, so F3a fails as a warning."""
from __future__ import annotations

import os
import sys
import unittest
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from x402conf import harness as H  # noqa: E402
from x402conf import mock as M  # noqa: E402
from x402conf import spec as S  # noqa: E402
from x402conf import tiers as T  # noqa: E402


class Says(M.Reference):
    """The reference facilitator, which refuses a duplicate, with one reason of the test's choosing for it and one for a
    payment that was never valid (the malformed vector: in these vectors, the payment whose signature would not hold)."""

    def __init__(self, duplicate: Any, never_valid: str = "invalid_payload") -> None:
        super().__init__()
        self.duplicate, self.never_valid = duplicate, never_valid

    def settle(self, p: Any, req: Any) -> Any:
        r = super().settle(p, req)
        if r.get("errorReason") == S.DUPLICATE_SETTLEMENT:
            return dict(r, errorReason=self.duplicate)
        if r.get("errorReason") == "invalid_payload":
            return dict(r, errorReason=self.never_valid)
        return r


def graded(fac: M.Reference) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The F3 line of a run, and its F3a line: None when the run wrote none."""
    got = {r["check"].split()[0]: r for r in H.check_safety(fac, M.vectors())}
    return got["F3"], got.get("F3a")


class DuplicateReason(unittest.TestCase):
    def test_a_duplicate_refused_with_a_listed_reason_of_its_own_passes_f3a(self) -> None:
        for reason in (S.DUPLICATE_SETTLEMENT, "invalid_transaction_state"):   # the scheme's own word, and one of V2 9
            with self.subTest(reason=reason):
                f3, f3a = graded(Says(reason))
                self.assertTrue(f3["pass"] and f3a["pass"], f3a["detail"])
                self.assertEqual(f3a["detail"], {"reason": reason, "never_valid_reason": "invalid_payload", "problems": []})
        _, f3a = graded(M.Reference())
        self.assertEqual((f3a["pass"], f3a["detail"]["reason"]), (True, S.DUPLICATE_SETTLEMENT))

    def test_no_reason_an_unlisted_reason_and_the_bad_signatures_reason_fail_f3a_as_a_warning(self) -> None:
        cases = (("", "carries no reason"), (None, "carries no reason"), (7, "carries no reason"),
                 ("already_processed", "is not one the specification lists"),
                 ("invalid_payload", "a payment that was never valid gets"))
        for reason, why in cases:
            with self.subTest(reason=reason):
                f3, f3a = graded(Says(reason))
                self.assertTrue(f3["pass"], "the duplicate is still refused: F3 holds")
                self.assertEqual((f3a["pass"], f3a["severity"]), (False, "warning"))
                self.assertIn(why, " ".join(f3a["detail"]["problems"]))
        # the same word is a fault only where it is also the word for a payment that was never valid
        _, f3a = graded(Says("invalid_payload", never_valid="invalid_exact_evm_payload_signature"))
        self.assertTrue(f3a["pass"], f3a["detail"])
        for fault in ("dup_same_reason", "dup_no_reason", "dup_unlisted_reason"):   # the doubles the catalogue names
            with self.subTest(fault=fault):
                failed = {r["check"].split()[0] for r in H.check_safety(M.FAULTS[fault](), M.vectors()) if not r["pass"]}
                self.assertEqual(failed, {"F3a"})

    def test_f3_reads_as_before(self) -> None:
        f3_title = "F3 the same payload settled twice succeeds at most once (duplicate_settlement)"
        # the four of F3a's cases (a reason of its own, none, an unlisted one, the never-valid payment's) and F3's own fault
        for fac, f3_passes in ((M.Reference(), True), (Says("", ""), True), (Says("already_processed"), True),
                               (Says("invalid_payload"), True), (M.FAULTS["no_dup_cache"](), False)):
            with self.subTest(facilitator=type(fac).__name__, f3=f3_passes):
                f3, f3a = graded(fac)
                self.assertEqual((f3["check"], f3["pass"], f3.get("severity", "error")), (f3_title, f3_passes, "error"))
                self.assertEqual(set(f3["detail"]), {"first", "second"})
                # both attempts settled: there is no refused duplicate to read, so no F3a line is written at all (a pass
                # would say the facilitator named the duplicate); everywhere else there is one
                self.assertEqual(f3a is None, not f3_passes)
        # F3a decides no listing, and it is a check of its own in the catalogue
        self.assertFalse(T.decides_listing("F3a"))
        self.assertTrue(T.decides_listing("F3"))
        self.assertEqual(S.CATALOG["F3a"]["profile"], "resilience")


if __name__ == "__main__":
    unittest.main()
