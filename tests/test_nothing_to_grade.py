"""XC-433: a check that had nothing to look at says so, and a listed row does not count it as passed."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import matrix_rows as MR  # noqa: E402
from x402conf import cli as C  # noqa: E402
from x402conf import harness as H  # noqa: E402
from x402conf import tiers as T  # noqa: E402

CASES = json.loads((ROOT / "tests" / "fixtures" / "p5-offers.json").read_text(encoding="utf-8"))
NOTHING = " (nothing to grade)"


def graded(accepts: list[Any], version: int = 2) -> dict[str, dict[str, Any]]:
    """Every check of a 402 that carries these offers, by its id."""
    pr = {"x402Version": version, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": accepts}
    head = {"payment-required": base64.b64encode(json.dumps(pr).encode()).decode()}
    got = H.check_402({"status": 402, "url": "http://127.0.0.1/paid", "headers": head, "body": b"{}"})
    return {str(c["check"]).split(" ")[0]: dict(c) for c in got}


class Said(unittest.TestCase):
    def test_p5_names_the_offers_it_had_a_rule_for(self) -> None:
        for c in CASES:
            p5 = graded(c["accepts"]).get("P5")
            if c["accepts"] or p5:
                self.assertEqual((p5 or {})["detail"]["graded"], c["graded"], c["name"])

    def test_no_verdict_changes_on_any_fixture(self) -> None:
        self.assertEqual({c["pass"] for c in CASES}, {True, False})
        for c in CASES:
            p5 = graded(c["accepts"]).get("P5")
            if c["accepts"] or p5:
                self.assertEqual(((p5 or {})["pass"], (p5 or {})["severity"]), (c["pass"], "error"), c["name"])

    def test_no_check_is_missing_from_a_result(self) -> None:
        for c in CASES:
            if c["accepts"]:
                self.assertLessEqual({"P1", "P2", "P3", "P4", "P5", "P6", "P7"}, set(graded(c["accepts"])), c["name"])
        # the facilitator's three stand in every result as well
        for kinds in ([], [{"x402Version": 1, "scheme": "exact", "network": "base-sepolia"}]):
            ids = {str(c["check"]).split(" ")[0] for c in H.check_supported({"kinds": kinds, "extensions": [], "signers": {}})}
            self.assertLessEqual({"S1", "S2", "S3", "S4"}, ids)


class Action(unittest.TestCase):
    def test_a_check_that_does_not_apply_fails_no_job(self) -> None:
        """XC-464: with `all` or `full` most shops have such rows: R12 without the payment-identifier extension, R19, R21."""
        def job(status: str) -> tuple[int, str, str]:
            rows = [{"check": f"R{i} x", "pass": True, "status": "pass", "severity": "error", "detail": {}} for i in range(11)]
            rows.append({"check": "R12 x", "pass": False, "status": status, "severity": "error", "detail": {"reason": "none"}})
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
                Path(d, "resource-server.json").write_text(json.dumps({"resource": "http://127.0.0.1/paid", "results": rows}))
                code = C.action_summary({"X402C_DIR": d, "X402C_WANT_PROBE": "true", "GITHUB_STEP_SUMMARY": f"{d}/s.md"})
                return code, Path(d, "s.md").read_text(), Path(d, "pr-comment.md").read_text()

        code, summary, comment = job("not_applicable")
        self.assertEqual(code, 0)
        self.assertIn("## x402 Conformance: pass", summary)
        self.assertRegex(summary, r"\| R12 x \| not applicable")
        self.assertIn("11/12 checks pass. 1 had nothing to grade.", comment)
        self.assertNotIn("failed check", comment)
        self.assertEqual(job("fail")[0], 1, "a failure stays one")

    def test_a_failed_check_of_warning_severity_fails_no_job_and_one_not_graded_is_no_pass(self) -> None:
        """action.yml says of R32 that it never fails the step."""
        def job(severity: str, status: str) -> tuple[int, str, str]:
            with tempfile.TemporaryDirectory() as d:
                rows = [{"check": f"R{i} a check", "pass": True, "status": "pass", "severity": "error"} for i in range(11)]
                rows.append({"check": "R32 a page in a browser", "pass": False, "status": status, "severity": severity,
                             "detail": {"error": "no CORS header"}})
                with open(f"{d}/resource-server.json", "w", encoding="utf-8") as f:
                    json.dump({"resource": "http://127.0.0.1:1/paid", "results": rows}, f)
                out = f"{d}/out.txt"
                with contextlib.redirect_stdout(io.StringIO()):
                    code = C.action_summary({"X402C_DIR": d, "X402C_WANT_PROBE": "true", "GITHUB_OUTPUT": out})
                with open(out, encoding="utf-8") as f, open(f"{d}/badge.json", encoding="utf-8") as b:
                    return code, f.read().strip(), json.load(b)["message"]
        self.assertEqual(job("warning", "fail"), (0, "result=pass", "1 warning"))
        self.assertEqual(job("error", "fail"), (1, "result=fail", "1 failing"))
        self.assertEqual(job("warning", "unsupported"), (0, "result=incomplete", "incomplete"))


class Words(unittest.TestCase):
    def said(self, checks: list[dict[str, Any]]) -> dict[str, str]:
        """The line of each check in the Action's job summary."""
        with tempfile.TemporaryDirectory() as d:
            doc = {"results": [{"target": "https://example.org/paid", "checks": checks}]}
            Path(d, "resource-402.json").write_text(json.dumps(doc), encoding="utf-8")
            env = {"X402C_DIR": d, "X402C_WANT_402": "true", "GITHUB_STEP_SUMMARY": os.path.join(d, "s.md")}
            with contextlib.redirect_stdout(io.StringIO()):
                C.action_summary(env)
            lines = Path(d, "s.md").read_text(encoding="utf-8").splitlines()
        return {ln.split("|")[2].split()[0]: ln for ln in lines if ln.startswith("| https://example.org")}

    def printed(self, accepts: list[Any]) -> str:
        """What `x402conf demo` prints when its paid route answers with these offers."""
        out = io.StringIO()
        a = mock.Mock(fault="", json=False, dir=None, fail_on_unsupported=False)
        with mock.patch.object(H, "run_resource", return_value={"checks": list(graded(accepts).values())}), \
                contextlib.redirect_stdout(out):
            C.demo(a)
        return out.getvalue()

    def test_the_printed_text_says_nothing_to_grade(self) -> None:
        offers = next(c["accepts"] for c in CASES if c["name"] == "Stellar")
        self.assertRegex(self.said(list(graded(offers).values()))["P5"], r"\| pass \(nothing to grade\) \|$")
        self.assertRegex(self.printed(offers), r"(?m)^  pass  \[mock paid route\] P5 .* \(nothing to grade\)$")

    def test_a_check_that_looked_at_something_has_no_such_line(self) -> None:
        offers = next(c["accepts"] for c in CASES if c["name"] == "an EVM offer")
        self.assertFalse([ln for ln in self.said(list(graded(offers).values())).values() if NOTHING in ln])
        self.assertFalse([ln for ln in self.printed(offers).splitlines() if NOTHING in ln and " P" in ln])
        # a fail says that it failed, whatever it had to look at, and an older result that has no record says nothing
        for ok, detail in ((False, {"graded": []}), (True, {"problems": []})):
            self.assertNotIn(NOTHING, self.said([{"check": "P5 x", "pass": ok, "severity": "error", "detail": detail}])["P5"])


class Count(unittest.TestCase):
    def listed(self, networks: list[str] | None, schemes: list[str] | None = None, p5: str = "pass",
               own: list[str] | None = None) -> dict[str, Any]:
        """A row whose signed run (a committed one, changed as asked) names these networks and schemes."""
        src = next(p for p in sorted((ROOT / "matrix" / "attestations").glob("*.json"))
                   if json.loads(p.read_text(encoding="utf-8")).get("schema") == MR.SUITE_RUN)
        doc = json.loads(src.read_text(encoding="utf-8"))
        run = json.loads(doc["run_json"])
        run["results"]["P5"] = {"status": p5}
        run["networks"] = networks
        run["offer"] = {**(run.get("offer") or {}), "schemes": schemes}
        doc["run_json"] = json.dumps(run)
        row = json.loads((ROOT / "matrix" / "rows" / src.name).read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d:
            at = Path(d, str(row["attestation"]))
            at.parent.mkdir(parents=True)
            at.write_text(json.dumps(doc), encoding="utf-8")
            return MR.results_of({**row, "networks": own or row["networks"]}, None, d)[1]

    def evidence(self, detail: Any, own: list[str], ok: bool = True) -> dict[str, Any]:
        """A row with a run in evidence/ whose P5 wrote this detail."""
        checks = [{"check": f"{i} x", "pass": ok or i != "P5", "severity": "error", "detail": detail if i == "P5" else {}}
                  for i in ("P1", "P2", "P3", "P4", "P5", "P6", "P7")]
        with tempfile.TemporaryDirectory() as d:
            Path(d, "run.json").write_text(json.dumps({"mode": "resource-unpaid", "results": [
                {"target": "https://example.org/paid", "checks": checks}]}), encoding="utf-8")
            with mock.patch.object(MR, "owner_results", return_value=None):
                return MR.results_of({"slug": "x", "tier": T.TIER_MLIVE, "networks": own}, {"run": "run.json"}, d)[1]

    def test_a_row_with_nothing_for_p5_counts_it_as_not_applicable(self) -> None:
        full, less = self.listed(["eip155:8453"], ["exact"])["counts"], self.listed(["stellar:pubnet"], ["exact"])
        self.assertEqual((less["counts"]["passed"], less["counts"]["applicable"]), (full["passed"] - 1, full["applicable"] - 1))
        self.assertEqual(less["counts"]["not_applicable"], full["not_applicable"] + 1)
        self.assertEqual(less["na"]["P5"], T.NOTHING["P5"])
        self.assertIn(f"(P5 not applicable: {T.NOTHING['P5']})", MR.count_note({"na_reasons": less["na"]}))
        new = self.evidence({"problems": [], "graded": []}, ["eip155:8453"])   # the run's own record goes before the row
        self.assertEqual((new["counts"]["passed"], new["results"]["P5"]["status"]), (6, "not_applicable"))
        # S2, for a facilitator with version-1 kinds alone
        v1 = H.check_supported({"kinds": [{"x402Version": 1, "scheme": "exact", "network": "base-sepolia"}]})
        run = {"results": [{"checks": v1}]}
        self.assertEqual(T.nothing_to_grade(run), {"S2", "S3", "S4"})
        out = T.facilitator_results({i: {"status": "pass"} for i in T.FACILITATOR_GRADED}, None, T.nothing_to_grade(run))
        c = T.denominator(out, T.TIER_MFACILITATOR)
        self.assertEqual((c["passed"], c["failed"], c["applicable"]), (3, 0, 3))
        self.assertEqual(T.facilitator_covers({i: str(e["status"]) for i, e in out.items()}), "S0, S1, F15")

    def test_an_older_run_is_read_by_its_networks_and_schemes(self) -> None:
        for networks, schemes, own, passed in (
                (["stellar:pubnet"], None, None, False), (["nano:mainnet", "stellar:pubnet"], ["exact"], None, False),
                (["eip155:8453"], ["upto"], None, False), (None, ["exact"], ["stellar:pubnet"], False),
                (None, None, ["base-sepolia"], True), (["stellar:pubnet", "solana-devnet"], ["exact"], None, True)):
            got = self.listed(networks, schemes, own=own)["results"]["P5"]["status"]
            self.assertEqual(got, "pass" if passed else "not_applicable", (networks, schemes, own))
        self.assertEqual(self.evidence({"problems": []}, ["stellar:pubnet"])["counts"]["passed"], 6)

    def test_a_row_with_an_evm_or_solana_offer_keeps_its_number(self) -> None:
        same = {json.dumps(self.listed([n], ["exact"])["counts"], sort_keys=True)
                for n in ("eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "base-sepolia", "solana-devnet")}
        self.assertEqual(len(same), 1)
        self.assertEqual(self.evidence({"problems": [], "graded": [1]}, ["stellar:pubnet"])["counts"]["passed"], 7)
        self.assertEqual(self.evidence({"problems": []}, ["base"])["counts"]["passed"], 7)

    def test_a_failed_check_is_never_counted_as_not_applicable(self) -> None:
        got = self.listed(["stellar:pubnet"], ["exact"], p5="fail")
        self.assertEqual(got["results"]["P5"]["status"], "fail")
        self.assertGreaterEqual(got["counts"]["failed"], 1)
        got = self.evidence({"problems": [{}], "graded": []}, ["stellar:pubnet"], ok=False)
        self.assertEqual((got["results"]["P5"]["status"], got["counts"]["failed"]), ("fail", 1))

    def test_the_page_states_the_rule_once(self) -> None:
        page = " ".join((ROOT / "docs" / "MATRIX.md").read_text(encoding="utf-8").split())
        self.assertEqual(page.count("A check is graded when the thing its own sentence speaks of was there to look at."), 1)


if __name__ == "__main__":
    unittest.main()
