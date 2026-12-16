"""A server under test controls every byte of its answers. The suite grades them; an answer must never raise in a check
and never hold one.

Before this file, one 402 could end a run with a traceback and no verdicts (maxTimeoutSeconds as an integer of 401
digits, an amount of 5000 digits, a body of 100000 open brackets), and a server's own schema could hold a run for days:
with one regular expression, or with no slow pattern at all (thirty definitions that each refer twice to the next).

The sweeps run in a child process with a hard time limit (tests/hostile_fuzz.py), so that a hang or a crash of the
interpreter fails one test here and nothing else. Everything is in memory or on loopback; no request leaves the machine.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import discovery as D
from x402conf import harness as H
from x402conf import unpaid_facilitator as U

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = os.path.join(ROOT, "tests", "hostile_fuzz.py")
ENV = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}
URL = "https://api.example.com/v1/paid"
ACCEPT: dict[str, Any] = {"scheme": "exact", "network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                          "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "amount": "10000",
                          "maxTimeoutSeconds": 300, "extra": {"name": "USDC", "version": "2"}}


def child(mode: str, limit: float) -> dict[str, Any]:
    """The helper's JSON, or an AssertionError that says how the child ended."""
    try:
        p = subprocess.run([sys.executable, HELPER, mode], capture_output=True, text=True, timeout=limit, env=ENV,
                           check=False)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"the {mode} run did not end within {limit:g} s: an answer held a check") from None
    if p.returncode != 0:
        raise AssertionError(f"the {mode} run ended with exit code {p.returncode}: {p.stderr.strip()[-600:]}")
    out: dict[str, Any] = json.loads(p.stdout)
    return out


def answer(accept: dict[str, Any] | None = None, body: bytes | None = None, status: int = 402) -> dict[str, Any]:
    raw = json.dumps({"x402Version": 2, "error": "Payment required", "resource": {"url": URL},
                      "accepts": [accept or ACCEPT]}).encode() if body is None else body
    headers = {"content-type": "application/json"}
    if body is None:
        headers["payment-required"] = base64.b64encode(raw).decode()
    return {"status": status, "headers": headers, "body": raw, "ms": 1, "url": URL}


def by_id(results: list[Any]) -> dict[str, Any]:
    return {r["check"].split()[0]: r for r in results}


class EveryEntryPoint(unittest.TestCase):
    def test_no_answer_a_server_controls_raises_in_any_entry_point(self) -> None:
        """Every place in a sound 402, manifest, /supported, /verify and /settle answer takes every hostile value; then
        bodies that are not JSON at all; then every keyword of the schema validator. `x402conf resource` and `x402conf
        live` run through the command line's own main(), to the last line it prints; url mode and the unpaid
        facilitator run through their run() and the JSON their callers write. At the interpreter's default recursion
        limit, with values nested just under and far over what the suite's parser accepts."""
        out = child("fuzz", 900)
        lines = [f"{r['entry']}: {r['exception']} at {r['site']}, {r['times']} time(s), e.g. {r['example']}"
                 for r in out["raised"]]
        self.assertEqual(lines, [], "\n" + "\n".join(lines))
        self.assertGreater(out["cases"], 10_000)


class Patterns(unittest.TestCase):
    def test_a_pattern_that_backtracks_without_end_is_cut_off_and_named_not_graded(self) -> None:
        out = child("patterns", 180)
        self.assertEqual(len(out["hostile"]), 14)
        for r in out["hostile"]:
            with self.subTest(pattern=r["pattern"], how=r["how"]):
                self.assertLess(r["seconds"], 10)                 # the run's limit is 0.5 s; 10 allows a slow machine
                self.assertEqual(r["not_graded"], [r["how"]])    # the keyword is named
                self.assertEqual(r["problems"], [])               # and nothing is concluded from it
        # the honest patterns of the same run keep their verdicts: a match, a mismatch, an alternation under a plus
        self.assertEqual([(r["problems"], r["not_graded"]) for r in out["honest"]], [(0, []), (1, []), (0, [])])

    def test_a_pattern_python_does_not_compile_is_not_graded_and_is_no_problem(self) -> None:
        """A schema's patterns are ECMA-262. One that Python's re refuses says nothing against the endpoint, as before
        this change; as a patternProperties key it ended the run with re.error, and now it is named not graded and the
        property it might have named is not called an additional one."""
        out = child("invalid", 60)
        self.assertEqual(out["invalid"], {"problems": [], "not_graded": ["pattern"]})
        self.assertEqual(out["invalid_key"], {"problems": [], "not_graded": ["patternProperties"]})


class WorkLimit(unittest.TestCase):
    def test_a_schema_that_needs_no_slow_pattern_to_take_hours_is_stopped_and_named_not_graded(self) -> None:
        """Thirty definitions that each refer twice to the next (allOf, anyOf, oneOf under not), 3000 patterns against
        3000 keys, one pattern on 200000 items, an enum of 3000 against 3000 items: each is a few hundred kilobytes at
        most and millions to a thousand million steps. The validator counts its steps, stops at D.WORK_LIMIT and
        concludes nothing. 50000 comparisons with one large value are graded: the value is written out once."""
        out = child("holds", 300)
        got = {c["case"]: c for c in out["cases"]}
        self.assertEqual(len(got), 7)
        for name, c in got.items():
            with self.subTest(case=name):
                self.assertLess(c["seconds"], 60)
                if name.startswith("50000 consts"):
                    self.assertEqual((c["problems"], c["not_graded"]), (50_000, []))
                else:
                    self.assertEqual((c["problems"], c["not_graded"]), (0, [D.OVER_WORK]))
        self.assertEqual(out["wide"], {"problems": 1, "not_graded": []})   # 100001 honest items keep their verdict

    def test_nothing_is_concluded_from_a_schema_that_was_not_walked_to_its_end(self) -> None:
        # the first branch fails at once; the second cannot be walked: no problem may be reported for the anyOf
        defs: dict[str, Any] = {f"d{i}": {"allOf": [{"$ref": f"#/$defs/d{i + 1}"}] * 2} for i in range(30)}
        defs["d30"] = {"type": "integer"}
        v = D.Validator({"$defs": defs, "anyOf": [{"type": "string"}, {"$ref": "#/$defs/d0"}]})
        self.assertEqual(v.validate(1), [])
        self.assertEqual(v.not_graded, {D.OVER_WORK})


class Matcher(unittest.TestCase):
    def setUp(self) -> None:
        from x402conf import untrusted
        self.U = untrusted
        self.m = untrusted.Matcher(limit_s=0.5)
        self.addCleanup(self.m.close)

    def test_answers(self) -> None:
        self.assertIs(self.m.search("^[a-z0-9-]+$", "abc-123"), True)
        self.assertIs(self.m.search("^[a-z]+$", "ABC"), False)
        self.assertIsNone(self.m.search("(", "x"))                       # not a pattern Python compiles
        self.assertIs(self.m.search("\ud800", "a\ud800b"), True)         # a lone surrogate crosses the pipe
        self.assertIs(self.m.search("y$", "x" * 1_000_000), False)        # a megabyte of text
        self.assertEqual(self.m.kills, 0)

    def test_a_match_past_the_limit_is_killed_and_the_next_pattern_gets_a_new_child(self) -> None:
        t = time.monotonic()
        self.assertIsNone(self.m.search("(a+)+$", "a" * 40 + "!"))
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(self.m.kills, 1)
        self.assertIs(self.m.search("^a+b$", "aaab"), True)

    def test_no_child_to_be_had_is_not_graded_at_once(self) -> None:
        real = sys.executable
        self.addCleanup(setattr, sys, "executable", real)
        sys.executable = os.path.join(ROOT, "no-such-interpreter")
        m = self.U.Matcher(limit_s=0.5)
        self.assertIsNone(m.search("^a$", "a"))
        t = time.monotonic()
        self.assertIsNone(m.search("^a$", "a"))
        self.assertLess(time.monotonic() - t, 0.5)

    def test_the_child_ends_with_its_input_and_ends_itself_when_nobody_kills_it(self) -> None:
        args = [sys.executable, "-I", "-S", "-c", self.U._WORKER, "1"]
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert p.stdin is not None and p.stdout is not None
        self.addCleanup(p.kill)
        self.addCleanup(p.stdout.close)
        self.assertEqual(p.stdout.readline(), "ready\n")
        p.stdin.write(json.dumps(["^a$", "a"]) + "\n")
        p.stdin.flush()
        self.assertEqual(p.stdout.readline(), "m\n")
        p.stdin.close()
        self.assertEqual(p.wait(timeout=20), 0)
        # a parent that died in the middle of a match: nobody kills the child, so it stops itself after its own limit
        q = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert q.stdin is not None and q.stdout is not None
        self.addCleanup(q.kill)
        self.addCleanup(q.stdout.close)
        self.addCleanup(q.stdin.close)
        self.assertEqual(q.stdout.readline(), "ready\n")
        q.stdin.write(json.dumps(["(a+)+$", "a" * 40 + "!"]) + "\n")
        q.stdin.flush()
        self.assertNotEqual(q.wait(timeout=30), 0)

    def test_one_schema_stops_asking_after_two_lost_matches_and_the_next_schema_asks_again(self) -> None:
        bad = {"type": "object", "properties": {k: {"type": "string", "pattern": "(a+)+$"} for k in "abcd"}}
        v = D.Validator(bad, matcher=self.m)
        t = time.monotonic()
        self.assertEqual(v.validate({k: "a" * 40 + "!" for k in "abcd"}), [])
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual((self.m.kills, sorted(v.not_graded)), (self.U.MAX_KILLS, ["pattern"]))  # four asked, two run
        w = D.Validator({"type": "string", "pattern": "^[a-z]+$"}, matcher=self.m)
        self.assertEqual(len(w.validate("ABC")), 1)
        self.assertEqual(w.not_graded, set())


class Verdicts(unittest.TestCase):
    """What each hostile value is graded as. None of these may raise."""

    def test_an_amount_of_5000_digits_is_a_valid_amount(self) -> None:
        r = by_id(H.check_402(answer({**ACCEPT, "amount": "9" * 5000})))
        self.assertTrue(r["P4"]["pass"], r["P4"])

    def test_an_amount_of_5000_zeros_is_zero(self) -> None:
        problem, warning = H._amount_finding({**ACCEPT, "amount": "0" * 5000}, "amount", 2)
        self.assertIsNone(problem)
        self.assertIn("the value zero", warning or "")

    def test_max_timeout_is_judged_as_a_reader_with_one_number_type_sees_it(self) -> None:
        def problems(v: Any) -> list[str]:
            return H._accept_problems({**ACCEPT, "maxTimeoutSeconds": v}, 2)
        for ok in (300, 300.0, 2 ** 63, 10 ** 300):
            self.assertEqual(problems(ok), [], ok)
        # 10**400 is Infinity to JSON.parse, so the TypeScript port fails it: the same verdict here
        for bad in (10 ** 400, -(10 ** 400), float("inf"), float("nan"), 60.5, 0, -1, True, "60", None):
            self.assertEqual(problems(bad), ["maxTimeoutSeconds must be a positive integer"], repr(bad)[:40])
        r = by_id(H.check_402(answer({**ACCEPT, "maxTimeoutSeconds": 10 ** 400})))
        self.assertFalse(r["P4"]["pass"])

    def test_a_body_nested_past_the_parser_is_not_a_payment_required(self) -> None:
        deep = b"[" * 100_000
        r = by_id(H.check_402(answer(body=deep)))
        self.assertFalse(r["P2"]["pass"], r["P2"])
        r = by_id(H.check_402(answer(body=deep, status=200)))
        self.assertFalse(r["P1"]["pass"])
        self.assertIsNone(H.payment_required_of(answer(body=deep)))
        with self.assertRaises(ValueError):
            H.loads(deep)

    def test_schema_numbers(self) -> None:
        self.assertEqual(D.Validator({"type": "integer"}).validate(10 ** 400), [])
        self.assertEqual(len(D.Validator({"type": "integer"}).validate(1.5)), 1)
        self.assertEqual(len(D.Validator({"type": "integer"}).validate(float("inf"))), 1)
        self.assertEqual(D.Validator({"type": "integer"}).validate(3.0), [])
        v = D.Validator({"multipleOf": 0.5})
        self.assertEqual(v.validate(10 ** 400), [])
        self.assertEqual(v.not_graded, {"multipleOf"})              # the division cannot be made: said, not guessed
        self.assertEqual(len(D.Validator({"multipleOf": 3}).validate(10)), 1)   # an honest one keeps its verdict
        self.assertEqual(D.Validator({"multipleOf": 3}).validate(9), [])

    def test_a_required_name_that_cannot_be_looked_up_names_no_property(self) -> None:
        # a list or an object as a name ended the run with TypeError; it names no property now
        self.assertEqual(D.Validator({"required": [["a"], {"b": 1}]}).validate({"q": 1}), [])
        # every other name keeps the verdict it had: a string, and also a number or null, is a missing property
        self.assertEqual(len(D.Validator({"required": ["a", ["b"], 5, None]}).validate({"q": 1})), 3)
        self.assertEqual(D.Validator({"required": ["q"]}).validate({"q": 1}), [])

    def test_an_answer_nested_past_the_parsers_cap_does_not_decode(self) -> None:
        from x402conf import untrusted
        cap = untrusted.MAX_DEPTH
        self.assertEqual(len(untrusted.loads(b"[" * cap + b"]" * cap)), 0 if cap == 1 else 1)
        untrusted.loads(b'{"a":' * cap + b"1" + b"}" * cap)
        for raw in (b"[" * (cap + 1) + b"]" * (cap + 1), b'{"a":' * (cap + 1) + b"1" + b"}" * (cap + 1),
                    b'{"x402Version": 2, "accepts": [], "error": ' + b"[" * 900 + b"]" * 900 + b"}"):
            with self.assertRaises(ValueError):
                untrusted.loads(raw)
        # such a body is an answer that does not decode; nothing after the parser has to walk it
        r = by_id(H.check_402(answer(body=b"[" * 900 + b"]" * 900)))
        self.assertFalse(r["P2"]["pass"], r["P2"])

    def test_why_a_pattern_was_not_graded_is_said_in_p9s_detail(self) -> None:
        """A pattern that got no answer is not an ordinary pass. P9's detail names the cause beside the keyword: the
        time limit, a pattern Python does not compile, or no child process to run it in (a sandbox, an odd runner),
        where a mismatch would otherwise go unseen without a word."""
        from x402conf import untrusted
        real, exe = untrusted.DEFAULT, sys.executable
        self.addCleanup(setattr, untrusted, "DEFAULT", real)
        self.addCleanup(setattr, sys, "executable", exe)
        untrusted.DEFAULT = untrusted.Matcher()   # type: ignore[misc]
        sys.executable = os.path.join(ROOT, "no-such-interpreter")
        pr = {"extensions": {"bazaar": {"info": {"input": {"type": "http", "method": "GET", "queryParams": {"q": "ABC"}}},
                                        "schema": {"type": "object", "properties": {"input": {"type": "object", "properties": {
                                            "queryParams": {"type": "object", "properties": {
                                                "q": {"type": "string", "pattern": "^[a-z]+$"}}}}}}}}}}
        detail = D.check_bazaar(pr)[0]["detail"]
        self.assertEqual(detail["keywords_not_graded"], ["pattern"])
        self.assertEqual(detail["patterns_not_graded_because"], [untrusted.NO_CHILD])
        sys.executable = exe
        untrusted.DEFAULT = real   # type: ignore[misc]
        got = D.check_bazaar(pr)[0]
        self.assertFalse(got["pass"])                          # with a child the mismatch is seen
        self.assertNotIn("patterns_not_graded_because", got["detail"])

        def because(pattern: str, value: str) -> list[str]:
            q = pr["extensions"]["bazaar"]["schema"]["properties"]["input"]["properties"]["queryParams"]["properties"]["q"]
            q["pattern"] = pattern
            pr["extensions"]["bazaar"]["info"]["input"]["queryParams"]["q"] = value
            d = D.check_bazaar(pr)[0]["detail"]
            self.assertEqual(d["keywords_not_graded"], ["pattern"])
            return list(d["patterns_not_graded_because"])
        self.assertEqual(because("(", "x"), [untrusted.NOT_COMPILED])
        self.assertEqual(because("(a+)+$", "a" * 40 + "!"), [untrusted.TOO_SLOW])

    def test_a_url_that_does_not_parse_is_no_site_and_equals_no_url(self) -> None:
        self.assertFalse(D._same_site("http://[::1", "example.com"))
        self.assertEqual(D._strip("http://[::1"), "")
        self.assertEqual(D._strip("https://h:99999999/"), "")
        self.assertEqual(D._strip("https://API.Example.com:8443/v1/paid/?q=1#f"), "https://api.example.com:8443/v1/paid")
        self.assertTrue(D._same_site("https://api.example.com/x", "example.com"))
        wk = {"url": "https://api.example.com/.well-known/x402", "status": 200,
              "doc": {"resources": [URL, "http://[::1", "https://h:99999999/"], "remotes": 5, "accepts": 7}}
        r = D.check_well_known(wk, URL, [ACCEPT])[0]
        self.assertFalse(r["pass"])
        self.assertEqual(len(r["detail"]["problems"]), 2)        # the two that do not parse are on no site
        self.assertEqual(D.check_well_known({**wk, "doc": {"resources": 10 ** 400}}, URL, [ACCEPT])[0]["pass"], False)

    def test_supported_members_of_any_type(self) -> None:
        sol = {"x402Version": 2, "scheme": "exact", "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"}
        for extra in (5, "x", [1], True, 10 ** 400):
            r = by_id(H.check_supported({"kinds": [{**sol, "extra": extra}], "extensions": [], "signers": {}}))
            self.assertFalse(r["S4"]["pass"], extra)
        r = by_id(H.check_supported({"kinds": [{"x402Version": 2, "scheme": "exact", "network": ["solana-devnet"]}],
                                     "extensions": [], "signers": {}}))
        self.assertFalse(r["S2"]["pass"])
        self.assertTrue(r["S3"]["pass"])

    def test_a_reason_that_is_not_a_string_is_no_known_reason(self) -> None:
        for reason in ([], {}, ["unsupported_scheme"], 5):
            got, _why = U.grade_f16({"status": 200, "json": {"isValid": False, "invalidReason": reason}})
            self.assertEqual(got, "fail", reason)
        self.assertEqual(U.grade_f16({"status": 200, "json": {"isValid": False, "invalidReason": "invalid_network"}})[0],
                         "pass")


class CommandLine(unittest.TestCase):
    """The reported cases, through the suite's own command line against a stub on loopback: one 402 ended the run with
    exit code 1, a traceback and no verdicts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.offer: dict[str, Any] = {}

        class Stub(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                port = self.server.server_address[1]
                pr = {"x402Version": 2, "error": "Payment required",
                      "resource": {"url": f"http://127.0.0.1:{port}/paid", "description": "d", "mimeType": "application/json"},
                      "accepts": [{**ACCEPT, **cls.offer}]}
                body = json.dumps(pr).encode()
                self.send_response(402)
                self.send_header("content-type", "application/json")
                self.send_header("PAYMENT-REQUIRED", base64.b64encode(body).decode())
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a: Any) -> None:
                pass

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/paid"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()

    def run_cli(self, offer: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
        type(self).offer = offer
        p = subprocess.run([sys.executable, "-B", "-m", "x402conf", "resource", self.url, "--max-requests", "1"],
                           capture_output=True, text=True, timeout=120, env=ENV, check=False)
        self.assertNotIn("Traceback", p.stderr, p.stderr[-800:])
        doc = json.loads(p.stdout)
        runs = doc["results"] if isinstance(doc, dict) and "results" in doc else doc
        checks = (runs[0] if isinstance(runs, list) else runs)["checks"]
        return p.returncode, by_id(checks), p.stderr

    def test_an_ordinary_offer(self) -> None:
        rc, checks, _ = self.run_cli({})
        self.assertEqual(rc, 0)
        self.assertTrue(checks["P4"]["pass"])

    def test_max_timeout_of_401_digits_is_a_failed_p4_not_a_traceback(self) -> None:
        rc, checks, _ = self.run_cli({"maxTimeoutSeconds": 10 ** 400})
        self.assertEqual(rc, 0)
        self.assertFalse(checks["P4"]["pass"])
        self.assertIn("P1", checks)

    def test_an_amount_of_5000_digits_is_graded_not_a_traceback(self) -> None:
        rc, checks, _ = self.run_cli({"amount": "9" * 5000})
        self.assertEqual(rc, 0)
        self.assertTrue(checks["P4"]["pass"])


if __name__ == "__main__":
    unittest.main()
