"""XC-258 and XC-261: S1 names every entry of kinds[] that is no kind, and S3 knows the Solana testnet id of the SDK."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

import maintainer_run as M  # noqa: E402
from x402conf import harness as H  # noqa: E402
from x402conf import spec as S  # noqa: E402

FEE_PAYER = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
SVM = {"x402Version": 2, "scheme": "exact", "network": S.SOLANA_DEVNET, "extra": {"feePayer": FEE_PAYER}}
EVM = {"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}


def graded(*kinds: Any, v2: bool = True) -> dict[str, dict[str, Any]]:
    doc: dict[str, Any] = {"kinds": list(kinds), **({"extensions": [], "signers": {"solana:*": [FEE_PAYER]}} if v2 else {})}
    return {str(r["check"]).split()[0]: dict(r) for r in H.check_supported(doc)}


def failed(res: dict[str, dict[str, Any]]) -> set[str]:
    return {k for k, r in res.items() if not r["pass"]}


class Kinds(unittest.TestCase):
    def test_an_empty_kind_and_one_without_a_version_fail_s1_and_are_named(self) -> None:
        for bad, why in (({}, "x402Version is missing or no whole number"),
                         ({"scheme": "exact", "network": "base sepolia"}, "x402Version is missing or no whole number")):
            res = graded(EVM, bad)
            self.assertEqual(failed(res), {"S1"}, bad)
            self.assertEqual(res["S1"]["detail"]["bad_kinds"], [{"index": 1, "problem": why, "kind": repr(bad)}])
        self.assertFalse(H.check_supported({"kinds": [{}]})[0]["pass"], "the body as it was found")

    def test_every_other_entry_that_is_no_kind_fails_s1_for_its_own_reason(self) -> None:
        for bad, why in (("exact", "not an object"), (None, "not an object"), ({**EVM, "x402Version": "2"}, "x402Version"),
                         ({**EVM, "x402Version": True}, "x402Version"), ({**EVM, "scheme": ""}, "scheme"),
                         ({**EVM, "scheme": ["exact"]}, "scheme"), ({"x402Version": 1, "scheme": "exact"}, "network")):
            row, = graded(EVM, bad)["S1"]["detail"]["bad_kinds"]
            self.assertEqual(row["index"], 1)
            self.assertIn(why, row["problem"])
        many = graded(*[{"x": "y" * 9999}] * 50)["S1"]["detail"]["bad_kinds"]
        self.assertEqual(len(many), 10)
        self.assertLessEqual(max(len(r["kind"]) for r in many), 120, "what the facilitator sent is cut")

    def test_a_correct_v1_only_and_a_correct_v2_answer_pass_s1_to_s4(self) -> None:
        self.assertEqual(failed(graded({"x402Version": 1, "scheme": "exact", "network": "base-sepolia"}, v2=False)), set())
        self.assertEqual(failed(graded(SVM, EVM, {"x402Version": 1, "scheme": "exact", "network": "base"})), set())
        self.assertEqual(failed(graded()), set(), "no kind at all is no wrong kind")
        self.assertNotIn("bad_kinds", graded(EVM)["S1"]["detail"])

    def test_a_version_written_2_0_is_the_number_2(self) -> None:
        for number in ("2.0", "2e0"):
            kind = f'{{"x402Version": {number}, "scheme": "exact", "network": "eip155:84532"}}'
            doc = json.loads(f'{{"kinds": [{kind}], "extensions": [], "signers": {{}}}}')
            self.assertEqual([r["check"] for r in H.check_supported(doc) if not r["pass"]], [], number)
        for number in (2.5, float("nan"), float("inf")):
            self.assertEqual(failed(graded({**EVM, "x402Version": number})), {"S1"}, number)

    def test_a_version_2_network_that_is_no_caip2_id_is_the_fault_of_s2_alone(self) -> None:
        self.assertEqual(failed(graded({**EVM, "network": "base sepolia"})), {"S2"})


class Solana(unittest.TestCase):
    def test_the_testnet_id_of_the_sdk_passes_and_an_unknown_id_and_a_v1_name_fail(self) -> None:
        self.assertEqual(S.SOLANA_TESTNET, "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z")
        self.assertEqual(failed(graded({**SVM, "network": S.SOLANA_TESTNET})), set())
        unknown = "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3y"
        res = graded({**SVM, "network": unknown})
        self.assertEqual((failed(res), res["S3"]["detail"]["unrecognised_solana_ids"]), ({"S3"}, [unknown]))
        self.assertIn("S3", failed(graded({**SVM, "network": "solana-testnet"})))

    def test_the_maintainer_run_reads_the_same_constant(self) -> None:
        self.assertIn(S.SOLANA_TESTNET, M.TESTNETS)
        text = (ROOT / "tools" / "maintainer_run.py").read_text(encoding="utf-8")
        self.assertRegex(text, r"TESTNETS = frozenset\(\{[^}]*S\.SOLANA_TESTNET")
        self.assertIsNone(re.search(r"solana:4uhc", text), "one constant, in spec.py")


if __name__ == "__main__":
    unittest.main()
