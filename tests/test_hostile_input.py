"""A server under test controls every byte of its answers. The suite grades them; an answer must never raise in a check
and never hold one.

Before this file, one 402 could end a run with a traceback and no verdicts (maxTimeoutSeconds as an integer of 401
digits, an amount of 5000 digits, a body of 100000 open brackets), and a server's own schema could hold a run for days:
with one regular expression, or with no slow pattern at all (thirty definitions that each refer twice to the next).

The limits that end such a run must not become a way to pass. The endpoint never chooses its verdict: a problem that
was established stands, and a schema that ran into a limit with nothing established is not passed.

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
    def test_a_pattern_that_backtracks_without_end_is_cut_off_and_p9_is_not_passed(self) -> None:
        """The match is stopped at its limit, and P9 says it could not check to the end. Never a pass: an endpoint that
        could buy one with a slow pattern would choose its own verdict."""
        out = child("patterns", 180)
        self.assertEqual(len(out["hostile"]), 14)
        for r in out["hostile"]:
            with self.subTest(pattern=r["pattern"], how=r["how"]):
                self.assertLess(r["seconds"], 10)                 # the run's limit is 0.5 s; 10 allows a slow machine
                self.assertFalse(r["pass"])
                self.assertEqual(r["could_not_grade"], [f"{r['how']}: the match did not end within 0.5 s"])
                self.assertEqual(len(r["problems"]), 1)
                self.assertTrue(r["problems"][0].startswith("the suite could not check info against this schema"))
                self.assertIn("not a statement that the schema is wrong", r["problems"][0])
        # the honest patterns of the same run keep their verdicts: a match, a mismatch, an alternation under a plus
        self.assertEqual([(r["pass"], len(r["problems"]), r["could_not_grade"], r["not_graded"]) for r in out["honest"]],
                         [(True, 0, [], []), (False, 1, [], []), (True, 0, [], [])])

    def test_a_pattern_python_does_not_compile_is_not_graded_and_is_no_problem(self) -> None:
        """A schema's patterns are ECMA-262. One that Python's re refuses says nothing against the endpoint: the
        keyword is named not graded and P9 can pass, as before this change. As a patternProperties key it ended the
        run with re.error; now it is named not graded too, and the property it might have named is not called an
        additional one."""
        out = child("invalid", 60)
        for key, keyword in (("invalid", "pattern"), ("invalid_key", "patternProperties")):
            got = out[key]
            self.assertEqual((got["pass"], got["problems"], got["could_not_grade"]), (True, [], []), key)
            self.assertEqual((got["not_graded"], got["because"]), ([keyword], ["Python's re does not compile the pattern"]))


class Limits(unittest.TestCase):
    def test_a_schema_that_needs_no_slow_pattern_to_take_hours_is_stopped_and_not_passed(self) -> None:
        """Thirty definitions that each refer twice to the next, 3000 patterns against 3000 keys: a few hundred
        kilobytes at most and millions to a thousand million steps. The validator counts its steps and stops at
        D.WORK_LIMIT; with nothing established, P9 says it could not check to the end and is not passed. What can be
        decided is decided: one branch of an anyOf that holds, an enum of 3000 held against 3000 values, 50000
        comparisons with one large value, 100001 items of which one is wrong."""
        got = child("holds", 300)
        steps = f"the schema and its example need more than {D.WORK_LIMIT} steps to check"
        want = {
            "thirty definitions, each an allOf of two references to the next": (False, 1, [steps]),
            "the same with anyOf": (True, 0, []),
            "the same with oneOf, under not": (False, 1, [steps]),
            "3000 patternProperties against 3000 keys": (False, 1, [steps]),
            "an enum of 3000 against 3000 items, each in it": (True, 0, []),
            "50000 consts against one large value": (False, 20, []),   # the detail carries the first 20 of 50000
            "100001 items, one of them wrong": (False, 1, []),
        }
        self.assertEqual(sorted(got), sorted(want))
        for name, c in got.items():
            with self.subTest(case=name):
                self.assertLess(c["seconds"], 60)
                self.assertEqual((c["pass"], len(c["problems"]), c["could_not_grade"]), want[name])

    def test_no_limit_hides_a_fault(self) -> None:
        """The reported cases. A value of the wrong type beside n honest pattern-checked strings fails for every n,
        because every keyword that is not a pattern is checked over the whole value first. A pattern the value does
        not match fails after one, two and three patterns that do not end, because one lost match stops only itself.
        After thirty of them the time set aside is spent: the fault is not reached, and P9 is still not passed."""
        got = child("hides", 300)
        for n in (10, 5000, 7000, 20000):
            c = got[f"wrong type beside {n}"]
            self.assertEqual((c["pass"], c["problems"]),
                             (False, ['at /input/queryParams/limit: "3" is not of type integer']), n)
        for n in (5000, 20000):
            c = got[f"nothing wrong, {n}"]
            self.assertEqual((c["pass"], c["problems"], c["could_not_grade"]), (True, [], []), n)
        for k in (0, 1, 2, 3):
            c = got[f"pattern fault after {k}"]
            self.assertFalse(c["pass"], k)
            self.assertEqual(len(c["problems"]), 1, k)
            self.assertIn("'NOT-LOWER-CASE' does not match", c["problems"][0])
        c = got["pattern fault after 30"]
        self.assertFalse(c["pass"])
        self.assertTrue(c["problems"][0].startswith("the suite could not check info against this schema"))
        self.assertTrue(any("set aside for matches that do not end" in x for x in c["could_not_grade"]), c["could_not_grade"])


class Slow:
    """A matcher for the tests of what cannot be decided: the pattern SLOW never gets an answer, as a match past the
    limit; every other pattern is matched here. No child process, no waiting."""
    limit_s = 2.0
    kills = 0
    no_child = False

    def search_why(self, pattern: str, text: str) -> tuple[bool | None, str]:
        import re

        from x402conf import untrusted
        if pattern == "SLOW":
            self.kills += 1
            return None, untrusted.TOO_SLOW
        return re.search(pattern, text) is not None, ""


class Undecided(unittest.TestCase):
    """What could not be decided is neither a problem nor a pass. validate() returns the problems that are established;
    could_not_grade is empty exactly when the walk reached its end."""

    def run_(self, schema: Any, value: Any) -> tuple[int, bool]:
        v = D.Validator(schema, matcher=Slow())   # type: ignore[arg-type]
        return len(v.validate(value)), bool(v.could_not_grade)

    def test_any_of(self) -> None:
        self.assertEqual(self.run_({"anyOf": [{"pattern": "SLOW"}, {"type": "string"}]}, "x"), (0, False))   # one holds
        self.assertEqual(self.run_({"anyOf": [{"pattern": "SLOW"}, {"type": "integer"}]}, "x"), (0, True))   # open
        self.assertEqual(self.run_({"anyOf": [{"pattern": "^a$"}, {"type": "integer"}]}, "x"), (1, False))   # none can

    def test_one_of(self) -> None:
        self.assertEqual(self.run_({"oneOf": [{"type": "string"}, {"pattern": "SLOW"}]}, "x"), (0, True))
        # two branches hold already: more than one whatever the third says, so a problem and nothing left open
        self.assertEqual(self.run_({"oneOf": [{"type": "string"}, {"minLength": 1}, {"pattern": "SLOW"}]}, "x"), (1, False))
        self.assertEqual(self.run_({"oneOf": [{"type": "string"}, {"type": "integer"}]}, "x"), (0, False))
        self.assertEqual(self.run_({"oneOf": [{"type": "integer"}, {"type": "null"}, {"pattern": "SLOW"}]}, "x"), (0, True))

    def test_not(self) -> None:
        self.assertEqual(self.run_({"not": {"pattern": "SLOW"}}, "x"), (0, True))
        self.assertEqual(self.run_({"not": {"type": "string"}}, "x"), (1, False))
        self.assertEqual(self.run_({"not": {"type": "string", "pattern": "SLOW"}}, 5), (0, False))   # the type decides

    def test_a_property_a_lost_pattern_may_have_named_is_not_called_additional(self) -> None:
        schema = {"patternProperties": {"SLOW": {"type": "integer"}}, "additionalProperties": False}
        self.assertEqual(self.run_(schema, {"k": "x"}), (0, True))
        self.assertEqual(self.run_({"patternProperties": {"^z": {}}, "additionalProperties": False}, {"k": 1}), (1, False))

    def test_what_is_established_stands_beside_what_is_not_decided(self) -> None:
        schema = {"properties": {"a": {"type": "integer"}, "b": {"type": "string", "pattern": "SLOW"}}}
        self.assertEqual(self.run_(schema, {"a": "3", "b": "x"}), (1, True))
        self.assertEqual(self.run_(schema, {"a": 3}), (0, False))            # the pattern was never asked

    def test_one_fault_is_one_line_when_the_walk_with_the_patterns_ran_to_its_end(self) -> None:
        """The first walk leaves every pattern open, so it words a oneOf by what is already sure ('at least 2'). When
        the walk with the patterns ran to its end, its list is the answer alone, in the words used before this change:
        returned together, one fault read as two lines."""
        from x402conf import untrusted
        one_of = {"oneOf": [{"type": "string"}, {"minLength": 1}, {"pattern": "^a"}]}
        any_of = {"anyOf": [{"type": "integer"}, {"pattern": "^z"}]}
        both = {"properties": {"a": {"oneOf": [{"type": "string"}, {"pattern": "^a"}]}, "b": {"type": "integer"}}}
        for matcher in (None, untrusted.DEFAULT):
            with self.subTest(child=matcher is not None):
                self.assertEqual(D.Validator(one_of, matcher=matcher).validate("abc"),
                                 ["at /: matches 3 of oneOf, not exactly 1"])
                self.assertEqual(D.Validator(any_of, matcher=matcher).validate("abc"),
                                 ["at /: matches none of anyOf (at /: \"abc\" is not of type integer; "
                                  "at /: 'abc' does not match '^z')"])
                self.assertEqual(D.Validator(both, matcher=matcher).validate({"a": "abc", "b": "x"}),
                                 ["at /a: matches 2 of oneOf, not exactly 1", 'at /b: "x" is not of type integer'])
        # cut short: what the first walk established stands beside what the second got to
        v = D.Validator({"properties": {"a": {"type": "integer"}, "b": {"type": "string", "pattern": "SLOW"}}},
                        matcher=Slow())   # type: ignore[arg-type]
        self.assertEqual((v.validate({"a": "3", "b": "x"}), bool(v.could_not_grade)),
                         (['at /a: "3" is not of type integer'], True))

    def test_the_lost_matches_share_a_budget_and_the_next_schema_has_its_own(self) -> None:
        schema = {"properties": {k: {"type": "string", "pattern": "SLOW"} for k in "abcdefgh"}}
        m = Slow()
        v = D.Validator(schema, matcher=m)   # type: ignore[arg-type]
        self.assertEqual(v.validate({k: "x" for k in "abcdefgh"}), [])
        self.assertEqual(m.kills, int(D.PATTERN_BUDGET_S / m.limit_s))       # five asked, three not asked any more
        self.assertTrue(any("set aside for matches that do not end" in x for x in v.could_not_grade))
        w = D.Validator({"type": "string", "pattern": "^[a-z]+$"}, matcher=m)   # type: ignore[arg-type]
        self.assertEqual((len(w.validate("ABC")), w.could_not_grade), (1, []))

    def test_one_validator_many_values(self) -> None:
        """Written-out values are kept by id(), and a freed value's id goes to the next one: each validate() starts
        empty. With the cache kept across calls, 199 of these 200 values were called equal to the const."""
        v = D.Validator({"const": [0]})
        self.assertEqual([i for i in range(200) if (v.validate([i]) == []) != (i == 0)], [])
        v = D.Validator({"enum": [["a"], ["b"]]})
        self.assertEqual([i for i in range(120) if (v.validate([chr(97 + i % 26)]) == []) != (i % 26 < 2)], [])
        v = D.Validator({"uniqueItems": True})
        self.assertEqual([i for i in range(100) if (v.validate([i, i + 1] if i % 2 else [i, i]) == []) != bool(i % 2)], [])

    def test_a_schema_of_ours_runs_its_patterns_here_as_it_always_did(self) -> None:
        """With no matcher (tools/matrix_rows.py on the row schema) a pattern is matched in this process: no child, and
        nothing left ungraded where no child can be started."""
        exe = sys.executable
        self.addCleanup(setattr, sys, "executable", exe)
        sys.executable = os.path.join(ROOT, "no-such-interpreter")
        v = D.Validator({"type": "string", "pattern": "^[a-z0-9][a-z0-9._-]{0,79}$"})
        self.assertEqual((len(v.validate("Bad Slug")), v.validate("good-slug"), v.not_graded), (1, [], set()))


class Matcher(unittest.TestCase):
    def setUp(self) -> None:
        from x402conf import untrusted
        self.U = untrusted
        self.m = untrusted.Matcher(limit_s=0.5)
        self.addCleanup(self.m.close)

    def test_answers(self) -> None:
        self.assertIs(self.m.search("^[a-z0-9-]+$", "abc-123"), True)
        self.assertIs(self.m.search("^[a-z]+$", "ABC"), False)
        self.assertEqual(self.m.search_why("(", "x"), (None, self.U.NOT_COMPILED))
        self.assertIs(self.m.search("\ud800", "a\ud800b"), True)         # a lone surrogate crosses the pipe
        self.assertIs(self.m.search("y$", "x" * 1_000_000), False)        # a megabyte of text
        self.assertEqual(self.m.kills, 0)

    def test_a_match_past_the_limit_is_killed_and_the_next_pattern_gets_a_new_child(self) -> None:
        t = time.monotonic()
        self.assertEqual(self.m.search_why("(a+)+$", "a" * 40 + "!"), (None, "the match did not end within 0.5 s"))
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(self.m.kills, 1)
        self.assertIs(self.m.search("^a+b$", "aaab"), True)

    def test_no_child_to_be_had_is_said_at_once(self) -> None:
        real = sys.executable
        self.addCleanup(setattr, sys, "executable", real)
        sys.executable = os.path.join(ROOT, "no-such-interpreter")
        m = self.U.Matcher(limit_s=0.5)
        self.assertEqual(m.search_why("^a$", "a"), (None, self.U.NO_CHILD))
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


def bazaar(pattern: str, value: str) -> dict[str, Any]:
    """A PaymentRequired whose bazaar schema holds queryParams.q to `pattern`, with `value` as the example."""
    return {"x402Version": 2, "error": "Payment required", "resource": {"url": URL}, "accepts": [ACCEPT],
            "extensions": {"bazaar": {
                "info": {"input": {"type": "http", "method": "GET", "queryParams": {"q": value}}},
                "schema": {"type": "object", "properties": {"input": {"type": "object", "properties": {
                    "queryParams": {"type": "object", "properties": {"q": {"type": "string", "pattern": pattern}}}}}}}}}}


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

    def test_an_answer_nested_past_the_parsers_cap_does_not_decode(self) -> None:
        from x402conf import untrusted
        cap = untrusted.MAX_DEPTH
        untrusted.loads(b"[" * cap + b"]" * cap)
        untrusted.loads(b'{"a":' * cap + b"1" + b"}" * cap)
        for raw in (b"[" * (cap + 1) + b"]" * (cap + 1), b'{"a":' * (cap + 1) + b"1" + b"}" * (cap + 1),
                    b'{"x402Version": 2, "accepts": [], "error": ' + b"[" * 900 + b"]" * 900 + b"}"):
            with self.assertRaises(ValueError):
                untrusted.loads(raw)
        # such a body is an answer that does not decode; nothing after the parser has to walk it
        r = by_id(H.check_402(answer(body=b"[" * 900 + b"]" * 900)))
        self.assertFalse(r["P2"]["pass"], r["P2"])

    def test_schema_numbers(self) -> None:
        self.assertEqual(D.Validator({"type": "integer"}).validate(10 ** 400), [])
        self.assertEqual(len(D.Validator({"type": "integer"}).validate(1.5)), 1)
        self.assertEqual(len(D.Validator({"type": "integer"}).validate(float("inf"))), 1)
        self.assertEqual(D.Validator({"type": "integer"}).validate(3.0), [])
        # multipleOf on an integer past a double is worked out exactly; the division raised
        for value, m, problems in ((10 ** 400, 0.5, 0), (3 * 10 ** 400, 3, 0), (10 ** 400 + 1, 3, 1), (10 ** 400 + 1, 2, 1),
                                   (10 ** 400, float("inf"), 0), (10, 3, 1), (9, 3, 0), (0.3, 0.1, 1), (4.5, 1.5, 0)):
            v = D.Validator({"multipleOf": m})
            self.assertEqual((len(v.validate(value)), v.not_graded), (problems, set()), (str(value)[:12], m))

    def test_a_required_name_that_is_no_string_is_a_missing_property(self) -> None:
        # a list or an object as a name ended the run with TypeError; no property can have it, so it is missing,
        # as a number or null is and always was
        self.assertEqual(len(D.Validator({"required": [["a"], {"b": 1}]}).validate({"q": 1})), 2)
        self.assertEqual(len(D.Validator({"required": ["a", ["b"], 5, None]}).validate({"q": 1})), 4)
        self.assertEqual(D.Validator({"required": ["q"]}).validate({"q": 1}), [])

    def test_why_a_pattern_got_no_answer_decides_what_p9_says(self) -> None:
        """A limit of ours (Python does not compile the pattern; no child process can be started here): the keyword is
        named not graded with the reason, and P9 can pass, as it did before this change for a pattern that does not
        compile. A limit the endpoint's schema runs into is never a pass (Patterns, Limits)."""
        from x402conf import untrusted
        # ours: the pattern does not compile
        got = D.check_bazaar(bazaar("(", "x"))[0]
        self.assertTrue(got["pass"])
        self.assertEqual((got["detail"]["keywords_not_graded"], got["detail"]["patterns_not_graded_because"]),
                         (["pattern"], [untrusted.NOT_COMPILED]))
        self.assertNotIn("could_not_grade", got["detail"])
        # the endpoint's, a match that does not end, is in Patterns: it runs in a child process with a hard limit,
        # because where the match has no limit (before this change, or after a regression) it would hold this test run
        # an honest mismatch is a plain failure, an honest match a plain pass
        got = D.check_bazaar(bazaar("^[a-z]+$", "ABC"))[0]
        self.assertEqual((got["pass"], len(got["detail"]["problems"]), "could_not_grade" in got["detail"]), (False, 1, False))
        self.assertTrue(D.check_bazaar(bazaar("^[a-z]+$", "abc"))[0]["pass"])
        # ours: no child process here. The mismatch above goes unseen, and the detail says why in words
        real, exe = untrusted.DEFAULT, sys.executable
        self.addCleanup(setattr, untrusted, "DEFAULT", real)
        self.addCleanup(setattr, sys, "executable", exe)
        untrusted.DEFAULT = untrusted.Matcher()   # type: ignore[misc]
        sys.executable = os.path.join(ROOT, "no-such-interpreter")
        got = D.check_bazaar(bazaar("^[a-z]+$", "ABC"))[0]
        self.assertTrue(got["pass"])
        self.assertEqual((got["detail"]["keywords_not_graded"], got["detail"]["patterns_not_graded_because"]),
                         (["pattern"], [untrusted.NO_CHILD]))

    def test_what_each_outcome_does_to_a_run_that_could_be_listed(self) -> None:
        """Url mode, with the site as a table, in a child process: one of the four patterns does not end. A pattern
        that does not end: P9 fails and the run is not eligible. A pattern Python does not compile: P9 passes with the
        keyword named not graded, and the run is eligible, as it was before this change. An endpoint can therefore
        still leave one of its own patterns unchecked by writing it in a form Python does not compile; that is for a
        later change to settle, and this test holds the fact."""
        self.assertEqual(child("eligible", 120), {"matches": [True, True], "does not match": [False, False],
                                                  "does not end": [False, False], "does not compile": [True, True]})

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
