"""XC-255: F15 grades a structured refusal, not one reason code, and F16 needs a signed payload (corrects a false
failure found on a live facilitator, 17 Dec 2026). Offline: no network, no chain; the unpaid kind runs against an
in-process transport. Run: PYTHONPATH=src python3 -m unittest -v tests.test_f15_f16_grading"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from typing import Any

from x402conf import harness as H
from x402conf import mock as M
from x402conf import unpaid_facilitator as U

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "evidence", "parity", "6b6ee91fee027b540faabcb25774e73851006c3b", "run.json")
# main before XC-255 (the merge of #320), copied from git, never typed
BASE = "fbad6cd39a3dcd08cc01b8302acb11db64269a89"
NET = "eip155:84532"


def g(status: int | None, body: Any, at: str = "verify") -> dict[str, Any]:
    return H.grade_refusal(status, body, at=at)


class F15Rule(unittest.TestCase):
    """XC-255-AC01: one grader for every F15 answer."""

    def test_f15_http_400(self) -> None:
        self.assertEqual(g(400, None)["verdict"], "pass")

    def test_f15_http_422(self) -> None:
        self.assertEqual(g(422, {"error": "unprocessable"})["verdict"], "pass")

    def test_f15_section9_reason_no_note(self) -> None:
        r = g(200, {"isValid": False, "invalidReason": "invalid_x402_version"})
        self.assertEqual((r["verdict"], r["reason"], r["note"]), ("pass", "invalid_x402_version", None))

    def test_f15_other_reason_passes_with_a_note(self) -> None:
        r = g(200, {"isValid": False, "invalidReason": "invalid_exact_evm_payload_missing_signature"})
        self.assertEqual(r["verdict"], "pass")
        self.assertIn("invalid_exact_evm_payload_missing_signature", r["note"] or "")

    def test_f15_settle_success_false(self) -> None:
        self.assertEqual(g(200, {"success": False, "errorReason": "invalid_payload"}, at="settle")["verdict"], "pass")

    def test_f15_valid_true_fails(self) -> None:
        self.assertEqual(g(200, {"isValid": True})["verdict"], "fail")
        self.assertEqual(g(200, {"success": True}, at="settle")["verdict"], "fail")

    def test_f15_http_500_fails(self) -> None:
        self.assertEqual(g(500, {"isValid": False, "invalidReason": "invalid_payload"})["verdict"], "fail")

    def test_f15_dropped_connection_fails(self) -> None:
        self.assertEqual(g(0, None)["verdict"], "fail")

    def test_f15_non_json_200_fails(self) -> None:
        self.assertEqual(g(200, None)["verdict"], "fail")

    def test_f15_200_without_boolean_fails(self) -> None:
        self.assertEqual(g(200, {"isValid": "false", "invalidReason": "invalid_payload"})["verdict"], "fail")

    def test_f15_empty_or_non_string_reason_fails(self) -> None:
        self.assertEqual(g(200, {"isValid": False, "invalidReason": ""})["verdict"], "fail")
        self.assertEqual(g(200, {"isValid": False, "invalidReason": ["x"]})["verdict"], "fail")
        self.assertEqual(g(200, {"isValid": False})["verdict"], "fail")

    def test_f15_in_process_answer(self) -> None:
        """An in-process facilitator returns its body without a status: graded as that body."""
        self.assertEqual(g(None, {"isValid": False, "invalidReason": "invalid_payload"})["verdict"], "pass")
        self.assertEqual(g(None, {"isValid": True})["verdict"], "fail")


class ReferenceReplay(unittest.TestCase):
    """XC-255-AC02: the reference SDKs' recorded answers, replayed through the new graders."""

    F15_VECTORS = {"verify-payload-empty-object", "verify-payload-string", "verify-payload-null", "verify-payload-number",
                   "verify-payload-array", "verify-authorization-less"}
    F16_VECTORS = {"verify-unregistered-network"}

    def results(self, names: set[str]) -> list[dict[str, Any]]:
        with open(RUN, encoding="utf-8") as f:
            got = [x for x in json.load(f)["results"] if x["vector"] in names]
        self.assertEqual({x["vector"] for x in got}, names, "a vector is missing from the recorded run")
        return got

    def replay(self, x: dict[str, Any]) -> str:
        if x.get("threw"):
            return "fail"   # an uncaught exception is not a structured refusal
        return str(g(x.get("status"), {"isValid": x.get("isValid"), "invalidReason": x.get("invalidReason")})["verdict"])

    def test_f15_recorded_answers(self) -> None:
        for x in self.results(self.F15_VECTORS):
            structured = not x.get("threw") and x.get("isValid") is False and isinstance(x.get("invalidReason"), str) \
                and bool(x.get("invalidReason"))
            self.assertEqual(self.replay(x), "pass" if structured else "fail", (x["vector"], x["sdk"]))

    def test_f16_recorded_answers(self) -> None:
        """A structured answer passes F16 only with a network-class reason (XC-255-AC11): go's no_facilitator_for_network
        passes; python's asset_not_deployed_contract, a structured answer that never shows a network check, fails and is
        recorded as that SDK's divergence; ts threw and fails."""
        for x in self.results(self.F16_VECTORS):
            structured = not x.get("threw") and x.get("isValid") is False and bool(x.get("invalidReason"))
            want = structured and H.network_reason(x.get("invalidReason"))
            self.assertEqual(H.f16_answer_ok({"isValid": x.get("isValid"), "invalidReason": x.get("invalidReason")})
                             if not x.get("threw") else False, want, (x["vector"], x["sdk"]))
        got = {x["sdk"]: H.f16_answer_ok({"isValid": x.get("isValid"), "invalidReason": x.get("invalidReason")})
               if not x.get("threw") else False for x in self.results(self.F16_VECTORS)}
        self.assertEqual(got, {"go": True, "python": False, "ts": False})


class F16NetworkReason(unittest.TestCase):
    """XC-255-AC11 (review finding 4969859191): F16 passes only a refusal whose reason concerns the network, so a
    facilitator that never checks network registration, and refuses for a deployment or signature reason, fails it."""

    def ok(self, reason: object) -> bool:
        return H.f16_answer_ok({"isValid": False, "invalidReason": reason})

    def test_network_reasons_pass(self) -> None:
        self.assertEqual(H.F16_NETWORK_REASONS, frozenset({
            "invalid_network", "unsupported_scheme", "unsupported_network", "no_facilitator_for_network",
            "network_mismatch", "unregistered_network", "network_not_supported"}), "the list XC-255-AC11 signs")
        for reason in ("invalid_network", "unsupported_scheme", "unsupported_network", "no_facilitator_for_network",
                       "network_mismatch", "unregistered_network", "network_not_supported"):
            self.assertTrue(self.ok(reason), reason)

    def test_other_reasons_fail(self) -> None:
        for reason in ("asset_not_deployed_contract", "invalid_signature", "invalid_exact_evm_payload_signature",
                       "insufficient_funds", "unexpected_error", "network_error", "network_timeout",
                       "rpc_network_unreachable"):
            self.assertFalse(self.ok(reason), reason)

    def test_no_refusal_fails(self) -> None:
        self.assertFalse(H.f16_answer_ok({"isValid": True, "invalidReason": "invalid_network"}))
        for reason in (None, "", "   ", 7):
            self.assertFalse(self.ok(reason), reason)

    def test_the_signed_vector_through_a_double(self) -> None:
        """The signed F16 payment, sent to doubles that registered only eip155:84532: one refuses on the network and
        passes, one refuses for a deployment reason and fails."""
        class Double:
            def __init__(self, reason: str) -> None:
                self.reason = reason

            def verify(self, payload: Any, req: Any) -> Any:
                return {"isValid": False, "invalidReason": self.reason}

        self.assertTrue(H.f16_rejects_unregistered(Double("invalid_network"))[0])  # type: ignore[arg-type]
        self.assertFalse(H.f16_rejects_unregistered(Double("asset_not_deployed_contract"))[0])  # type: ignore[arg-type]


class StillCaught(unittest.TestCase):
    """XC-255-AC03: what F15 and F16 exist to catch is still caught."""

    def f15(self, fac: Any) -> dict[str, Any]:
        return next(x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("F15 "))

    def test_http_500_builds_fail_f15(self) -> None:
        for name in ("http_500_non_object", "http_500_empty", "http_500_no_authorization"):
            self.assertFalse(self.f15(M.FAULTS[name]())["pass"], name)

    def test_valid_true_fails_f15(self) -> None:
        class AcceptsAll(M.Reference):
            def verify(self, p: Any, req: Any) -> Any:
                return {"isValid": True, "payer": "0x0"}
        self.assertFalse(self.f15(AcceptsAll())["pass"])

    def test_empty_reason_fails_f15(self) -> None:
        class NoReason(M.Reference):
            def verify(self, p: Any, req: Any) -> Any:
                return {"isValid": False, "invalidReason": ""}
        self.assertFalse(self.f15(NoReason())["pass"])

    def test_wildcard_accept_fails_f16(self) -> None:
        ok, got = H.f16_rejects_unregistered(M.WildcardFamily("eip155"))
        self.assertFalse(ok, got)


class MockOrder(unittest.TestCase):
    """XC-255-AC04: mock.VersionFirst follows the reference SDKs' order; mock.Reference is unchanged."""

    def test_version_first_refuses_on_the_version(self) -> None:
        v = M.VersionFirst().verify({}, {"scheme": "exact", "network": NET})
        self.assertEqual((v.get("isValid"), v.get("invalidReason")), (False, "invalid_x402_version"))

    def test_version_first_passes_f15(self) -> None:
        r = next(x for x in H.check_safety(M.VersionFirst(), M.vectors()) if x["check"].startswith("F15 "))
        self.assertTrue(r["pass"], r)


def transport(version_first: bool = True, settle_status: int = 401, verify_status: int | None = None):
    """The live case: /supported advertises NET; /verify refuses a payload with no x402Version of its own with HTTP
    200, isValid false, invalid_x402_version; /settle answers settle_status before reading the body."""
    sent: list[dict[str, Any]] = []

    def t(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        doc = json.loads(body) if body else None
        sent.append({"method": method, "url": url, "body": doc, "headers": dict(headers)})
        if url.endswith("/supported"):
            return 200, {}, json.dumps({"kinds": [{"x402Version": 2, "scheme": "exact", "network": NET}],
                                        "extensions": [], "signers": {}}).encode()
        if url.endswith("/settle"):
            return settle_status, {}, json.dumps({"error": "api_key_required"}).encode()
        if verify_status is not None:
            return verify_status, {}, b'{"error":"x"}'
        p = (doc or {}).get("paymentPayload")
        if version_first and not (isinstance(p, dict) and p.get("x402Version") == 2):
            return 200, {}, json.dumps({"isValid": False, "invalidReason": "invalid_x402_version",
                                        "invalidMessage": "only x402Version 2 is supported"}).encode()
        return 200, {}, json.dumps({"isValid": False, "invalidReason": "invalid_payload"}).encode()
    t.sent = sent  # type: ignore[attr-defined]
    return t


def run_unpaid(tr: Any) -> dict[str, Any]:
    clock = iter(range(0, 10_000, 5))
    return U.run("http://127.0.0.1:9", NET, ["eip155:84532", "eip155:11155111"], transport=tr,
                 clock=lambda: float(next(clock)), sleep=lambda s: None)


def status_of(doc: dict[str, Any], cid: str) -> str:
    for c in doc["results"][0]["checks"]:
        if c["check"].startswith(cid + " "):
            return "pass" if c["pass"] else "fail"
    return "not_run" if cid in doc["not_run"] else "absent"


class LiveCase(unittest.TestCase):
    """XC-255-AC05: the facilitator of 17 Dec, red at the base commit, graded right after this task."""

    def test_base_commit_graded_f15_and_f16_fail(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tar = subprocess.run(["git", "-C", ROOT, "archive", BASE, "src/x402conf"], capture_output=True, check=True)
            subprocess.run(["tar", "-x", "-C", d], input=tar.stdout, check=True)
            code = ("import json,sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(1, sys.argv[2]);"
                    "import test_f15_f16_grading as G; doc=G.run_unpaid(G.transport());"
                    "print(json.dumps([G.status_of(doc,'F15'), G.status_of(doc,'F16')]))")
            p = subprocess.run([sys.executable, "-c", code, os.path.join(d, "src"), os.path.join(ROOT, "tests")],
                               capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=os.path.join(d, "src")))
            self.assertEqual(json.loads(p.stdout.strip().splitlines()[-1]), ["fail", "fail"], p.stderr[-500:])

    def test_graded_right_now(self) -> None:
        tr = transport()
        doc = run_unpaid(tr)
        self.assertEqual(status_of(doc, "F15"), "pass", doc)
        self.assertEqual(status_of(doc, "F16"), "not_run")
        self.assertIn("signed", doc["not_run"]["F16"])
        self.assertLessEqual(len(tr.sent), 7)
        for r in tr.sent:
            self.assertNotIn("x-payment", {k.lower() for k in r["headers"]})
            self.assertNotIn("payment-signature", {k.lower() for k in r["headers"]})
        bodies = [r["body"]["paymentPayload"] for r in tr.sent if r["method"] == "POST"]
        self.assertTrue(all(b in ("not-an-object", {}) or (isinstance(b, dict) and b.get("x402Version") == 2
                                                          and b.get("payload") == {}) for b in bodies), bodies)
        f15 = next(c for c in doc["results"][0]["checks"] if c["check"].startswith("F15 "))
        self.assertTrue(all(v.get("graded") is False for k, v in f15["detail"].items() if k.startswith("settle:")), f15)


class NotGraded(unittest.TestCase):
    """XC-255-AC06: credentials or a missing path leave an answer ungraded; F15 with nothing graded is never a pass."""

    def test_401_everywhere_is_not_run_and_not_listed(self) -> None:
        doc = run_unpaid(transport(settle_status=401, verify_status=401))
        self.assertEqual(status_of(doc, "F15"), "not_run")
        self.assertIn("needs credentials", doc["not_run"]["F15"])
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import maintainer_run  # the listing decision: a passing run writes a row
        self.assertFalse(maintainer_run.facilitator_passed(doc))

    def test_404_and_405_are_named(self) -> None:
        doc = run_unpaid(transport(settle_status=405, verify_status=404))
        self.assertEqual(status_of(doc, "F15"), "not_run")
        self.assertIn("no such path", doc["not_run"]["F15"])

    def test_403_on_settle_only_grades_verify(self) -> None:
        doc = run_unpaid(transport(settle_status=403))
        self.assertEqual(status_of(doc, "F15"), "pass")


if __name__ == "__main__":
    unittest.main()
