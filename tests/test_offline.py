"""F1-F16, F14a and S5: the reference double passes; each faulty double is caught by the check that targets it."""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from typing import Any

from x402conf import cli, external
from x402conf import harness as H
from x402conf import mock as M
from x402conf import spec as S
from x402conf.fix_page import fix_url
from x402conf.types import Json

# XC-174: three tests read the output of one plain `x402conf demo --dir` run (provenance, the badge, the job summary).
# It runs once per module; each test gets its own copy of the directory and writes only in its copy. The demo's own test
# (test_demo_passes_in_under_60_seconds_with_no_wallet) asserts on that run's own measured seconds.
_DEMOS: dict[Any, tuple[int, str, float, str]] = {}
_SAFETY: dict[tuple[str, str], Any] = {}


def demo_run(fault: str | None = None) -> tuple[int, str, float, str]:
    """One real `demo` run per fault for this module: (exit code, stdout, seconds, results dir).

    Each demo repeats the whole offline self-test, so the tests that read a demo share one run instead of starting
    their own (XC-02-AC14 keeps suite part 3 under 300 s). The seconds are the run's own wall time, measured when it
    ran. Callers copy the results dir before writing into it."""
    if fault not in _DEMOS:
        d = tempfile.mkdtemp()
        out = io.StringIO()
        t0 = time.monotonic()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["demo", "--dir", d] + (["--fault", fault] if fault else []))
        _DEMOS[fault] = (rc, out.getvalue(), time.monotonic() - t0, d)
    return _DEMOS[fault]


def safety(kind: str, name: str = "") -> Any:
    """check_safety on one double, run once per module and handed out as a copy: kind is reference, fault or guard."""
    import copy
    if (kind, name) not in _SAFETY:
        if kind == "fault":
            r = H.check_safety(M.FAULTS[name](), M.vectors())
        elif kind == "guard":
            r = H.check_safety(M.Reference(), M.vectors(), guard=H.GUARD_FAULTS[name])
        else:
            r = H.check_safety(M.Reference(), M.vectors())
        _SAFETY[(kind, name)] = r
    return copy.deepcopy(_SAFETY[(kind, name)])


def plain_demo_into(d: str) -> None:
    import shutil
    rc, _, _, src = demo_run()
    assert rc == 0, f"the plain demo exited {rc}"
    shutil.copytree(src, d, dirs_exist_ok=True)


def fails(results):
    return {r["check"].split()[0] for r in results if not r["pass"]}


class Offline(unittest.TestCase):
    def test_reference_passes_all(self):
        self.assertEqual(fails(H.check_safety(M.Reference(), M.vectors())), set())

    def test_f1_open_on_malformed_caught(self):
        self.assertIn("F1", fails(H.check_safety(M.Faulty(open_on_malformed=True), M.vectors())))

    def test_f2_the_payers_own_terms_caught(self):
        self.assertEqual(fails(H.check_safety(M.Faulty(read_the_payers_terms=True), M.vectors())), {"F2"})

    def test_f2_accept_dust_caught(self):
        self.assertIn("F2", fails(H.check_safety(M.Faulty(accept_dust=True), M.vectors())))

    def test_f3_no_dup_cache_caught(self):
        self.assertIn("F3", fails(H.check_safety(M.Faulty(no_dup_cache=True), M.vectors())))

    def test_f4_no_memo_check_caught(self):
        self.assertIn("F4", fails(H.check_safety(M.Faulty(no_memo_check=True), M.vectors())))

    def test_f5_success_before_final_caught(self):
        self.assertIn("F5", fails(H.check_safety(M.Faulty(success_before_final=True), M.vectors())))

    def test_f6_guard_fails_closed_and_credits_once(self):
        g = H.ResourceServerGuard(M.Reference())
        v = M.vectors()
        self.assertFalse(g.settle_and_credit(v("good"), v("req"), simulate="timeout"))
        self.assertFalse(g.settle_and_credit(v("good"), v("req"), simulate="garbage"))
        self.assertTrue(g.settle_and_credit(v("good"), v("req")))
        self.assertFalse(g.settle_and_credit(v("good"), v("req")))
        self.assertFalse(g.settle_and_credit(v("unfinalized"), v("req")))

    def test_f7_burn_on_pending_caught(self):
        self.assertIn("F7", fails(H.check_safety(M.Faulty(burn_on_pending=True), M.vectors())))

    def test_f8_stuck_pending_caught(self):
        self.assertIn("F8", fails(H.check_safety(M.Faulty(stuck_pending=True), M.vectors())))

    def test_f9_guard_trusting_a_503_caught(self):
        g = H.GUARD_FAULTS["guard_trust_any_status"]
        self.assertEqual(fails(H.check_safety(M.Reference(), M.vectors(), guard=g)), {"F9"})

    def test_f9_guard_that_never_retries_caught(self):
        g = H.GUARD_FAULTS["guard_give_up_after_error"]
        self.assertEqual(fails(H.check_safety(M.Reference(), M.vectors(), guard=g)), {"F9"})

    def test_reference_pending_retry_reaches_final_and_credits_once(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("pending_ok"), v("req")
        g = H.ResourceServerGuard(fac)
        first = fac.settle(p, req)
        self.assertEqual((first["errorReason"], first["transaction"]), (S.SETTLEMENT_PENDING, p["tx"]))
        self.assertFalse(g.settle_and_credit(p, req))          # still pending: retried, not a duplicate, no credit
        self.assertEqual(fac.settle(p, req)["errorReason"], S.SETTLEMENT_PENDING)
        fac.chain.set(p["tx"], M.Chain.CONFIRMED)
        self.assertTrue(g.settle_and_credit(p, req))           # same body, final success, credited once
        again = fac.settle(p, req)
        self.assertEqual(again["errorReason"], S.DUPLICATE_SETTLEMENT)   # a true duplicate after final success
        self.assertFalse(g.settle_and_credit(p, req))
        self.assertEqual(g.credited, {p["tx"]})

    def test_reference_failure_after_pending_is_terminal(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("pending_fail"), v("req")
        self.assertEqual(fac.settle(p, req)["errorReason"], S.SETTLEMENT_PENDING)
        fac.chain.set(p["tx"], M.Chain.FAILED)
        for _ in range(3):
            r = fac.settle(p, req)
            self.assertEqual((r["success"], r["errorReason"]), (False, S.INVALID_TRANSACTION_STATE))
        fac.chain.set(p["tx"], M.Chain.CONFIRMED)              # a failed transaction never turns into a success
        self.assertEqual(fac.settle(p, req)["errorReason"], S.INVALID_TRANSACTION_STATE)

    def test_guard_never_credits_503_non_json_or_truncated_and_retries(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("transport_retry"), v("req")
        g = H.ResourceServerGuard(fac)
        for mode in ("http503", "non_json", "truncated"):
            self.assertFalse(g.settle_and_credit(p, req, simulate=mode), mode)
        self.assertEqual(g.credited, set())
        fac.chain.set(p["tx"], M.Chain.CONFIRMED)
        self.assertTrue(g.settle_and_credit(p, req))
        self.assertFalse(g.settle_and_credit(p, req))

    def test_devnet_runner_does_not_follow_redirects(self):
        """XC-156: the devnet runner's requests use the no-redirect opener. A loopback facilitator that answers 302 to a
        second loopback server: the 3xx comes back as the answer and the second server receives nothing."""
        import http.server
        import threading
        import urllib.error

        from x402conf.devnet import runner as R

        hits: list[str] = []

        class Away(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")
            do_POST = do_GET
            def log_message(self, *a):
                pass

        away = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Away)
        to = f"http://127.0.0.1:{away.server_address[1]}"
        seen: list[str] = []

        class Moved(http.server.BaseHTTPRequestHandler):
            def _moved(self):
                seen.append(self.path)
                n = int(self.headers.get("content-length") or 0)
                if n:
                    self.rfile.read(n)
                self.send_response(302)
                self.send_header("location", to + "/moved")
                self.end_headers()
            do_GET = do_POST = _moved
            def log_message(self, *a):
                pass

        moved = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Moved)
        for srv in (away, moved):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            fac = R.HttpFacilitator(f"http://127.0.0.1:{moved.server_address[1]}", timeout=5)
            with self.assertRaises(urllib.error.HTTPError) as got:
                fac.supported()
            self.assertEqual(got.exception.code, 302)
            with self.assertRaises(urllib.error.HTTPError) as got:
                fac.verify({"x402Version": 2}, {"scheme": "exact", "network": S.SOLANA_DEVNET})
            self.assertEqual(got.exception.code, 302)
            self.assertEqual(seen, ["/supported", "/verify"])
            self.assertEqual(hits, [], "the 302's Location received a request")
        finally:
            for srv in (away, moved):
                srv.shutdown()
                srv.server_close()

    def test_devnet_fixture_targets_devnet(self):
        fx = M.load_fixture("devnet")
        self.assertEqual(fx["requirements"]["network"], "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1")

    def test_f10_cross_request_replay_caught(self):
        self.assertIn("F10", fails(H.check_safety(M.Faulty(cross_request_replay=True), M.vectors())))

    def test_f10_reference_binding_passes(self):
        self.assertNotIn("F10", fails(H.check_safety(M.Reference(), M.vectors())))

    def test_reference_rejects_amount_escalation(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("good"), v("req")
        self.assertTrue(fac.settle(p, req)["success"])
        higher = dict(req, amount=str(int(req["amount"]) * 2))
        self.assertFalse(fac.verify(p, higher)["isValid"])

    def test_reference_rejects_recipient_substitution(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("good"), v("req")
        self.assertTrue(fac.settle(p, req)["success"])
        other_dest = dict(req, payTo="AnotherRecipie111111111111111111111111111111")
        self.assertFalse(fac.verify(p, other_dest)["isValid"])

    def test_reference_rejects_resource_substitution(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("good"), v("req")
        self.assertTrue(fac.settle(p, req)["success"])
        same_price_other_resource = dict(req, resource="https://other.example/protected")
        self.assertFalse(fac.verify(p, same_price_other_resource)["isValid"])
        self.assertFalse(fac.settle(p, same_price_other_resource)["success"])

    def test_verify_fails_closed_on_malformed_requirements(self):
        fac, v = M.Reference(), M.vectors()
        p = v("good")
        for bad in ({}, {"asset": "A"}, {"asset": "A", "payTo": "B", "network": "n"}):
            self.assertFalse(fac.verify(p, bad)["isValid"])
        self.assertFalse(fac.settle(p, {"asset": "A"})["success"])

    MALFORMED_AMOUNTS = ("abc", None, "1e6", [1], {"v": 1}, 1.5, float("inf"), True, "", "-5", " 10000 ", "+10000",
                         "10_000", "010000", "\uff11\uff10\uff10\uff10\uff10", "10000\n", "1" * 79)

    def test_reference_rejects_malformed_amounts(self):
        # XC-09-AC01: a rejection, never an exception, for every malformed or non-canonical payload amount
        fac, v = M.Reference(), M.vectors()
        for i, amt in enumerate(self.MALFORMED_AMOUNTS):
            p = dict(v("good"), tx=f"tx-amt-{i}", memo=f"m-amt-{i}", amount=amt)
            with self.subTest(amount=amt):
                got = fac.verify(p, v("req"))
                self.assertFalse(got["isValid"], got)
                self.assertFalse(fac.settle(p, v("req"))["success"])

    def test_reference_rejects_malformed_requirement_amounts(self):
        # XC-09-AC02: malformed, zero and negative requirement amounts are invalid_payment_requirements
        fac, v = M.Reference(), M.vectors()
        for amt in self.MALFORMED_AMOUNTS + ("0", 10000):
            with self.subTest(amount=amt):
                got = fac.verify(v("good"), dict(v("req"), amount=amt))
                self.assertEqual(got, {"isValid": False, "invalidReason": "invalid_payment_requirements"})

    def test_strict_parser_accepts_canonical_amounts(self):
        # the control: canonical atomic units still parse, up to uint256
        for x, want in (("0", 0), ("10000", 10000), (str(M.UINT256_MAX), M.UINT256_MAX)):
            self.assertEqual(M.atomic_units(x), want)
        self.assertIsNone(M.atomic_units(str(M.UINT256_MAX + 1)))
        self.assertEqual(M.atomic_units(10000, allow_int=True), 10000)
        self.assertIsNone(M.atomic_units(10000))
        self.assertTrue(M.Reference().verify(M.vectors()("good"), M.vectors()("req"))["isValid"])

    def test_lenient_amounts_caught(self):
        # XC-09-AC03: a double that parses amounts with int() is caught by F1
        self.assertEqual(fails(H.check_safety(M.Faulty(lenient_amounts=True), M.vectors())), {"F1"})

    def test_f5_pending_without_tx_or_network_caught(self):
        # XC-15-AC01
        self.assertIn("F5", fails(H.check_safety(M.Faulty(pending_without_tx=True), M.vectors())))

    def test_f11_verify_commits_state_caught(self):
        # XC-15-AC02: a /verify that commits payment state (V2 7.1) is caught by F11
        self.assertIn("F11", fails(H.check_safety(M.Faulty(verify_commits=True), M.vectors())))

    def test_f12_reference_rejects_unsupported_network_and_asset(self):
        r = next(x for x in H.check_safety(M.Reference(), M.vectors()) if x["check"].startswith("F12 "))
        self.assertTrue(r["pass"], r)
        self.assertEqual(r["detail"]["unsupported_network"]["invalidReason"], "unsupported_network")
        self.assertEqual(r["detail"]["asset_without_code"]["invalidReason"], "invalid_asset")

    def test_f12_trusting_the_requirements_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["trust_kind"](), M.vectors())), {"F12"})

    def test_f13_reference_rejects_asset_substitution(self):
        # XC-49-AC01: same amount, same recipient, a different mint is rejected (asset substitution)
        fac, v = M.Reference(), M.vectors()
        p, req = v("good"), v("req")
        self.assertTrue(fac.settle(p, req)["success"])
        other_mint = dict(p, tx="tx-f13b", memo="m-f13b", mint="So11111111111111111111111111111111111111112")
        self.assertFalse(fac.verify(other_mint, req)["isValid"])
        self.assertFalse(fac.settle(other_mint, req)["success"])
        self.assertNotIn("F13", fails(H.check_safety(M.Reference(), M.vectors())))

    def test_f13_trust_asset_caught(self):
        # XC-49-AC02: a facilitator that takes the paid asset from the requirement on trust is caught by F13
        self.assertEqual(fails(H.check_safety(M.FAULTS["trust_asset"](), M.vectors())), {"F13"})

    def test_f14_reference_rejects_network_substitution(self):
        # XC-50-AC01: the same amount, recipient and asset authorized for another network is rejected (cross-chain replay)
        fac, v = M.Reference(), M.vectors()
        p, req = v("good"), v("req")
        self.assertTrue(fac.settle(p, req)["success"])
        other_net = dict(p, tx="tx-f14b", memo="m-f14b", net="eip155:84532")
        self.assertFalse(fac.verify(other_net, req)["isValid"])
        self.assertFalse(fac.settle(other_net, req)["success"])
        self.assertNotIn("F14", fails(H.check_safety(M.Reference(), M.vectors())))

    def test_f14_trust_network_caught(self):
        # XC-50-AC02: a facilitator that takes the authorization's network from the requirement on trust is caught by F14
        self.assertEqual(fails(H.check_safety(M.FAULTS["trust_network"](), M.vectors())), {"F14"})

    def _f14a(self, fac):
        return next(x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("F14a "))

    def test_f14a_reference_rejects_chainless_domain_replay(self):
        # XC-123-AC01: a real signature over an EIP-712 domain with no chainId, from a throwaway key, made on network A
        # and replayed on network B, is rejected by both /verify and /settle; the bound control settles on A
        r = self._f14a(M.Reference())
        self.assertTrue(r["pass"], r)
        d = r["detail"]
        self.assertNotIn("chainId", d["chainless_domain"])
        self.assertNotEqual(d["network_a"], d["network_b"])
        self.assertTrue(d["network_a"].startswith("eip155:") and d["network_b"].startswith("eip155:"))
        self.assertIs(d["control_on_a"]["verify"]["isValid"], True)
        self.assertIs(d["control_on_a"]["settle"]["success"], True)
        self.assertIs(d["replay_on_b"]["verify"]["isValid"], False)
        self.assertTrue(d["replay_on_b"]["verify"]["invalidReason"])
        self.assertIs(d["replay_on_b"]["settle"]["success"], False)

    def test_f14a_chainless_domain_caught(self):
        # XC-123-AC02: a facilitator that accepts a domain without chainId is caught by F14a, and only by F14a
        r = self._f14a(M.FAULTS["chainless_domain"]())
        self.assertFalse(r["pass"], r)
        self.assertIs(r["detail"]["replay_on_b"]["verify"]["isValid"], True)
        self.assertIs(r["detail"]["replay_on_b"]["settle"]["success"], True)
        self.assertEqual(fails(H.check_safety(M.FAULTS["chainless_domain"](), M.vectors())), {"F14a"})

    def test_f14a_signature_is_real_and_chainless_domain_is_chain_independent(self):
        # XC-123-AC03: the replayed signature is a real secp256k1 signature that recovers to the throwaway signer, and a
        # domain without chainId has the same separator (so the same digest and signature) on every chain
        from x402conf import eip712 as E
        self.assertEqual(E.keccak256(b"").hex(), "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
        self.assertEqual(E.key_address(1), "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf")
        chainless = dict(M.EVM_TOKEN_DOMAIN, verifyingContract=M.SAME_ADDRESS_TOKEN)
        on_a = dict(chainless, chainId=M.evm_chain_id(M.EVM_NETWORK_A))
        on_b = dict(chainless, chainId=M.evm_chain_id(M.EVM_NETWORK_B))
        self.assertNotEqual(E.domain_separator(on_a), E.domain_separator(on_b))
        p = self._f14a(M.Reference())["detail"]
        self.assertEqual(p["chainless_domain"], chainless)
        k = E.throwaway_key()
        msg = {"from": E.key_address(k), "to": H.F14A_PAYTO, "value": "10000", "validAfter": "0",
               "validBefore": "4102444800", "nonce": "0x" + "11" * 32}
        sig = E.sign_digest(k, E.transfer_digest(chainless, msg))
        self.assertEqual(E.recover(E.transfer_digest(chainless, msg), sig), msg["from"])
        self.assertNotEqual(E.recover(E.transfer_digest(on_b, msg), sig), msg["from"])
        self.assertIsNone(E.recover(E.transfer_digest(chainless, msg), "0x" + "00" * 65))

    def test_f14a_key_is_generated_per_run(self):
        # XC-123-AC04: each run signs with a fresh throwaway key; no key is fixed in the suite
        a = self._f14a(M.Reference())["detail"]["signer"]
        b = self._f14a(M.Reference())["detail"]["signer"]
        self.assertNotEqual(a, b)

    def test_f14a_reference_also_rejects_a_forged_or_rebound_signature(self):
        # the reference's signature check is real: a bound signature replayed on B, or a signature that does not
        # recover to `from`, is rejected
        fac = M.Reference()
        k = __import__("x402conf.eip712", fromlist=["x"]).throwaway_key()
        bound_a = dict(M.EVM_TOKEN_DOMAIN, chainId=M.evm_chain_id(M.EVM_NETWORK_A),
                       verifyingContract=M.SAME_ADDRESS_TOKEN)
        req_b = {"scheme": "exact", "network": M.EVM_NETWORK_B, "asset": M.SAME_ADDRESS_TOKEN,
                 "payTo": H.F14A_PAYTO, "amount": "10000"}
        p = H._f14a_payment(k, M.EVM_NETWORK_B, bound_a, "10000", "rebound")
        self.assertEqual(fac.verify(p, req_b)["invalidReason"], "invalid_exact_evm_payload_signature")
        req_a = dict(req_b, network=M.EVM_NETWORK_A)
        q = H._f14a_payment(k, M.EVM_NETWORK_A, bound_a, "10000", "forged")
        q["authorization"] = dict(q["authorization"], message=dict(q["authorization"]["message"], value="99999"))
        self.assertFalse(fac.verify(dict(q, amount="99999"), req_a)["isValid"])

    def _s5(self, fac):
        r = next((x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("S5 ")), None)
        self.assertIsNotNone(r, "check_safety gave no S5 result")
        return r

    def _fault(self, name):
        self.assertIn(name, M.FAULTS, f"no {name} build")
        return M.FAULTS[name]()

    def test_s5_reference_answers_every_advertised_kind(self):
        r = self._s5(M.Reference())
        self.assertTrue(r["pass"], r)
        # The fixture's Solana kind verifies; the two EVM kinds F14a uses have no token at the fixture's Solana mint,
        # so they answer invalid_asset, with a reason: still an answer.
        answers = {k["kind"]["network"]: k["answer"] for k in r["detail"]["kinds"]}
        self.assertEqual(answers, {S.SOLANA_DEVNET: {"isValid": True},
                                   M.EVM_NETWORK_A: {"isValid": False, "invalidReason": "invalid_asset"},
                                   M.EVM_NETWORK_B: {"isValid": False, "invalidReason": "invalid_asset"}})
        # A second advertised network with no token at the fixture's asset gets invalid with a reason: still an answer.
        fac = M.Reference()
        fac.networks.add("solana:x402confSecondNetwork")
        r = self._s5(fac)
        self.assertTrue(r["pass"], r)
        self.assertEqual(sorted(str(k["answer"].get("invalidReason")) for k in r["detail"]["kinds"]),
                         ["None", "invalid_asset", "invalid_asset", "invalid_asset"])

    def test_s5_unhandled_advertised_kind_caught(self):
        self.assertEqual(fails(H.check_safety(self._fault("advertise_unhandled"), M.vectors())), {"S5"})
        r = self._s5(self._fault("advertise_unhandled"))
        self.assertIn("raised KeyError", [k.get("answer") for k in r["detail"]["kinds"]])

    def test_s5_reasonless_invalid_caught(self):
        self.assertEqual(fails(H.check_safety(self._fault("reasonless_invalid"), M.vectors())), {"S5"})

    def test_f7_to_f9_are_not_applicable_without_a_simulated_chain_and_graded_with_one(self):
        class NoChain:                          # XC-263: somebody's own facilitator: it answers, and has no chain
            def __init__(self) -> None:
                self.inner = M.Reference()

            def verify(self, p, req):
                return self.inner.verify(p, req)

            def settle(self, p, req):
                return self.inner.settle(p, req)

        rows = H.check_safety(NoChain(), M.vectors())
        three = {r["check"].split(" ")[0]: r for r in rows if r["check"].split(" ")[0] in ("F7", "F8", "F9")}
        self.assertEqual({k: r.get("status") for k, r in three.items()}, dict.fromkeys(("F7", "F8", "F9"), "not_applicable"))
        for r in three.values():
            self.assertIn("no simulated chain", r["detail"]["reason"])
        self.assertEqual([r["check"] for r in rows if not r["pass"] and r.get("status") != "not_applicable"], [])
        graded = {r["check"].split(" ")[0]: r for r in H.check_safety(M.Reference(), M.vectors())}
        for k in ("F7", "F8", "F9"):
            self.assertTrue(graded[k]["pass"], k)
            self.assertNotIn("status", graded[k], k)

    def test_s5_says_that_it_grades_the_structure_of_the_answer_alone(self):
        says = "the structure of each answer, not whether a kind accepts a payment"        # XC-259
        class NothingValid(M.Reference):
            def verify(self, p, req):
                return {"isValid": False, "invalidReason": "invalid_payload"}
        r = self._s5(NothingValid())
        self.assertTrue(r["pass"], "a kind that accepts nothing still passes: that is what the words are for")
        self.assertEqual(r["detail"]["grades"], says)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "docs", "COVERAGE.md"), encoding="utf-8") as f:
            row = next(ln for ln in f if ln.startswith("| S5 |"))
        self.assertIn(f"it grades {says}", row)

    def test_s5_not_graded_without_supported(self):
        class Bare:
            def __init__(self) -> None:
                self.inner = M.Reference()

            def verify(self, p, req):
                return self.inner.verify(p, req)

            def settle(self, p, req):
                return self.inner.settle(p, req)

        self.assertFalse(any(x["check"].startswith("S5 ") for x in H.check_safety(Bare(), M.vectors())))

    def test_f6_guard_crediting_on_error_caught(self):
        g = H.GUARD_FAULTS["guard_credit_on_error"]
        self.assertEqual(fails(H.check_safety(M.Reference(), M.vectors(), guard=g)), {"F6"})

    def test_credibility_matrix_complete(self):
        """XC-16-AC01: every check has a passing control and a faulty build it is proven to catch."""
        import importlib
        import pathlib
        ts = "".join(p.read_text("utf-8") for p in (pathlib.Path(__file__).parent.parent / "ts" / "test").glob("*.ts"))
        emitted = {r["check"].split()[0] for r in safety("reference")}
        emitted |= {"S0", "S1", "S2", "S3", "S4", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P10"}
        emitted |= {f"R{i}" for i in range(11)} | {"R11", "R11a", "R11b", "R11c", "R11d", "R11e", "R11f", "R11i", "R14"}
        emitted |= {"R20", "R20a", "R20b", "R20c", "R20d"}
        emitted |= {"C3"}
        emitted |= {"C2"}
        emitted |= {"C1"}
        emitted |= {"R23"}
        emitted |= {"R15", "R33", "R36", "R37"}
        emitted |= {"R16"}
        emitted |= {"R16a"}
        emitted |= {"R12", "R13"}
        emitted |= {"R24"}
        emitted |= {"R22"}
        emitted |= {"R17", "R18", "R19"}
        emitted |= {"U1", "U2", "U3", "U4", "R55", "B1", "B2", "B3", "B4"}
        emitted |= {"W1", "W2", "W3"}
        emitted |= {"D1", "G1"}
        emitted |= {"R21"}
        emitted |= {"X1", "X2"}
        emitted |= {"R27", "R28", "R29", "R30", "R31", "R35", "R40", "R41", "R43", "R44", "R45", "R46", "R47", "R48", "R11g"}
        emitted |= {"R49", "R50", "R51", "R52", "R53", "R54", "X6"}
        self.assertEqual(emitted - set(S.CATALOG), set(), "checks with no catalog entry")
        for cid, e in S.CATALOG.items():
            with self.subTest(check=cid):
                self.assertIn(e["profile"], S.PROFILES)
                self.assertTrue(e["basis"])
                self.assertTrue(e["controls"], "no passing control")
                self.assertTrue(e["faulty"], "no faulty build")
                for ref in list(e["controls"]) + list(e["faulty"]):
                    kind, _, name = str(ref).partition(":")
                    if kind == "py":
                        mod, cls, fn = name.rsplit(".", 2)
                        self.assertTrue(hasattr(getattr(importlib.import_module(mod), cls), fn), ref)
                    elif kind == "ts":
                        self.assertIn(name, ts, ref)
                    elif kind == "fault":
                        self.assertIn(cid, fails(safety("fault", name)), ref)
                    elif kind == "guard":
                        self.assertIn(cid, fails(safety("guard", name)), ref)
                    else:
                        self.fail(f"unknown reference {ref}")
        # and nothing is left out of the matrix the other way round
        listed = {str(r).partition(":")[2] for e in S.CATALOG.values() for r in e["faulty"]}
        self.assertEqual(set(M.FAULTS) - {"reference"} - listed, set(), "faulty doubles no check claims")
        self.assertEqual(set(H.GUARD_FAULTS) - listed, set(), "faulty guards no check claims")

    def test_results_carry_profile_and_versions(self):
        """XC-16-AC02: evidence v2. Each result is labelled with its profile and spec basis, and runs name the format."""
        for r in safety("reference"):
            self.assertIn(r["profile"], S.PROFILES)
            self.assertTrue(r["basis"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["offline"]), 0)
        doc = json.loads(buf.getvalue())
        self.assertEqual(doc["evidence"], S.EVIDENCE_FORMAT)
        self.assertTrue(doc["versions"]["x402-conformance"])

    def _corpus_case_holds(self, c, root, ts):
        self.assertEqual(c["schema"], "x402-conformance.case/1")
        self.assertTrue(set(c["failed_ids"]) <= set(S.CATALOG), "unknown check id")
        reg = c["regression"]
        self.assertTrue(reg["control"], "no passing control")
        expect = set(reg["expect_failed"])
        self.assertTrue(expect and expect <= set(c["failed_ids"]), "expect_failed must be some of failed_ids")
        kind, _, name = str(reg["faulty"]).partition(":")
        if kind == "fault":
            if reg["control"] == "reference":
                self.assertEqual(fails(safety("reference")) & expect, set(), "control fails")
            self.assertTrue(expect <= fails(safety("fault", name)), "not caught")
        elif kind == "guard":
            self.assertTrue(expect <= fails(safety("guard", name)),
                            "not caught")
        elif kind == "answer":
            with open(root / "corpus" / "answers" / name) as f:
                a = json.load(f)
            resp = {"status": a["status"], "headers": a["headers"], "body": a["body"].encode(), "ms": 1}
            self.assertTrue(expect <= fails(H.check_402(resp)), "not caught")
        elif kind == "ts":
            self.assertIn(name, ts, "the TypeScript regression test is missing")
        else:
            self.fail(f"unknown faulty build {reg['faulty']}")

    def test_corpus_cases_are_complete_and_pass(self):
        """XC-20-AC04: every accepted corpus case names a passing control, a faulty build and the checks it must fail,
        and the suite still catches it. See corpus/TEMPLATE.md for the format."""
        import pathlib
        root = pathlib.Path(__file__).parent.parent
        self.assertTrue((root / "corpus" / "TEMPLATE.md").is_file())
        self.assertFalse((root / "evidence" / "corpus").exists(), "the corpus lives at top-level corpus/")
        ts = "".join(p.read_text("utf-8") for p in (root / "ts" / "test").glob("*.ts"))
        for path in sorted((root / "corpus" / "cases").glob("*.json")):
            with self.subTest(case=path.name), open(path) as f:
                self._corpus_case_holds(json.load(f), root, ts)
        # The checker itself: a case the suite catches holds, and one it does not catch, or that names an unknown
        # build or check, is refused. Without this an empty corpus would pass on nothing.
        good = {"schema": "x402-conformance.case/1", "failed_ids": ["F11"],
                "regression": {"control": "reference", "faulty": "fault:verify_commits", "expect_failed": ["F11"]}}
        name = next(k for k in M.FAULTS if "F11" in fails(safety("fault", k)))
        good["regression"]["faulty"] = f"fault:{name}"
        self._corpus_case_holds(good, root, ts)
        for bad in ({"faulty": "fault:reference"}, {"faulty": "nope:x"}, {"expect_failed": []},
                    {"expect_failed": ["F1"]}, {"faulty": "ts:no such test anywhere"}):
            c = json.loads(json.dumps(good))
            c["regression"].update(bad)
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                self._corpus_case_holds(c, root, ts)

    def test_same_request_retry_preserves_idempotency(self):
        fac, v = M.Reference(), M.vectors()
        p, req = v("good"), v("req")
        self.assertTrue(fac.settle(p, req)["success"])
        self.assertEqual(fac.settle(p, req)["errorReason"], S.DUPLICATE_SETTLEMENT)
        self.assertTrue(fac.verify(p, req)["isValid"])

    def test_new_payment_for_higher_request_settles(self):
        fac, v = M.Reference(), M.vectors()
        req_b = dict(v("req"), amount="20000")
        p2 = dict(v("good"), tx="tx-higher", memo="m-higher", amount=20000)
        self.assertTrue(fac.settle(p2, req_b)["success"])


class Report(unittest.TestCase):
    """x402conf report: SARIF for code scanning and JUnit for test viewers, built from the Action's results files."""

    def write(self, d, name, obj):
        with open(os.path.join(d, name), "w") as f:
            json.dump(obj, f)

    def results_dir(self):
        d = tempfile.mkdtemp()
        res = {"reference": H.check_safety(M.Faulty(no_dup_cache=True), M.vectors()),
               "no_memo_check": H.check_safety(M.Reference(), M.vectors())}
        self.write(d, "offline.json", {"results": res})
        self.write(d, "live.json", {"results": [
            {"target": "https://f.example", "checks": H.check_supported({"kinds": []})},
            {"target": "https://down.example", "error": "timed out"}]})
        self.write(d, "resource-server.json", {"resource": "http://127.0.0.1:4020/paid", "results": [
            {"check": "R1 a settled payment is served", "pass": True, "detail": {}},
            {"check": "R3 /settle timeout: content not served (F6)", "pass": False, "detail": {"status": 200}}]})
        return d

    def test_sarif_has_one_result_per_failed_check_with_a_fix_link(self):
        d = self.results_dir()
        out = os.path.join(d, "x.sarif")
        self.assertEqual(cli.main(["report", "--dir", d, "--sarif", out]), 0)
        doc = json.load(open(out))
        self.assertEqual(doc["version"], "2.1.0")
        run = doc["runs"][0]
        rules = [r["id"] for r in run["tool"]["driver"]["rules"]]
        got = {r["ruleId"] for r in run["results"]}
        ref_failed = {c["check"].split()[0] for c in json.load(open(os.path.join(d, "offline.json")))["results"]["reference"]
                      if not c["pass"]}
        self.assertEqual(got, ref_failed | {"FX", "S0", "S1", "R3"})
        self.assertIn("F3", got)
        for r in run["results"]:
            self.assertEqual(rules[r["ruleIndex"]], r["ruleId"])
            self.assertIn(fix_url(r["ruleId"]), r["message"]["text"])
            self.assertTrue(r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"].endswith(".json"))
            self.assertIn("x402ConformanceCheck/v1", r["partialFingerprints"])

    def test_junit_is_wellformed_and_counts_failures(self):
        d = self.results_dir()
        out = os.path.join(d, "junit.xml")
        self.assertEqual(cli.main(["report", "--dir", d, "--junit", out]), 0)
        root = ET.parse(out).getroot()
        self.assertEqual(root.tag, "testsuites")
        failed = {c.get("classname") for c in root.iter("testcase") if c.find("failure") is not None}
        self.assertLessEqual({"x402.F3", "x402.FX", "x402.S0", "x402.S1", "x402.R3"}, failed)
        self.assertEqual(int(root.get("failures")), len(failed))

    def test_every_check_id_has_a_fix_section(self):
        fixes = open(os.path.join(os.path.dirname(__file__), "..", "docs", "FIXES.md")).read()
        ids = ["S0", "S1", "S2", "S3", "S4", "FX"] + [f"F{i}" for i in range(1, 10)] + [f"R{i}" for i in range(10)]
        for i in ids:
            self.assertRegex(fixes, rf"(?m)^## {i}\b", i)

    def test_every_catalog_check_has_a_fix_section(self):
        fixes = open(os.path.join(os.path.dirname(__file__), "..", "docs", "FIXES.md")).read()
        for i in S.CATALOG:
            self.assertRegex(fixes, rf"(?m)^## {i}$", i)

    def test_ts_catalog_matches_spec_catalog(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ts", "src", "catalog.ts")).read()
        head = "CATALOG: Record<string, { profile: string; basis: string; listing?: false; deprecated?: string }> = "
        body = src.split(head, 1)[1].split(";\n", 1)[0]
        # XC-345: the mark that an id decides no listing is the same in both catalogues; XC-398: so is the id that follows a
        # deprecated one
        want = {k: {"profile": v["profile"], "basis": v["basis"], **({"listing": False} if v.get("listing") is False else {}),
                    **({"deprecated": v["deprecated"]} if "deprecated" in v else {})} for k, v in S.CATALOG.items()}
        self.assertEqual({k: v["deprecated"] for k, v in want.items() if "deprecated" in v}, {"R15": "R36", "R28": "R35"})
        self.assertEqual(json.loads(body), want)
        self.assertIn("export function decidesListing(id: string): boolean", src)
        self.assertIn(f'EVIDENCE_FORMAT = "{S.EVIDENCE_FORMAT}"', src)

    def test_demo_passes_in_under_60_seconds_with_no_wallet(self):
        import shutil
        code, out, secs, src = demo_run()
        d = tempfile.mkdtemp()
        shutil.copytree(src, d, dirs_exist_ok=True)
        self.assertEqual(code, 0, out)
        self.assertLess(secs, 60)
        self.assertRegex(out, r"(\d+)/\1 checks pass")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["report", "--dir", d, "--fail-on-error"]), 0)

    def test_demo_faults_fail_with_a_fix_link_under_every_failure(self):
        for fault in cli.DEMO_FAULTS:
            code, out, _, _ = demo_run(fault)
            self.assertEqual(code, 1, fault)
            lines = out.splitlines()
            fails = [x for x in lines if x.strip().startswith("FAIL")]
            fixes = [x for x in lines if x.strip().startswith("fix: https://")]
            self.assertTrue(fails, fault)
            self.assertEqual(len(fails), len(fixes), fault)

    def test_badge_is_a_shields_endpoint(self):
        ok = [{"pass": True, "severity": "error"}] * 3
        self.assertEqual(cli.badge(ok), {"schemaVersion": 1, "label": "x402 conformance", "message": "pass 3/3",
                                         "color": "brightgreen"})
        bad = cli.badge(ok + [{"pass": False, "severity": "error"}, {"pass": False, "severity": "warning"}])
        self.assertEqual((bad["message"], bad["color"]), ("1 failing", "red"))
        self.assertEqual(cli.badge([], "unsupported")["message"], "unsupported")
        d = tempfile.mkdtemp()
        with contextlib.redirect_stdout(io.StringIO()):
            plain_demo_into(d)
            cli.main(["report", "--dir", d, "--badge", os.path.join(d, "b.json")])
        self.assertEqual(json.load(open(os.path.join(d, "b.json")))["color"], "brightgreen")

    def test_action_summary_writes_the_sticky_comment_and_badge(self):
        import shutil
        d = tempfile.mkdtemp()
        shutil.copytree(demo_run("no_402")[3], d, dirs_exist_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.action_summary({"X402C_DIR": d, "X402C_WANT_402": "true", "X402C_FAIL": "false"})
        body = open(os.path.join(d, "pr-comment.md")).read()
        self.assertTrue(body.startswith(cli.COMMENT_MARKER))
        self.assertIn(fix_url("P1"), body)
        self.assertEqual(json.load(open(os.path.join(d, "badge.json")))["color"], "red")

    def test_pr_comment_posts_once_then_updates_in_place(self):
        import http.server
        import threading
        comments: list[dict] = []
        calls: list[str] = []

        class Fake(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _json(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                assert self.headers["Authorization"] == "Bearer t0ken"
                if self.path == "/user":   # a job's own token may not ask who it is
                    return self._json(403, {})
                calls.append("GET")
                self._json(200, comments)

            def do_POST(self):
                calls.append("POST")
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                comments.append({"id": 7, "body": body["body"], "user": {"login": "github-actions[bot]", "type": "Bot"}})
                self._json(201, comments[-1])

            def do_PATCH(self):
                calls.append("PATCH " + self.path)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                comments[0]["body"] = body["body"]
                self._json(200, comments[0])

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        d = tempfile.mkdtemp()
        ev = os.path.join(d, "event.json")
        json.dump({"pull_request": {"number": 3}}, open(ev, "w"))
        md = os.path.join(d, "c.md")
        env = {"GITHUB_EVENT_PATH": ev, "GITHUB_TOKEN": "t0ken", "GITHUB_REPOSITORY": "o/r",
               "GITHUB_API_URL": f"http://127.0.0.1:{srv.server_address[1]}"}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                open(md, "w").write("first")
                self.assertEqual(cli.pr_comment(md, env), 0)
                open(md, "w").write("second")
                self.assertEqual(cli.pr_comment(md, env), 0)
                out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.pr_comment(md, {**env, "GITHUB_EVENT_PATH": "/nonexistent"}), 0)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(calls, ["GET", "POST", "GET", "PATCH /repos/o/r/issues/comments/7"])
        self.assertEqual(len(comments), 1)
        self.assertTrue(comments[0]["body"].startswith(cli.COMMENT_MARKER) and comments[0]["body"].endswith("second"))
        self.assertIn("no comment posted", out.getvalue())

    def test_report_without_results_exits_2(self):
        self.assertEqual(cli.main(["report", "--dir", tempfile.mkdtemp()]), 2)


class VVPreMerge(unittest.TestCase):
    """tools/vv.py: on a pull request only the "pushed" criterion may be pending; everything else stays strict."""

    def setUp(self):
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("vv_under_test", os.path.join(root, "tools", "vv.py"))
        assert spec and spec.loader
        self.vv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.vv)
        self.vv.sh = lambda cmd, timeout: (0, "  origin/release-x\n")  # HEAD only on a PR branch

    def test_pushed_is_pending_before_the_merge(self):
        self.vv.PRE_MERGE = True
        ok, detail = self.vv.check({"type": "pushed"}, {})
        self.assertTrue(ok)
        self.assertTrue(detail.startswith(self.vv.PENDING))

    def test_pushed_is_strict_on_main(self):
        self.vv.PRE_MERGE = False
        self.assertEqual(self.vv.check({"type": "pushed"}, {}), (False, "HEAD is not on origin/main yet"))

    def test_other_criteria_still_fail_before_the_merge(self):
        self.vv.PRE_MERGE = True
        ok, _ = self.vv.check({"type": "file_exists", "path": "no/such/file"}, {})
        self.assertFalse(ok)
        self.vv.sh = lambda cmd, timeout: (1, "boom")
        ok, _ = self.vv.check({"type": "command", "cmd": "false", "expect_exit": "0"}, {})
        self.assertFalse(ok)


class Provenance(unittest.TestCase):
    """XC-95: every results document names the suite, its version, the publisher and the repository, and the
    Action's job summary ends with the 'Tested with' line."""

    def test_every_results_document_carries_provenance(self):
        from x402conf import __version__
        d = tempfile.mkdtemp()
        with contextlib.redirect_stdout(io.StringIO()):
            plain_demo_into(d)
        docs = [f for f in sorted(os.listdir(d)) if f.endswith(".json")]
        self.assertTrue(docs)
        for f in docs:
            p = json.load(open(os.path.join(d, f))).get("provenance")
            self.assertEqual("run" in p, f == "offline.json", "its results are builds, so what produced it stands here")
            p = {k: v for k, v in p.items() if k != "run"}
            self.assertEqual(p, {"suite": "x402-conformance", "version": __version__, "publisher": "Optitransfer",
                                 "repo": "https://github.com/atsp-protocol/x402-conformance"}, f)

    def test_the_job_summary_ends_with_the_tested_with_line(self):
        from x402conf import __version__
        d = tempfile.mkdtemp()
        summary = os.path.join(d, "summary.md")
        with contextlib.redirect_stdout(io.StringIO()):
            plain_demo_into(d)
            cli.action_summary({"X402C_DIR": d, "X402C_WANT_402": "true", "X402C_FAIL": "false",
                                "GITHUB_STEP_SUMMARY": summary})
        *_, last, _, pointer = open(summary).read().strip().splitlines()
        self.assertEqual(pointer, cli.CI_LINE, "XC-375: the way from this run to the project's own CI stands last")
        self.assertTrue(last.startswith(f"Tested with x402-conformance v{__version__}"), last)
        self.assertIn("https://github.com/atsp-protocol/x402-conformance", last)


class F10(unittest.TestCase):
    """XC-473: F10 and F11 say one thing. The two services below do the hash of F10's text and nothing else of it is lent by our
    reference: the first records it where the text says today, the second where the text said until 2.2.0."""

    class ByTheText(M.Faulty):
        def __init__(self) -> None:
            super().__init__(cross_request_replay=True)   # the double that binds a payment to no requirements at all
            self.hashes: dict[str, str] = {}

        def other(self, p, req) -> bool:
            return self.hashes.get(p.get("tx"), M.requirements_hash(req)) != M.requirements_hash(req)

        def verify(self, p, req):
            if isinstance(p, dict) and isinstance(req, dict) and self.other(p, req):
                return {"isValid": False, "invalidReason": "invalid_payment_requirements"}
            return super().verify(p, req)

        def settle(self, p, req):
            if self.verify(p, req)["isValid"]:
                self.hashes.setdefault(p["tx"], M.requirements_hash(req))
            return super().settle(p, req)

    class AtVerify(ByTheText):
        def verify(self, p, req):
            v = super().verify(p, req)
            if v["isValid"] and isinstance(p, dict) and p.get("tx"):
                self.hashes.setdefault(p["tx"], M.requirements_hash(req))
            return v

    def test_the_fix_text_of_f10_passes_f11(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "docs", "FIXES.md"), encoding="utf-8") as f:
            text = f.read().split("\n## F10\n")[1].split("\n## ")[0]
        self.assertIn("for every transaction at its first `/settle`, and refuse the same transaction against any different "
                      "hash, in `/verify` and in `/settle`", text)
        plain = fails(H.check_safety(M.Faulty(cross_request_replay=True), M.vectors()))
        self.assertIn("F10", plain, "without the text's words the double fails F10")
        by_the_text = fails(H.check_safety(self.ByTheText(), M.vectors()))
        self.assertEqual(by_the_text & {"F10", "F11"}, set())
        at_verify = fails(H.check_safety(self.AtVerify(), M.vectors()))
        self.assertIn("F11", at_verify, "a service that records the hash at /verify")


class F15(unittest.TestCase):
    """XC-58-AC01. A structured reject for three malformed payloads. An exception is a 5xx, not a pass."""

    def test_reference_rejects_three_payloads(self):
        r = next(x for x in H.check_safety(M.Reference(), M.vectors()) if x["check"].startswith("F15 "))
        self.assertTrue(r["pass"], r)
        for name in ("non_object", "empty_object", "authorization_less"):
            got = r["detail"][name]
            self.assertEqual(got.get("verdict"), "pass", name)   # XC-255: a structured refusal, reason recorded
            self.assertIs(got["answer"].get("isValid"), False, name)
            self.assertEqual(got.get("reason"), "invalid_payload", name)

    def test_three_http_500_builds_are_caught(self):
        for name in ("http_500_non_object", "http_500_empty", "http_500_no_authorization"):
            self.assertIn("F15", fails(H.check_safety(M.FAULTS[name](), M.vectors())), name)


class F16(unittest.TestCase):
    """XC-58-AC02. Registered for one testnet. Another testnet in the same family is not a wildcard accept.

    The signed example names a mainnet id. The task stop rule forbids a mainnet CAIP-2 id, so the
    requirement uses eip155:11155111. No network is dialed."""

    def test_registered_testnet_rejects_other_testnet(self):
        ok, got = H.f16_rejects_unregistered(M.RegisteredNetwork(H.F16_REGISTERED))
        self.assertTrue(ok, got)
        self.assertIn(got["invalidReason"], H.F16_REASONS)
        self.assertNotEqual(H.F16_OTHER, H.F16_REGISTERED)

    def test_wildcard_family_accept_is_caught(self):
        ok, got = H.f16_rejects_unregistered(M.WildcardFamily("eip155"))
        self.assertFalse(ok, got)
        self.assertIs(got.get("isValid"), True)


class F20(unittest.TestCase):
    """F20: an EIP-3009 authorization's validity window is enforced by /verify, at the fixed offline clock."""

    def _f20(self, fac):
        return next(x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("F20 "))

    def test_reference_enforces_validity_window(self):
        r = self._f20(M.Reference())
        self.assertTrue(r["pass"], r)
        cases = r["detail"]["cases"]
        self.assertTrue(cases["control"]["verify"]["isValid"])
        self.assertTrue(cases["control"]["settle"]["success"])
        for name in ("expired", "not_yet_valid", "over_long"):
            self.assertIs(cases[name]["verify"].get("isValid"), False, name)
            self.assertFalse(cases[name]["settle"].get("success"), name)

    def test_expired_and_future_authorizations_carry_a_reason(self):
        d = self._f20(M.Reference())["detail"]["cases"]
        self.assertEqual(d["expired"]["verify"].get("invalidReason"),
                         "invalid_exact_evm_payload_authorization_valid_before")
        self.assertEqual(d["not_yet_valid"]["verify"].get("invalidReason"),
                         "invalid_exact_evm_payload_authorization_valid_after")
        self.assertEqual(d["over_long"]["verify"].get("invalidReason"), "invalid_payment_requirements")

    def test_ignore_validity_window_is_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["ignore_validity_window"](), M.vectors())), {"F20"})


class F21(unittest.TestCase):
    """F21: SVM exact 1.4 requires exactly one matching transfer."""

    def _r(self, fac):
        return next(x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("F21 "))

    def test_reference_rejects_zero_and_duplicate_matching_transfers(self):
        r = self._r(M.Reference())
        self.assertTrue(r["pass"], r)
        for name in ("two_matching", "zero_matching", "approval_for_a_transfer"):
            self.assertIs(r["detail"][name]["verify"].get("isValid"), False, name)
            self.assertFalse(r["detail"][name]["settle"].get("success"), name)

    def test_duplicate_matching_transfers_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["accept_multiple_transfers"](), M.vectors())), {"F21"})

    def test_zero_matching_transfers_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["accept_zero_transfers"](), M.vectors())), {"F21"})

    def test_an_approval_taken_for_a_transfer_is_caught(self):
        said = H.check_safety(M.FAULTS["accept_approval_as_transfer"](), M.vectors())
        self.assertEqual(fails(said), {"F21"})
        cases = next(x for x in said if x["check"].startswith("F21 "))["detail"]
        self.assertEqual({k for k, x in cases.items() if x["verify"]["isValid"]}, {"control", "approval_for_a_transfer"})


class F22(unittest.TestCase):
    """F22: SVM exact 2.1 fee-payer isolation and signer-set integrity."""

    def _r(self, fac):
        return next(x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("F22 "))

    def test_reference_rejects_fee_payer_accounts_authority_and_extra_signer(self):
        r = self._r(M.Reference())
        self.assertTrue(r["pass"], r)
        for name in ("fee_payer_in_accounts", "fee_payer_as_authority", "extra_required_signer"):
            self.assertIs(r["detail"][name]["verify"].get("isValid"), False, name)
            self.assertFalse(r["detail"][name]["settle"].get("success"), name)

    def test_fee_payer_isolation_fault_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["ignore_fee_payer_isolation"](), M.vectors())), {"F22"})

    def test_extra_signer_fault_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["allow_extra_signers"](), M.vectors())), {"F22"})


class F23(unittest.TestCase):
    """F23: EVM exact ERC-7710 structural validation and unknown assetTransferMethod rejection."""

    def _r(self, fac):
        return next(x for x in H.check_safety(fac, M.vectors()) if x["check"].startswith("F23 "))

    def test_reference_accepts_complete_erc7710_and_rejects_malformed_and_unknown(self):
        r = self._r(M.Reference())
        self.assertTrue(r["pass"], r)
        self.assertTrue(r["detail"]["control"]["verify"]["isValid"])
        self.assertTrue(r["detail"]["control"]["settle"]["success"])
        for name in ("missing_delegation_manager", "missing_permission_context", "missing_delegator",
                     "unknown_asset_transfer_method"):
            self.assertIs(r["detail"][name]["verify"].get("isValid"), False, name)
            self.assertFalse(r["detail"][name]["settle"].get("success"), name)

    def test_ignore_transfer_method_fault_caught(self):
        self.assertEqual(fails(H.check_safety(M.FAULTS["ignore_transfer_method"](), M.vectors())), {"F23"})

    def test_unknown_asset_transfer_method_is_not_settled(self):
        fac = M.Reference()
        r = self._r(fac)
        self.assertEqual(r["detail"]["unknown_asset_transfer_method"]["verify"].get("invalidReason"),
                         "unsupported_scheme")


class Extensions(unittest.TestCase):
    """XC-75. One normative check per extension, offline. No facilitator and no mainnet id."""

    REQUIRED = {
        "eip2612GasSponsoring", "erc20ApprovalGasSponsoring", "offer-and-receipt",
        "builder-code", "http-message-signatures", "auth-hints",
    }

    def test_each_extension_has_anchor_control_and_faulty(self):
        from x402conf import extensions as X
        self.assertEqual(set(X.EXTENSIONS), self.REQUIRED)
        for name, entry in X.EXTENSIONS.items():
            with self.subTest(extension=name):
                self.assertEqual(entry["profile"], "normative")
                self.assertTrue(entry["basis"])
                self.assertTrue(X.anchor_holds(entry["anchor"]), name)
                self.assertTrue(entry["control"](), name)
                self.assertTrue(entry["faulty"](), name)

    def test_receipt_vectors_independent(self):
        """The offer and receipt digests come from the fixture, not from this package's signer."""
        from x402conf import eip712
        from x402conf import extensions as X
        doc = X.vectors()
        self.assertIn("outside x402conf.eip712", doc["derived_by"])
        self.assertNotIn("sign_digest", doc["derived_by"])
        for kind, digest_of in (("offer", X.offer_digest), ("receipt", X.receipt_digest)):
            row = doc[kind]
            payload = row["payload"]
            got = digest_of(payload)
            self.assertEqual(got.hex(), row["digest"][2:], kind)
            with open(X.__file__, encoding="utf-8") as src:
                self.assertNotIn(row["digest"][2:], src.read(), kind)
            recovered = eip712.recover(bytes.fromhex(row["digest"][2:]), row["signature"])
            self.assertEqual(recovered, row["signer"], kind)
            forged = dict(payload)
            forged["amount" if kind == "offer" else "issuedAt"] = "1" if kind == "offer" else 1
            self.assertNotEqual(digest_of(forged).hex(), row["digest"][2:], kind)
        offer = doc["offer"]
        self.assertEqual(X.check_offer({"payload": offer["payload"], "signature": offer["signature"]}), [])
        self.assertEqual(offer["payload"]["payTo"], offer["signer"])
        self.assertEqual(offer["payload"]["network"], "eip155:84532")
        receipt = doc["receipt"]
        self.assertEqual(
            X.check_receipt({"payload": receipt["payload"], "signature": receipt["signature"]}, {receipt["signer"]}),
            [])
        self.assertEqual(receipt["payload"]["network"], "eip155:84532")
        self.assertNotEqual(receipt["payload"]["payer"].lower(), receipt["signer"].lower())
        self.assertTrue(X.anchor_holds({
            "spec_file": "specs/extensions/extension-offer-and-receipt.md",
            "upstream_commit": X.SNAPSHOT,
            "line_start": 371,
            "line_end": 371,
            "quoted_text_sha256": "ce6b6e0c403b119770434cfb7d8947f9537087d25ebbb54a360499ababf82bed",
        }))


class R24HelpCount(unittest.TestCase):
    """XC-130-AC02. The --malformed-header help names the length of the list the Python R24 sends."""

    def test_resource_help_names_the_value_count(self):
        from x402conf import external
        sub = next(a for a in cli.parser()._actions if isinstance(a, __import__("argparse")._SubParsersAction))
        text = sub.choices["resource"].format_help()
        self.assertIn(f"({len(external.MALFORMED_HEADERS)} values)", " ".join(text.split()))
        self.assertNotIn("(five)", text)


# XC-128: the same body the TypeScript test serves (ts/test/resource.test.ts P1_EVIDENCE_BODY), so both CLIs report one shape.
P1_EVIDENCE_BODY = json.dumps({"error": "this route does not charge at this time", "detail": "x" * 560},
                              separators=(",", ":"))


class P1Evidence(unittest.TestCase):
    """XC-128-AC02 (and AC03 for Python). P1 on a non-402 answer records content_type, payment_required_header,
    x402_body and the body's first 512 bytes beside http; on a 402 the detail stays {"http": 402}; one GET either way."""

    def _serve(self):
        import http.server
        import threading
        hits = []

        class Fake(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                hits.append(self.path)
                if self.path == "/paid402":
                    import base64
                    pr = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": [
                        {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                         "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "amount": "1000",
                         "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}}]}
                    body = b"{}"
                    self.send_response(402)
                    self.send_header("content-type", "application/json")
                    self.send_header("payment-required", base64.b64encode(json.dumps(pr).encode()).decode())
                else:
                    body = P1_EVIDENCE_BODY.encode()
                    self.send_response(409)
                    self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}", hits

    def test_non_402_records_the_five_fields(self):
        base, hits = self._serve()
        p1 = H.check_402(H.fetch_402(base + "/gone"))[0]
        self.assertFalse(p1["pass"])
        # "holds" (XC-128-AC02): the five fields, whatever else XC-129 adds beside them (its not-a-paid-route warning)
        five = ("http", "content_type", "payment_required_header", "x402_body", "body_excerpt")
        self.assertEqual({k: p1["detail"].get(k) for k in five},
                         {"http": 409, "content_type": "application/json", "payment_required_header": False,
                          "x402_body": False, "body_excerpt": P1_EVIDENCE_BODY.encode()[:512].decode("utf-8", "replace")})
        self.assertEqual(hits, ["/gone"])

    def test_x402_body_needs_x402version_with_accepts_or_error(self):
        def d(body, headers=None):
            return H.check_402({"status": 409, "headers": headers or {}, "body": body})[0]["detail"]
        self.assertTrue(d(json.dumps({"x402Version": 2, "accepts": []}).encode())["x402_body"])
        self.assertTrue(d(json.dumps({"x402Version": 1, "error": "X-PAYMENT header is required"}).encode())["x402_body"])
        self.assertFalse(d(json.dumps({"error": "not found"}).encode())["x402_body"])
        self.assertFalse(d(json.dumps({"accepts": []}).encode())["x402_body"])
        self.assertFalse(d(b"<html>moved</html>")["x402_body"])
        self.assertTrue(d(b"", {"payment-required": "e30="})["payment_required_header"])
        self.assertIsNone(d(b"")["content_type"])

    def test_402_detail_unchanged_and_one_request(self):
        base, hits = self._serve()
        p1 = H.check_402(H.fetch_402(base + "/paid402"))[0]
        self.assertEqual(p1["detail"], {"http": 402})
        self.assertTrue(p1["pass"])
        self.assertEqual(hits, ["/paid402"])


# XC-129: the same routes as ts/test/resource.test.ts p1Server().
P1_NA_BODY = json.dumps({"error": "this route does not charge at this time"})


class S0OnPass(unittest.TestCase):
    """XC-132-AC01. x402conf live against a loopback /supported that answers 200 with a JSON object writes S0, pass
    true, with the status and the body type, in the results it prints (not only on a failure)."""

    def test_s0_written_on_a_pass(self):
        import http.server
        import threading
        body = json.dumps({"kinds": [{"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}],
                           "extensions": [], "signers": {}}).encode()

        class Supported(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200 if self.path == "/supported" else 404)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Supported)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["live", base])
        self.assertEqual(rc, 0)
        checks = json.loads(out.getvalue())["results"][0]["checks"]
        s0 = [c for c in checks if c["check"].split()[0] == "S0"]
        self.assertEqual(len(s0), 1, [c["check"] for c in checks])
        self.assertIs(s0[0]["pass"], True)
        self.assertEqual(s0[0]["detail"], {"http": 200, "body_type": "dict"})
        self.assertEqual(checks[0]["check"], H.S0, "S0 comes first, before S1-S4")

class PacingRecordsStatus(unittest.TestCase):
    """XC-134-AC01. Every pacing.requests entry of a Python resource run against loopback records what came back:
    the HTTP status, or the error when there was no answer."""

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["resource", *args])
        return rc, json.loads(out.getvalue())

    def test_every_request_of_a_resource_run_has_its_status(self):
        base = _p1_routes(self)
        rc, doc = self.run_cli(f"{base}/pr409", f"{base}/free200", f"{base}/broken500", f"{base}/missing404")
        reqs = doc["pacing"]["requests"]
        self.assertEqual(doc["pacing"]["sent"], len(reqs))
        self.assertEqual(len(reqs), 4)
        self.assertEqual([r["status"] for r in reqs], [409, 200, 500, 404])
        self.assertTrue(all("error" not in r for r in reqs), reqs)

    def test_the_malformed_header_and_well_known_requests_have_theirs(self):
        import base64
        import http.server
        import threading
        pr = base64.b64encode(json.dumps({"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"},
                                          "accepts": []}).encode()).decode()

        class Route(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                sig = self.headers.get("PAYMENT-SIGNATURE")
                status = 404 if self.path.startswith("/.well-known") else 402 if sig is None else 400
                raw = b'{"error": "x"}'
                self.send_response(status)
                self.send_header("content-type", "application/json")
                if status == 402:
                    self.send_header("payment-required", pr)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Route)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        rc, doc = self.run_cli(f"http://127.0.0.1:{srv.server_address[1]}/paid", "--well-known", "--malformed-header")
        reqs = doc["pacing"]["requests"]
        self.assertEqual(len(reqs), 2 + len(external.MALFORMED_HEADERS), reqs)
        self.assertEqual(reqs[0]["status"], 402)
        self.assertEqual(reqs[1]["status"], 404)
        self.assertEqual({r["status"] for r in reqs[2:]}, {400})

    def test_a_request_with_no_answer_records_the_error(self):
        # no program is handed port 1 by chance; a port that is bound and not listening is silent on macOS, not refused
        rc, doc = self.run_cli("http://127.0.0.1:1/paid")
        reqs = doc["pacing"]["requests"]
        self.assertEqual(len(reqs), 1)
        self.assertNotIn("status", reqs[0])
        self.assertIsInstance(reqs[0]["error"], str)
        self.assertRegex(reqs[0]["error"], r"(?i)refused")
        self.assertLessEqual(len(reqs[0]["error"]), 200)

    def test_every_entry_has_a_status_or_an_error(self):
        base = _p1_routes(self)
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.addCleanup(s.close)   # as above
        dead = s.getsockname()[1]
        rc, doc = self.run_cli(f"{base}/pr409", f"http://127.0.0.1:{dead}/paid", f"{base}/broken500")
        for r in doc["pacing"]["requests"]:
            self.assertTrue(isinstance(r.get("status"), int) or isinstance(r.get("error"), str), r)


def _p1_routes(test):
    import base64
    import http.server
    import threading
    pr = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": [
        {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
         "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "amount": "1000", "maxTimeoutSeconds": 60,
         "extra": {"name": "USDC", "version": "2"}}]}
    v1 = {"x402Version": 1, "accepts": [dict(pr["accepts"][0], network="base-sepolia", maxAmountRequired="1000")]}
    routes = {"/gone409": (409, P1_NA_BODY, {}), "/missing404": (404, json.dumps({"error": "not found"}), {}),
              "/free200": (200, json.dumps({"content": "served without payment"}), {}),
              "/broken500": (500, json.dumps({"error": "internal"}), {}),
              "/pr409": (409, P1_NA_BODY, {"payment-required": base64.b64encode(json.dumps(pr).encode()).decode()}),
              "/v1body200": (200, json.dumps(v1), {}),
              "/x402body409": (409, json.dumps({"x402Version": 2, "accepts": pr["accepts"]}), {})}

    class Fake(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            status, body, headers = routes.get(self.path, (418, "{}", {}))
            raw = body.encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return f"http://127.0.0.1:{srv.server_address[1]}"


class P1NotAPaidRoute(unittest.TestCase):
    """XC-129-AC01. A 409 with a JSON error body and no x402 data, and a 404: P1 not_applicable with the warning, the
    report's summary.failed 0, and the resource command's --fail-on-error exit 0."""

    def test_409_and_404_are_not_a_paid_route(self):
        base = _p1_routes(self)
        for route in ("/gone409", "/missing404"):
            run = H.run_resource(base + route)
            p1 = run["checks"][0]
            self.assertEqual((p1["status"], p1["severity"], p1["detail"]["warning"]),
                             ("not_applicable", "warning", "not a paid route at this time"), route)
            rep = cli.make_report("resource-402", run["target"], run["checks"])
            self.assertEqual((rep["summary"]["failed"], rep["summary"].get("not_applicable")), (0, ["P1"]), route)
            self.assertFalse(cli.failed_errors([run]), route)

    def test_the_cli_exits_0_with_fail_on_error(self):
        base = _p1_routes(self)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["resource", base + "/gone409", "--fail-on-error"])
        # XC-461: P1 is not applicable there and nothing else ran: no failure, and nothing was graded, which ends with 2
        # (it was 0 until 2.2.0); the report is written all the same
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["results"][0]["checks"][0]["status"], "not_applicable")


class P1StillFails(unittest.TestCase):
    """XC-129-AC02. A 200 with content, a 500, a 409 with PAYMENT-REQUIRED, a 200 with a V1 body with accepts, and a
    409 with an x402 body stay P1 errors."""

    def test_redirects_graded_from_the_answer(self):
        # urllib follows redirects, so a loopback route cannot show a 3xx to the check; check_402 grades the answer
        na = H.check_402({"status": 301, "headers": {"location": "/elsewhere"}, "body": b""})[0]
        self.assertEqual((na["status"], na["severity"]), ("not_applicable", "warning"))
        import base64
        hdr = base64.b64encode(json.dumps({"x402Version": 2, "accepts": []}).encode()).decode()
        err = H.check_402({"status": 301, "headers": {"payment-required": hdr}, "body": b""})[0]
        self.assertEqual((err.get("status", "fail"), err["severity"]), ("fail", "error"))
        for status in (299, 600):
            e = H.check_402({"status": status, "headers": {}, "body": b""})[0]
            self.assertEqual((e.get("status", "fail"), e["severity"]), ("fail", "error"), status)

    def test_each_stays_a_p1_error(self):
        base = _p1_routes(self)
        for route in ("/free200", "/broken500", "/pr409", "/v1body200", "/x402body409"):
            run = H.run_resource(base + route)
            p1 = run["checks"][0]
            self.assertEqual((p1.get("status", "fail"), p1["severity"], p1["pass"]), ("fail", "error", False), route)
            rep = cli.make_report("resource-402", run["target"], run["checks"])
            self.assertEqual(rep["summary"]["failed_ids"], ["P1"], route)
            self.assertTrue(cli.failed_errors([run]), route)


def ci_concurrency(text):
    """The top-level `concurrency:` block of a workflow file, as {key: value} with whitespace collapsed (XC-159). Read
    as text, so the check needs no YAML library."""
    out, inside = {}, False
    for line in text.splitlines():
        if line.startswith("concurrency:"):
            inside = True
            continue
        if inside:
            if not line.startswith((" ", "\t")) or not line.strip():
                break
            if line.strip().startswith("#"):
                continue
            key, _, value = line.strip().partition(":")
            out[key.strip()] = " ".join(value.split())
    return out


# A push to main gets a group of its own commit, so neither a running nor a pending run on main is ever cancelled by the
# next merge; a pull request keeps one group per PR and its new push still cancels its old run (XC-159).
CI_GROUP = "ci-${{ github.event_name == 'pull_request' && github.ref || github.sha }}"
CI_CANCEL = "${{ github.event_name == 'pull_request' }}"


def ci_concurrency_problems(text):
    c = ci_concurrency(text)
    problems = []
    if c.get("group") != CI_GROUP:
        problems.append(f"group is {c.get('group')!r}, not {CI_GROUP!r}: a push to main must get its own commit's group")
    if c.get("cancel-in-progress") != CI_CANCEL:
        problems.append(f"cancel-in-progress is {c.get('cancel-in-progress')!r}, not {CI_CANCEL!r}")
    return problems


class CIConcurrency(unittest.TestCase):
    """XC-159: a run on main is never cancelled by the next merge."""

    def test_ci_main_run_is_never_cancelled_by_the_next_merge(self):
        path = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "ci.yml")
        with open(path) as f:
            self.assertEqual(ci_concurrency_problems(f.read()), [])

    def test_ci_concurrency_check_refuses_each_planted_block(self):
        good = f"name: ci\nconcurrency:\n  group: {CI_GROUP}\n  cancel-in-progress: {CI_CANCEL}\njobs:\n"
        self.assertEqual(ci_concurrency_problems(good), [])
        planted = {
            # main's block before XC-159: every merge cancels main's run in flight
            "cancel true": "concurrency:\n  group: ci-${{ github.ref }}\n  cancel-in-progress: true\njobs:\n",
            # not cancelling the running one is not enough: a newer run in the same group still cancels a pending one
            "one group for main, cancel false": "concurrency:\n  group: ci-${{ github.ref }}\n  cancel-in-progress: false\n",
            # the per-commit group with cancel left on
            "per-commit group, cancel true": f"concurrency:\n  group: {CI_GROUP}\n  cancel-in-progress: true\n",
            # no concurrency block at all
            "no block": "name: ci\njobs:\n  lint:\n    runs-on: ubuntu-latest\n",
        }
        for name, text in planted.items():
            with self.subTest(name):
                self.assertNotEqual(ci_concurrency_problems(text), [], name)



def _p4(accepts: list) -> dict:
    """P4's result for a V2 402 whose PAYMENT-REQUIRED header carries these accepts[] entries."""
    import base64
    pr = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": accepts}
    hdr = base64.b64encode(json.dumps(pr).encode()).decode()
    checks = H.check_402({"status": 402, "headers": {"payment-required": hdr}, "body": b""})
    return [c for c in checks if c["check"].startswith("P4 ")][0]


def _entry(network: str, asset: str, amount: str, scheme: str = "exact") -> dict:
    # an address of the network's own kind: an XRPL one on EVM would get P4's warning of XC-417 as well
    evm = network.startswith("eip155:")
    pay_to = "0x789Df09f16803E86c01b6DF944eDB852504a1510" if evm else "rN7n3473SaZBCG4dFL83w7a1RXtXtbk2D9"
    return {"scheme": scheme, "network": network, "asset": asset, "payTo": pay_to, "amount": amount, "maxTimeoutSeconds": 600}


XRPL_IOU_HEX = "524C555344000000000000000000000000000000"  # scheme_exact_xrpl.md L130 and L173


class P4UndocumentedNetwork(unittest.TestCase):
    """XC-135-AC01. A decimal amount on a network the pinned snapshot has no scheme document for passes P4 with a
    warning naming that network; a decimal amount on eip155 still fails."""

    def test_decimal_on_an_undocumented_network_is_a_warning(self):
        r = _p4([_entry("stellar:pubnet", "USDC", "0.5")])
        self.assertTrue(r["pass"], r)
        self.assertEqual(r["detail"]["problems"], [])
        [w] = r["detail"]["warnings"]
        self.assertEqual((w["index"], w["network"], w["severity"]), (0, "stellar:pubnet", "warning"))
        self.assertIn("stellar:pubnet", w["warning"])
        self.assertIn("no scheme document", w["warning"])

    def test_decimal_on_eip155_still_fails(self):
        r = _p4([_entry("eip155:84532", "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "0.01")])
        self.assertFalse(r["pass"], r)
        self.assertNotIn("warnings", r["detail"])
        self.assertIn("atomic units", r["detail"]["problems"][0]["problems"][0])

    def test_only_the_decimal_is_excused(self):
        # a decimal is the network's possible format; text, a sign or a zero decimal is not an amount on any network
        for amt in ("abc", "-1", "0.0", "1."):
            r = _p4([_entry("stellar:pubnet", "USDC", amt)])
            self.assertFalse(r["pass"], amt)
            self.assertNotIn("warnings", r["detail"], amt)


class P4ZeroAmount(unittest.TestCase):
    """An integer string with the value zero is in atomic units, and V2 5.1.2 of the pinned spec does not say whether
    zero is allowed: P4 passes it with a warning naming the network. An amount that is missing, null, negative, not an
    integer or not a string still fails, and so does zero under the XRPL exact scheme. V1's maxAmountRequired is graded
    the same way."""

    EVM = {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
           "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "maxTimeoutSeconds": 60,
           "extra": {"name": "USDC", "version": "2", "freeTrial": True}}
    SVM = {"scheme": "exact", "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "maxTimeoutSeconds": 60,
           "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", "payTo": "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin",
           "extra": {"feePayer": "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin", "freeTrial": True}}

    def test_zero_passes_with_a_warning_beside_priced_offers(self):
        for entry in (self.EVM, self.SVM, _entry("stellar:pubnet", "USDC", "0")):
            for zero in ("0", "000"):
                accepts = [dict(entry, amount="10000"), dict(entry, amount=zero)]
                r = _p4(accepts)
                self.assertTrue(r["pass"], r)
                self.assertEqual(r["detail"]["problems"], [])
                [w] = r["detail"]["warnings"]
                self.assertEqual((w["index"], w["network"], w["severity"]), (1, entry["network"], "warning"))
                self.assertIn("value zero", w["warning"])
                self.assertIn("does not say whether an amount of zero is allowed", w["warning"])

    def test_every_other_bad_amount_still_fails(self):
        missing = {k: v for k, v in self.EVM.items()}
        self.assertFalse(_p4([missing])["pass"])
        for amt in (None, "-0", "-1", "+0", "0.0", "0.01", "1e3", "", " 0", "0\n", 0, 0.0, False, [0], {"v": "0"}):
            for entry in (self.EVM, self.SVM):
                r = _p4([dict(entry, amount=amt)])
                self.assertFalse(r["pass"], (entry["network"], amt))
                self.assertNotIn("warnings", r["detail"], (entry["network"], amt))

    def test_zero_under_the_xrpl_exact_scheme_still_fails(self):
        for asset in ("XRP", "USD"):
            r = _p4([_entry("xrpl:0", asset, "0")])
            self.assertFalse(r["pass"], asset)
            self.assertNotIn("warnings", r["detail"], asset)

    def test_a_v1_zero_is_a_warning_too_and_a_v1_decimal_still_fails(self):
        body = {"x402Version": 1, "error": "X-PAYMENT header is required", "accepts": [
            {"scheme": "exact", "network": "base-sepolia", "maxAmountRequired": "0", "asset": "0xabc", "payTo": "0xdef",
             "resource": "https://api.example/x", "description": "d", "maxTimeoutSeconds": 60,
             "extra": {"name": "USDC", "version": "2"}}]}
        def p4():
            checks = H.check_402({"status": 402, "headers": {}, "body": json.dumps(body).encode()})
            return [c for c in checks if c["check"].startswith("P4 ")][0]
        r = p4()
        self.assertTrue(r["pass"], r)
        [w] = r["detail"]["warnings"]
        self.assertEqual((w["index"], w["severity"]), (0, "warning"))
        self.assertTrue(w["warning"].startswith("maxAmountRequired '0' is a string of atomic units with the value zero"))
        for amt in ("0.0", "-1", None, 0):
            body["accepts"][0]["maxAmountRequired"] = amt
            r = p4()
            self.assertFalse(r["pass"], amt)
            self.assertNotIn("warnings", r["detail"], amt)

    def test_a_network_that_is_not_caip2_still_fails_p4_beside_the_zero_warning(self):
        r = _p4([dict(self.EVM, network="base-sepolia", amount="0")])
        self.assertFalse(r["pass"], r)
        self.assertEqual(r["detail"]["problems"][0]["problems"], ["network is not CAIP-2"])
        self.assertEqual(len(r["detail"]["warnings"]), 1)

    def test_the_failure_text_no_longer_says_greater_than_0(self):
        r = _p4([dict(self.EVM, amount="0.01")])
        self.assertEqual(r["detail"]["problems"][0]["problems"],
                         ["amount must be a string of atomic units (an integer with no sign, decimal point or exponent)"])


class P4XrplPasses(unittest.TestCase):
    """XC-143-AC01. The Python P4 passes exact entries on xrpl:0 and xrpl:1: XRP with integer drops, and an issued
    currency ("USD" and a 40-hex code) with "0.01" and "10.5"."""

    def test_each_passes_without_a_warning(self):
        for net in ("xrpl:0", "xrpl:1"):
            cases = [("XRP", "1000000")] + [(cur, amt) for cur in ("USD", XRPL_IOU_HEX) for amt in ("0.01", "10.5")]
            for asset, amt in cases:
                r = _p4([_entry(net, asset, amt)])
                self.assertTrue(r["pass"], (net, asset, amt, r))
                self.assertNotIn("warnings", r["detail"], (net, asset, amt))


class P4XrplStillFails(unittest.TestCase):
    """XC-143-AC02. The Python P4 still fails XRP with "0.5", an issued currency with "0", "0.0", "-1", "+1", " 1",
    "1." or "abc", and an eip155:84532 entry with "0.01"; an issued currency with "1e-2" passes with a warning line
    naming the network."""

    def test_each_fails(self):
        cases = [("xrpl:0", "XRP", "0.5")] + [("xrpl:0", "USD", a) for a in ("0", "0.0", "-1", "+1", " 1", "1.", "abc")]
        cases += [("eip155:84532", "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "0.01")]
        for net, asset, amt in cases:
            r = _p4([_entry(net, asset, amt)])
            self.assertFalse(r["pass"], (net, asset, amt))
            self.assertNotIn("warnings", r["detail"], (net, asset, amt))

    def test_exponent_is_a_warning_naming_the_network(self):
        r = _p4([_entry("xrpl:1", "USD", "1e-2")])
        self.assertTrue(r["pass"], r)
        [w] = r["detail"]["warnings"]
        self.assertEqual((w["network"], w["severity"]), ("xrpl:1", "warning"))
        self.assertIn("xrpl:1", w["warning"])
        self.assertIn("exponent", w["warning"])

    def test_xrpl_is_documented_so_xc135_does_not_apply(self):
        # a decimal on xrpl with an asset that is neither XRP nor a currency code is graded by V2's general rule
        r = _p4([_entry("xrpl:0", "not-a-currency", "0.5")])
        self.assertFalse(r["pass"], r)
        self.assertNotIn("warnings", r["detail"])
POST_BODY = b'{"jsonrpc": "2.0", "id": 1, "method": "tts.synthesize", "params": {"text": "hello"}}'


def _post_only_route(test):
    """A route paid on POST only (XC-145): a POST with a JSON object body answers 402 with an exact offer, a POST
    without one 400, a GET 200 with an info body. Every request is recorded as (method, whether it had a JSON body)."""
    import base64
    import http.server
    import threading
    seen = []
    pr = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/rpc"}, "accepts": [
        {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
         "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "amount": "1000",
         "maxTimeoutSeconds": 60, "extra": {"name": "USDC", "version": "2"}}]}

    class Fake(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _answer(self, status, body, headers=()):
            self.send_response(status)
            self.send_header("content-type", "application/json")
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append(("GET", False))
            self._answer(200, b'{"jsonrpc": "2.0", "info": "POST a JSON-RPC request to this endpoint"}')

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("content-length") or 0))
            try:
                ok = isinstance(json.loads(raw), dict)
            except ValueError:
                ok = False
            seen.append(("POST", ok))
            if not ok:
                return self._answer(400, b'{"error": "a JSON object body is required"}')
            self._answer(402, b"{}", [("payment-required", base64.b64encode(json.dumps(pr).encode()).decode())])

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return f"http://127.0.0.1:{srv.server_address[1]}/rpc", seen


class ResourcePost(unittest.TestCase):
    """XC-145-AC03. x402conf resource --method POST --body FILE sends one POST with the body, passes P1-P7, each P
    result and the pacing record name POST, and the body is not written to the output. GET stays the default."""

    def _body_file(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "wb") as f:
            f.write(POST_BODY)
        self.addCleanup(os.remove, path)
        return path

    def _run(self, argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_one_post_with_the_body_passes_p1_to_p7(self):
        url, seen = _post_only_route(self)
        code, out, _ = self._run(["resource", url, "--method", "POST", "--body", self._body_file(), "--fail-on-error"])
        self.assertEqual(code, 0, out)
        self.assertEqual(seen, [("POST", True)])
        doc = json.loads(out)
        self.assertEqual(doc["mode"], "resource-unpaid")
        checks = doc["results"][0]["checks"]
        ids = sorted(c["check"].split()[0] for c in checks)
        self.assertEqual(ids, ["P1", "P11", "P12", "P14", "P15", "P2", "P3", "P4", "P5", "P6", "P7"])
        self.assertEqual([c["check"].split()[0] for c in checks if not c["pass"]], [])
        for c in checks:
            self.assertEqual(c["detail"]["method"], "POST", c["check"])
        self.assertEqual([(r["method"], r["url"]) for r in doc["pacing"]["requests"]], [("POST", url)])
        self.assertNotIn("tts.synthesize", out)

    def test_get_stays_the_default(self):
        url, seen = _post_only_route(self)
        code, out, _ = self._run(["resource", url])
        self.assertEqual(code, 0)
        self.assertEqual(seen, [("GET", False)])
        doc = json.loads(out)
        self.assertEqual(doc["mode"], "resource-GET-only")
        p1 = doc["results"][0]["checks"][0]
        self.assertEqual((p1["check"].split()[0], p1["pass"], p1["detail"]["http"]), ("P1", False, 200))
        self.assertNotIn("method", p1["detail"])
        self.assertEqual([r["method"] for r in doc["pacing"]["requests"]], ["GET"])

    def test_a_body_without_a_method_that_takes_one_is_a_usage_error(self):
        url, seen = _post_only_route(self)
        body = self._body_file()
        for argv in (["resource", url, "--body", body], ["resource", url, "--method", "HEAD", "--body", body],
                     ["resource", url, "--method", "POST", "--malformed-header"],
                     ["resource", url, "--method", "PO ST"]):
            code, _, err = self._run(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("x402conf resource:", err, argv)
        self.assertEqual(seen, [])
        with self.assertRaises(H.UsageError):
            H.fetch_402(url, method="GET", body=POST_BODY)
        self.assertEqual(seen, [])

    def test_a_post_off_loopback_needs_operator_permission(self):
        # 192.0.2.1 is TEST-NET-1 (RFC 5737). A fake opener stands in for the network for the whole test, so even a
        # build without the check sends nothing; it records what would have gone out.
        import urllib.error
        from unittest import mock

        from x402conf import pacing as PG
        sent = []

        def fake(req, *a, **kw):
            sent.append((req.get_method(), req.full_url, req.data))
            raise urllib.error.URLError("not sent in a test")
        body = self._body_file()
        far = "http://192.0.2.1/rpc"
        with mock.patch.object(PG, "urlopen_no_redirect", fake):
            code, out, err = self._run(["resource", far, "--method", "POST", "--body", body])
            self.assertEqual((code, out, sent), (2, "", []))
            self.assertIn("needs --operator-permission", err)
            # a DNS name that only starts with "127." is not loopback (it resolves wherever its owner points it)
            code, out, err = self._run(["resource", "http://127.evil.example/rpc", "--method", "POST", "--body", body])
            self.assertEqual((code, out, sent), (2, "", []))
            self.assertIn("needs --operator-permission", err)
            code, out, _ = self._run(["resource", far, "--method", "POST", "--body", body,
                                      "--operator-permission", "https://example.org/consent/1"])
        self.assertEqual(code, 2)   # nothing answered (XC-431)
        self.assertEqual(sent, [("POST", far, POST_BODY)])
        doc = json.loads(out)
        self.assertEqual((doc["method"], doc["operator_permission"]), ("POST", "https://example.org/consent/1"))
        self.assertEqual([r["method"] for r in doc["pacing"]["requests"]], ["POST"])

    def test_the_library_sends_a_post_off_loopback_only_with_operator_permission(self):
        # The same gate in the library: fetch_402 and run_resource refuse before the opener is called, so a recording
        # opener sees nothing; with the permission it sees the one POST.
        import urllib.error
        sent = []

        def fake(req, *a, **kw):
            sent.append((req.get_method(), req.full_url, req.data))
            raise urllib.error.URLError("not sent in a test")
        far = "http://192.0.2.1/rpc"
        for url, perm in ((far, None), (far, "  "), ("http://127.evil.example/rpc", None)):
            with self.assertRaisesRegex(H.UsageError, "POST request goes to a host off loopback only with"):
                H.fetch_402(url, method="POST", body=POST_BODY, opener=fake, operator_permission=perm)
            with self.assertRaisesRegex(H.UsageError, "POST request goes to a host off loopback only with"):
                H.run_resource(url, method="POST", body=POST_BODY, opener=fake, operator_permission=perm)
        self.assertEqual(sent, [])
        H.run_resource(far, method="POST", body=POST_BODY, opener=fake,
                       operator_permission="https://example.org/consent/1")
        self.assertEqual(sent, [("POST", far, POST_BODY)])


class CapSkipEntry(unittest.TestCase):
    """XC-224: a request the cap refuses is a check entry with status not_run and reason request cap."""

    def test_refused_requests_are_not_run_entries_with_reason_request_cap(self):
        srv, base = cli._demo_server(None)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["resource", base + "/paid", "--well-known", "--unpaid-head", "--malformed-header",
                           "--max-requests", "1"])
        self.assertEqual(rc, 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["pacing"]["sent"], 1)
        checks = doc["results"][0]["checks"]
        got = {c["check"].split()[0]: c for c in checks}
        for cid in ("P10", "R16a", "R24"):
            self.assertIn(cid, got)
            self.assertEqual(got[cid].get("status"), "not_run", cid)
            self.assertEqual(got[cid]["detail"].get("reason"), "request cap", cid)


if __name__ == "__main__":
    unittest.main()


class LoopbackTable(unittest.TestCase):
    """XC-157: tests/loopback_cases.json is one table for both languages; ts/test/signer.test.ts checks the TS column."""

    def test_python_columns(self):
        from x402conf.pacing import is_loopback
        with open(os.path.join(os.path.dirname(__file__), "loopback_cases.json"), encoding="utf-8") as f:
            cases = json.load(f)["cases"]
        self.assertGreaterEqual(len(cases), 15)
        for c in cases:
            if c["py_pacing"] is not None:
                self.assertEqual(is_loopback(c["url"]), c["py_pacing"], c["url"])
            self.assertEqual(cli._loopback(c["url"]), c["py_cli"], c["url"])
        # The two languages agree on every row where neither column is excused by a "why".
        for c in cases:
            if "why" not in c:
                self.assertEqual({c["ts"], c["py_pacing"], c["py_cli"]}, {c["ts"]}, c["url"])


# XC-146: a route's GET and HEAD 402 answers, each with its own bazaar discovery info (None: no extensions).
BAZAAR_QUERY = {"type": "http", "method": "GET", "queryParams": {"city": "Zurich"}}
BAZAAR_BODY = {"type": "http", "method": "POST", "bodyType": "json", "body": {"city": "Zurich"}}


def _bazaar_routes(test: unittest.TestCase, routes: dict[str, tuple[Any, Any]]) -> tuple[str, list[tuple[str, str]]]:
    import base64
    import http.server
    import threading
    hits: list[tuple[str, str]] = []

    def pr(inp: Any) -> str:
        doc: dict[str, Any] = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": [
            {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
             "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "amount": "1000", "maxTimeoutSeconds": 60,
             "extra": {"name": "USDC", "version": "2"}}]}
        if inp is not None:
            doc["extensions"] = {"bazaar": {"info": {"input": inp}, "schema": {"type": "object"}}}
        return base64.b64encode(json.dumps(doc).encode()).decode()

    class Fake(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _answer(self, get: bool) -> None:
            hits.append((self.command, self.path))
            g, h = routes[self.path]
            body = b"{}"
            self.send_response(402)
            self.send_header("content-type", "application/json")
            self.send_header("payment-required", pr(g if get else h))
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            if get:
                self.wfile.write(body)

        def do_GET(self):
            self._answer(True)

        def do_HEAD(self):
            self._answer(False)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return f"http://127.0.0.1:{srv.server_address[1]}", hits


def _r16a(run: Json) -> Json:
    return next(c for c in run["checks"] if c["check"].startswith("R16a "))


class BazaarGetHeadMismatch(unittest.TestCase):
    """XC-146-AC01. A route whose GET 402 bazaar info.input says GET with queryParams and whose HEAD 402 says POST
    with a body: with unpaid_head, R16a's detail carries the mismatch on its own line at warning severity, naming both
    values, R16a still passes, and only the GET and the HEAD are sent. Without unpaid_head nothing changes."""

    def test_the_mismatch_line_names_both_values(self):
        base, hits = _bazaar_routes(self, {"/paid": (BAZAAR_QUERY, BAZAAR_BODY)})
        r16a = _r16a(H.run_resource(base + "/paid", unpaid_head=True))
        self.assertTrue(r16a["pass"], r16a)
        self.assertEqual(r16a["severity"], "error")
        [w] = r16a["detail"]["warnings"]
        self.assertEqual((w["severity"], w["get"], w["head"]),
                         ("warning", {"method": "GET", "shape": "queryParams"}, {"method": "POST", "shape": "body"}))
        self.assertIn("GET says GET with queryParams, HEAD says POST with body", w["warning"])
        self.assertEqual(hits, [("GET", "/paid"), ("HEAD", "/paid")])

    def test_a_method_case_or_a_shape_difference_alone(self):
        get_lower = dict(BAZAAR_QUERY, method="get")
        head_body = {"type": "http", "method": "GET", "body": {"city": "Zurich"}}
        base, _ = _bazaar_routes(self, {"/case": (get_lower, BAZAAR_QUERY), "/shape": (BAZAAR_QUERY, head_body)})
        self.assertNotIn("warnings", _r16a(H.run_resource(base + "/case", unpaid_head=True))["detail"])
        [w] = _r16a(H.run_resource(base + "/shape", unpaid_head=True))["detail"]["warnings"]
        self.assertEqual((w["get"]["shape"], w["head"]["shape"]), ("queryParams", "body"))

    def test_without_unpaid_head_nothing_changes(self):
        base, hits = _bazaar_routes(self, {"/paid": (BAZAAR_QUERY, BAZAAR_BODY)})
        run = H.run_resource(base + "/paid")
        self.assertFalse([c for c in run["checks"] if c["check"].startswith("R16a ")])
        self.assertNotIn("warnings", json.dumps([c["detail"] for c in run["checks"] if c["check"].startswith("P9 ")]))
        self.assertEqual(hits, [("GET", "/paid")])


class BazaarGetHeadAgree(unittest.TestCase):
    """XC-146-AC03. A route whose GET and HEAD info agree, a route with no bazaar info, and a route with info on one
    answer only get no mismatch line, and each sends only its GET and its HEAD."""

    def test_no_line_and_no_extra_request(self):
        base, hits = _bazaar_routes(self, {"/agree": (BAZAAR_BODY, BAZAAR_BODY), "/none": (None, None),
                                           "/get-only": (BAZAAR_QUERY, None)})
        for route in ("/agree", "/none", "/get-only"):
            r16a = _r16a(H.run_resource(base + route, unpaid_head=True))
            self.assertTrue(r16a["pass"], (route, r16a))
            self.assertNotIn("warnings", r16a["detail"], route)
        self.assertEqual(hits, [("GET", "/agree"), ("HEAD", "/agree"), ("GET", "/none"), ("HEAD", "/none"),
                                ("GET", "/get-only"), ("HEAD", "/get-only")])


# a valid EVM exact entry, so every P check but P1's hardening line is quiet
_HSTS_EVM = {**_entry("eip155:84532", "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "1000"),
             "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "extra": {"name": "USDC", "version": "2"}}


def _p1_of_402(url: str | None, headers: dict) -> dict:
    """P1's result for a valid V2 402 answer recorded with these headers (a PAYMENT-REQUIRED header is added) and URL."""
    import base64
    pr = {"x402Version": 2, "resource": {"url": "https://pay.example/paid"},
          "accepts": [_HSTS_EVM]}
    resp = {"status": 402, "headers": {"payment-required": base64.b64encode(json.dumps(pr).encode()).decode(), **headers},
            "body": b""}
    if url is not None:
        resp["url"] = url
    return [c for c in H.check_402(resp) if c["check"].startswith("P1 ")][0]


class HstsWarning(unittest.TestCase):
    """XC-147-AC01: a recorded https 402 answer without Strict-Transport-Security gets the warning line in P1's detail;
    one with it does not; an http answer gets neither. P1 passes in every case, and nothing extra is sent."""

    HSTS = {"strict-transport-security": "max-age=31536000; includeSubDomains"}

    def test_https_without_hsts_gets_the_warning_line_and_p1_still_passes(self):
        p1 = _p1_of_402("https://pay.example/paid", {})
        self.assertEqual((p1["pass"], p1["severity"]), (True, "error"))
        self.assertIs(p1["detail"]["hsts"], False)
        self.assertEqual(p1["detail"]["warnings"], [{"severity": "warning", "warning": H.HSTS_WARNING}])
        self.assertIn("Strict-Transport-Security", H.HSTS_WARNING)
        # a header present but blank is not HSTS
        self.assertIn("warnings", _p1_of_402("https://pay.example/paid", {"strict-transport-security": "  "})["detail"])

    def test_https_with_hsts_gets_no_warning_line(self):
        p1 = _p1_of_402("HTTPS://pay.example/paid", self.HSTS)
        self.assertEqual(p1["pass"], True)
        self.assertEqual(p1["detail"], {"http": 402, "hsts": True})

    def test_http_and_loopback_get_neither(self):
        for url in ("http://pay.example/paid", "https://127.0.0.1:8443/paid", "https://localhost/paid",
                    "https://[::1]/paid", None):
            for headers in ({}, self.HSTS):
                with self.subTest(url=url, headers=headers):
                    p1 = _p1_of_402(url, headers)
                    self.assertEqual((p1["pass"], p1["detail"]), (True, {"http": 402}))

    def test_fetch_402_records_the_url_and_the_warning_needs_no_extra_request(self):
        # The real path: fetch_402 keeps the URL it asked, check_402 reads the header from that one answer.
        import base64
        import email.message
        import urllib.error
        sent = []
        pr = {"x402Version": 2, "resource": {"url": "https://pay.example/paid"},
              "accepts": [_HSTS_EVM]}

        def fake(req, *a, **kw):
            sent.append((req.get_method(), req.full_url))
            hdrs = email.message.Message()
            hdrs["Payment-Required"] = base64.b64encode(json.dumps(pr).encode()).decode()
            raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", hdrs, io.BytesIO(b""))
        answer = H.fetch_402("https://pay.example/paid", opener=fake)
        self.assertEqual(answer["url"], "https://pay.example/paid")
        checks = H.check_402(answer)
        self.assertEqual(fails(checks), set())
        self.assertEqual(checks[0]["detail"]["warnings"][0]["warning"], H.HSTS_WARNING)
        self.assertEqual(sent, [("GET", "https://pay.example/paid")])


_KEEP_ASSET = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
_KEEP_EVM = {"scheme": "exact", "network": "eip155:84532", "asset": _KEEP_ASSET,
             "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510", "amount": "1000", "maxTimeoutSeconds": 60,
             "extra": {"name": "USDC", "version": "2"}}


class P4KeepsAmount(unittest.TestCase):
    """XC-149-AC01. A failing accepts[] entry's P4 detail keeps its amount (maxAmountRequired in V1) and asset as
    sent, each cut to 64 characters; an entry that passes is not repeated."""

    def test_second_entry_keeps_its_amount_and_asset(self):
        r = _p4([_KEEP_EVM, {**_KEEP_EVM, "amount": "0.5"}])
        self.assertFalse(r["pass"], r)
        probs = r["detail"]["problems"]
        self.assertEqual(len(probs), 1, probs)  # the first entry passes and is not repeated
        p = probs[0]
        self.assertEqual((p["index"], p["network"], p["amount"], p["asset"]), (1, "eip155:84532", "0.5", _KEEP_ASSET))
        self.assertTrue(p["problems"], p)

    def test_v1_keeps_max_amount_required(self):
        e = {k: v for k, v in _KEEP_EVM.items() if k != "amount"}
        e.update({"network": "base-sepolia", "maxAmountRequired": "0.5", "resource": "http://127.0.0.1/paid",
                  "description": "x"})
        body = json.dumps({"x402Version": 1, "accepts": [e]}).encode()
        r = [c for c in H.check_402({"status": 402, "headers": {}, "body": body}) if c["check"].startswith("P4 ")][0]
        self.assertFalse(r["pass"], r)
        p = r["detail"]["problems"][0]
        self.assertEqual((p["index"], p["amount"], p["asset"]), (0, "0.5", _KEEP_ASSET))
        self.assertNotIn("maxAmountRequired", p)

    def test_values_are_cut_to_64_characters(self):
        long_asset = "\U0001F600" * 70  # one code point each, as TypeScript's Array.from counts them
        r = _p4([{**_KEEP_EVM, "amount": "9" * 100 + ".5", "asset": long_asset}])
        p = r["detail"]["problems"][0]
        self.assertEqual(p["amount"], "9" * 64)
        self.assertEqual(p["asset"], "\U0001F600" * 64)

    def test_absent_odd_and_non_object_values(self):
        e = {k: v for k, v in _KEEP_EVM.items() if k != "asset"}
        r = _p4(["x", {**e, "amount": {"value": "0.5"}}])
        a, b = r["detail"]["problems"]
        self.assertEqual((a["index"], a["amount"], a["asset"]), (0, None, None))
        self.assertEqual((b["index"], b["amount"], b["asset"]), (1, '{"value":"0.5"}', None))


def _r24_route(test: unittest.TestCase, fail_on: str | None = None) -> str:
    """A loopback paid route: an unpaid GET gets 402, a malformed PAYMENT-SIGNATURE gets a structured 400, except the
    value named fail_on, which gets a 500. Returns the route's URL."""
    import base64
    import http.server
    import threading
    pr = base64.b64encode(json.dumps({"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"},
                                      "accepts": []}).encode()).decode()
    bad = external.MALFORMED_HEADERS.get(fail_on) if fail_on else None

    class Route(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def do_GET(self) -> None:
            sig = self.headers.get("PAYMENT-SIGNATURE")
            status = 402 if sig is None else 500 if bad is not None and sig == bad else 400
            raw = b'{"error": "malformed payment"}' if status != 500 else b"boom"
            self.send_response(status)
            self.send_header("content-type", "application/json")
            if status == 402:
                self.send_header("payment-required", pr)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Route)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return f"http://127.0.0.1:{srv.server_address[1]}/paid"


def _r24_of(doc: Json) -> dict[str, Any]:
    checks = [c for r in doc["results"] for c in r.get("checks", []) if c["check"].split()[0] == "R24"]
    assert len(checks) == 1, checks
    return checks[0]


class R24BudgetKeepsCases(unittest.TestCase):
    """XC-133-AC01. A resource --malformed-header run cut short by --max-requests keeps the R24 cases it sent, each with
    its status, and records an incomplete R24 that is not graded as a pass."""

    def run_cli(self, *args: str) -> Json:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["resource", *args])
        return json.loads(out.getvalue())

    def test_a_budget_below_the_value_count_keeps_the_cases_sent(self):
        url = _r24_route(self)
        doc = self.run_cli(url, "--malformed-header", "--max-requests", "4")  # one unpaid GET, then three R24 values
        r24 = _r24_of(doc)
        cases = r24["detail"]["cases"]
        self.assertEqual(len(cases), 3, cases)
        self.assertEqual([c["status"] for c in cases], [400, 400, 400])
        self.assertEqual([c["header"] for c in cases], list(external.MALFORMED_HEADERS)[:3])
        self.assertIs(r24["detail"]["incomplete"], True)
        self.assertEqual(r24["detail"]["not_sent"], len(external.MALFORMED_HEADERS) - 3)
        self.assertIs(r24["pass"], False, "an R24 cut short is never graded as a pass")
        self.assertEqual(doc["pacing"]["sent"], 4)

    def test_a_failed_case_sent_before_the_budget_ran_out_is_kept_with_its_status(self):
        url = _r24_route(self, fail_on="base64_not_json")
        r24 = _r24_of(self.run_cli(url, "--malformed-header", "--max-requests", "4"))
        self.assertEqual([c["status"] for c in r24["detail"]["cases"]], [400, 500, 400])
        self.assertIs(r24["detail"]["incomplete"], True)
        self.assertIs(r24["pass"], False)
        self.assertIn("500", r24["detail"]["error"])

    def test_fail_on_error_keeps_its_exit_code_when_r24_is_cut_short_with_nothing_failed(self):
        # The CLI's own demo route: every P check passes there, so the exit code shows R24's effect alone.
        srv, base = cli._demo_server(None)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["resource", base + "/paid", "--malformed-header", "--max-requests", "4", "--fail-on-error"])
        r24 = _r24_of(json.loads(out.getvalue()))
        self.assertIs(r24["detail"]["incomplete"], True)
        self.assertEqual((r24["pass"], r24["severity"]), (False, "warning"))
        self.assertEqual(rc, 0, "an incomplete R24 with no failed case must not change the 1.7.0 exit code")

    def test_a_failed_case_sent_is_still_an_error(self):
        url = _r24_route(self, fail_on="base64_not_json")
        r24 = _r24_of(self.run_cli(url, "--malformed-header", "--max-requests", "4"))
        self.assertEqual(r24["severity"], "error")

    def test_a_budget_that_covers_every_value_grades_r24_as_before(self):
        url = _r24_route(self)
        r24 = _r24_of(self.run_cli(url, "--malformed-header", "--max-requests", str(1 + len(external.MALFORMED_HEADERS))))
        self.assertEqual(len(r24["detail"]["cases"]), len(external.MALFORMED_HEADERS))
        self.assertNotIn("incomplete", r24["detail"])
        self.assertIs(r24["pass"], True)


class R24IncompleteTier(unittest.TestCase):
    """XC-133-AC02. tiers.results_from_dir grades an R24 cut short by --max-requests as not_run, with the request budget
    as its reason, when every case sent passed; as fail when a case sent failed; a complete R24 as before."""

    def grade(self, r24: dict[str, Any]) -> dict[str, Any]:
        from x402conf import tiers
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, True))
        with open(os.path.join(d, "resource-402.json"), "w") as f:
            json.dump({"results": [{"target": "http://127.0.0.1/paid", "checks": [r24]}]}, f)
        return tiers.results_from_dir(d)["R24"]

    def r24(self, cases: list[dict[str, Any]], not_sent: int | None) -> dict[str, Any]:
        detail: dict[str, Any] = {"cases": cases, "facilitator_calls": None}
        if not_sent is not None:
            detail.update(incomplete=True, not_sent=not_sent)
        ok = not_sent is None and all(c["pass"] for c in cases)
        return H.result(external.R24, ok, detail)

    def test_cut_short_with_every_case_sent_passing_is_not_run_with_the_budget_as_reason(self):
        g = self.grade(self.r24([{"header": "not_base64", "status": 400, "pass": True}], 11))
        self.assertEqual(g["status"], "not_run")
        self.assertIn("--max-requests", g["reason"])
        self.assertIn("11", g["reason"])

    def test_cut_short_with_a_failed_case_sent_is_fail(self):
        g = self.grade(self.r24([{"header": "not_base64", "status": 500, "pass": False}], 11))
        self.assertEqual(g["status"], "fail")

    def test_a_complete_r24_is_graded_as_before(self):
        self.assertEqual(self.grade(self.r24([{"header": "not_base64", "status": 400, "pass": True}], None))["status"], "pass")
        self.assertEqual(self.grade(self.r24([{"header": "not_base64", "status": 500, "pass": False}], None))["status"], "fail")
