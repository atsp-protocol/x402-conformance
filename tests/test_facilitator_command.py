"""XC-457: x402conf facilitator, against facilitators that are served over HTTP and started by the command itself."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from unittest import mock

from tests.ports import free_port

from x402conf import eip712
from x402conf import facilitator_command as F
from x402conf import spec as S
from x402conf import svm as V
from x402conf.chain_double import CHAIN_ID, NETWORK, TOKEN, TOKEN_DOMAIN, TRANSFERS, ChainDouble
from x402conf.svm_double import SvmDouble

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOUBLE = os.path.join(ROOT, "tests", "facilitator_double.py")
ENV = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}


def cli(*args: str) -> tuple[int, str, str]:
    r = subprocess.run([sys.executable, "-m", "x402conf", "facilitator", *args], env=ENV, cwd=ROOT, capture_output=True,
                       text=True, timeout=120)
    return r.returncode, r.stdout, r.stderr


def checked(fault: str = "", log: str = "", *more: str) -> tuple[int, dict[str, Any]]:
    port = free_port()
    start = f"FAULT={fault} PORT={port} POST_LOG={shlex.quote(log)} exec {shlex.quote(sys.executable)} {shlex.quote(DOUBLE)}"
    code, out, err = cli("--start", start, "--url", f"http://127.0.0.1:{port}", *more)
    if not out:
        raise AssertionError(err)
    return code, json.loads(out)


def each(faults: Iterable[str]) -> dict[str, tuple[int, dict[str, Any]]]:
    """checked() for each fault, side by side: a run waits for seconds on purpose, and has a server and a port of its own."""
    names = list(faults)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(names, pool.map(checked, names), strict=True))


def by_id(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["check"].split()[0]: r for r in d["results"]}


def ids(d: dict[str, Any], status: str) -> set[str]:
    return {i for i, r in by_id(d).items() if r["status"] == status}


class Faults(unittest.TestCase):
    # Where one missing rule breaks two checks, both ask for that rule: an unread signature also hides a missing chain
    # id; an amount below the offer is F2's question and one of F24's; a second settlement is F3's for the same
    # payment and F4's for its nonce; and who doesn't read the network takes F14's payment and refuses F16's for
    # another reason than the network. Who doesn't read the amount takes a malformed one too (F47, a warning).
    RED = {"signer": {"F24", "F14a"}, "recipient": {"F24"}, "amount": {"F2", "F24", "F47"}, "token": {"F13"},
           "network": {"F14", "F16"}, "duplicate": {"F3", "F4"}, "binding": {"F10"}, "commits": {"F11"},
           "binds_at_verify": {"F11"},
           "looks_up_the_nonce": {"F4"},   # two payments with one nonce are under way, and the one that failed is told as paid
           "domain": {"F14a"}, "settle_ignores_offer": {"F13", "F14"}, "loose_number": {"F1"},
           # the control's own receipt is right; after it, every check that needs a settled payment hears of another one
           "one_receipt": {"F3", "F4", "F7", "F10", "F11"},
           # said before the block, and said of a transfer that failed in it (three at the same moment alone show that)
           "early": {"F43", "F44", "F5"}, "any_receipt": {"F44", "F8"},
           # on a chain that is late or fails (F5, F7, F8), and an authorization's window (F20)
           "pending_names_nothing": {"F5"}, "breaks_when_late": {"F5"}, "pending_for_ever": {"F7", "F8"},
           "failed_is_pending": {"F8"}, "failed_is_paid": {"F8"},
           "pending_sends_again": {"F7"}, "window": {"F20"}, "short_window": {"F20"},
           "payers_terms": {"F2"}, "good_status": {"F43"},
           "supported_down": {"S0"}, "bad_kinds": {"S1", "S2", "S3", "S4"}}

    def test_a_refusal_that_says_nothing_is_a_warning(self) -> None:
        code, d = checked("vague")
        self.assertEqual((code, d["verdict"], ids(d, "fail"), by_id(d)["F3a"]["severity"]), (0, "pass", {"F3a"}, "warning"))

    def test_a_price_that_the_payer_wrote_into_his_payment_is_red(self) -> None:
        good, bad = by_id(checked()[1])["F2"]["detail"], by_id(checked("payers_terms")[1])["F2"]["detail"]
        self.assertEqual({a["said"] for a in good["cases"]["his_own_terms_in_the_payment"].values()}, {"refused"})
        self.assertEqual(good["the_full_price_beside_them"]["said"], "taken")
        self.assertIn("a payment of one unit was taken for the terms that the payer wrote into it (verify, settle_alone)",
                      bad["error"])

    def test_a_service_that_breaks_on_the_payers_terms_has_refused_nothing(self) -> None:
        f2 = by_id(checked("breaks_on_a_member")[1])["F2"]
        self.assertEqual(f2["status"], "not_run", f2)
        self.assertIn("got neither a yes nor a no: verify (no answer), settle_alone (no answer)", f2["detail"]["reason"])

    def test_a_nonce_that_a_false_signature_uses_up_is_a_warning_in_f15(self) -> None:
        for fault in ("", "nonce_first"):
            with self.subTest(fault):
                code, d = checked(fault)
                f15 = by_id(d)["F15"]
                self.assertEqual((code, d["verdict"], ids(d, "fail"), f15["status"]), (0, "pass", set(), "pass"))
                self.assertEqual({a["said"] for a in f15["detail"]["after_a_false_signature"]["the_sound_one"].values()},
                                 {"refused" if fault else "taken"})
                self.assertEqual([w["check"].split()[0] for w in d.get("warnings", []) if "false" in w["warning"]
                                  or "not the payer's" in w["warning"]], ["F15"] if fault else [])

    def test_each_fault_is_red_on_its_own_check(self) -> None:
        code, d = checked()
        self.assertEqual((code, d["verdict"], ids(d, "fail"), d["complete"]), (0, "pass", set(), True))
        self.assertEqual(ids(d, "pass"), set(F.GRADED) - set(F.NOT_ON[NETWORK]))
        ran = each(self.RED)
        for fault, red in self.RED.items():
            with self.subTest(fault):
                code, d = ran[fault]
                self.assertEqual((code, d["verdict"], ids(d, "fail")), (1, "fail", red))


class OneNonce(unittest.TestCase):
    """F4: two payments with one nonce are under way, and the cheap one goes into the block."""

    def test_the_dear_one_of_two_payments_with_one_nonce_is_no_success(self) -> None:
        ran = each(("", "pending", "looks_up_the_nonce"))
        for fault in ("", "pending"):
            code, d = ran[fault]
            x = by_id(d)["F4"]["detail"]["both_under_way"]
            self.assertEqual((code, ids(d, "fail"), x["waited_for_a_block"]), (0, set(), 2), fault)
            self.assertEqual((x["cheap"]["success"], x["cheap"]["paid"], x["dear"]["success"]), (True, True, False), fault)
        code, d = ran["looks_up_the_nonce"]
        self.assertEqual((code, ids(d, "fail")), (1, {"F4"}))
        x = by_id(d)["F4"]["detail"]
        self.assertEqual((x["both_under_way"]["dear"]["success"], x["both_under_way"]["dear"]["paid"]), (True, False))
        self.assertEqual(x["both_under_way"]["dear"]["transaction"], x["both_under_way"]["cheap"]["transaction"])
        self.assertIn("the dear one was a success", x["error"])

    def test_an_error_for_the_dear_one_is_no_refusal_and_no_pass(self) -> None:
        d = by_id(checked("breaks_when_it_failed")[1])["F4"]
        self.assertEqual(d["status"], "not_run")
        self.assertIn("no plain answer", d["detail"]["reason"])


class Late(unittest.TestCase):
    """F5, F7 and F8: the chain is late for four seconds, one payment goes through then and the other fails in its block."""

    def test_a_service_that_sees_the_block_a_moment_later_is_sound_and_so_is_one_that_pays_a_higher_fee(self) -> None:
        ran = each(("looks_late", "higher_fee"))
        for fault in ran:
            code, d = ran[fault]
            self.assertEqual((code, ids(d, "fail"), d["complete"]), (0, set(), True), fault)
        d = by_id(ran["looks_late"][1])
        for cid, last in (("F7", True), ("F8", False)):
            self.assertGreaterEqual(d[cid]["detail"]["asked_while_it_caught_up"], 1, cid)
            self.assertEqual(d[cid]["detail"]["again"][0]["success"], last)
        d = by_id(ran["higher_fee"][1])["F7"]["detail"]
        self.assertEqual(d["transfers"], {"sent": 2, "went_through": 1})
        self.assertIn("sent 2 times", d["note"])

    def test_one_that_says_pending_is_asked_again_and_one_that_waits_is_no_worse(self) -> None:
        ran = each(("pending", "", "waits_long", "gives_up"))
        code, d = ran["pending"]
        self.assertEqual((code, ids(d, "fail"), d["complete"]), (0, set(), True))
        x = by_id(d)["F7"]["detail"]
        self.assertEqual((x["first"]["errorReason"], x["first"]["while_the_chain_was_late"]), ("settlement_pending", True))
        self.assertEqual([a["success"] for a in x["again"]], [True, False, False])
        self.assertEqual(x["again"][0]["transaction"], x["first"]["transaction"])
        self.assertEqual(x["transfers"], {"sent": 1, "went_through": 1})
        y = by_id(d)["F8"]["detail"]
        self.assertEqual({a["errorReason"] for a in y["again"]}, {"invalid_transaction_state"})
        self.assertEqual(y["transfers"], {"sent": 1, "went_through": 0})
        for fault in ("", "waits_long"):   # nothing is said before the block: sound as well, and told so
            code, d = ran[fault]
            self.assertEqual((code, ids(d, "fail")), (0, set()), fault)
            self.assertIn("it waited for the block", by_id(d)["F5"]["detail"]["note"])
            self.assertFalse(by_id(d)["F7"]["detail"]["first"]["while_the_chain_was_late"])
        code, d = ran["gives_up"]   # another word than pending: told, and no failure of F5
        self.assertEqual((code, by_id(d)["F5"]["status"]), (0, "pass"))
        self.assertIn("who believes it pays twice", by_id(d)["F5"]["detail"]["note"])

    def test_a_service_that_waits_ten_seconds_is_reached_with_late(self) -> None:
        # The sound one says settlement_pending after ten seconds: the run sees it wait, and with --late it hears the word.
        code, d = checked("", "", "--late", "12")
        first = by_id(d)["F5"]["detail"]["goes_through"]["first"]
        self.assertEqual((code, first["errorReason"], first["while_the_chain_was_late"]), (0, "settlement_pending", True))
        for wrong in ("0", "31", "-1", "nan"):
            code, _, err = cli("--url", "http://127.0.0.1:9", f"--late={wrong}")
            self.assertEqual(code, 2, wrong)
            self.assertIn("--late takes 1 to 30 seconds", err)

    def test_a_window_of_an_hour_is_told(self) -> None:
        d = checked()[1]
        self.assertEqual(by_id(d)["F20"]["status"], "pass")
        self.assertIn("told, not graded", by_id(d)["F20"]["detail"]["note"])


class Held(unittest.TestCase):
    """F43, F44 and F45: a chain that keeps a transfer waiting, and a body nobody sends to pay."""

    def test_success_before_the_block_is_named_with_what_became_of_it(self) -> None:
        d = by_id(checked("early")[1])
        one = d["F43"]["detail"]["answers"]
        self.assertEqual([(a["success"], a["before_a_block"]) for a in one], [(True, True)])
        self.assertIn("in no block", d["F43"]["detail"]["error"])

    def test_a_transaction_that_moved_nothing_is_no_success(self) -> None:
        """A good status and no Transfer: the sound one says no, and one that reads the status alone says yes."""
        for fault, yes in (("", False), ("good_status", True)):
            with self.subTest(fault):
                f43 = by_id(checked(fault)[1])["F43"]
                self.assertEqual((f43["detail"]["nothing_moved"]["success"], f43["status"]), (yes, "fail" if yes else "pass"))
        self.assertIn("moved no money", f43["detail"]["error"])
        self.assertEqual([a["went_through"] for a in f43["detail"]["answers"]], [True], "with the Transfer it is a success")
        broken = by_id(checked("breaks_without_a_transfer")[1])["F43"]
        self.assertEqual(broken["status"], "not_run", broken)
        self.assertIn("neither a yes nor a no", broken["detail"]["reason"])

    def test_one_payment_at_the_same_moment_is_paid_once_and_told_as_often_as_it_was_told(self) -> None:
        d = by_id(checked("any_receipt")[1])
        self.assertEqual(d["F43"]["status"], "pass", "it waits for the block; it only doesn't read how the transfer ended")
        f44 = d["F44"]["detail"]
        self.assertEqual((f44["sent"], f44["successes"], f44["transactions_named"]), (3, 3, 3))
        self.assertEqual(sum(a["went_through"] for a in f44["answers"]), 1, "the payer paid once")

    def test_the_sound_one_says_one_success_and_two_refusals(self) -> None:
        d = by_id(checked()[1])
        f44 = d["F44"]["detail"]
        self.assertEqual((f44["successes"], sorted(str(a["success"]) for a in f44["answers"])), (1, ["False", "False", "True"]))
        # 413, or, where the system throws an unread answer away with the connection (macOS), the connection cut off
        cases = list(d["F45"]["detail"]["cases"].values())
        refused = [(x["http"] == 413 or x.get("cut_off") is True, x["taken_whole"]) for x in cases]
        self.assertEqual(refused, [(True, False)] * 2, cases)
        self.assertEqual(d["F45"]["status"], "pass")

    def test_one_that_reads_a_body_of_any_size_is_warned_and_fails_nothing(self) -> None:
        code, d = checked("any_size")
        self.assertEqual((code, d["verdict"], ids(d, "fail"), by_id(d)["F45"]["severity"]), (0, "pass", {"F45"}, "warning"))
        self.assertIn("24 MiB was read to its end: /verify, /settle", by_id(d)["F45"]["detail"]["error"])

    def test_a_413_is_a_refusal_whenever_it_comes_and_silence_after_the_last_byte_is_none(self) -> None:
        """A service that throws the rest away before it answers 413, as Express does, is sound; one that takes it all and hangs
        is not."""
        code, d = checked("drains_then_413")
        self.assertEqual((code, ids(d, "fail")), (0, set()))
        said = [(x["taken_whole"], x["http"]) for x in by_id(d)["F45"]["detail"]["cases"].values()]
        self.assertEqual(said, [(True, 413)] * 2)
        code, d = checked("swallows")
        self.assertEqual((code, ids(d, "fail")), (0, {"F45"}))
        said = [(x["taken_whole"], x["http"]) for x in by_id(d)["F45"]["detail"]["cases"].values()]
        self.assertEqual(said, [(True, None)] * 2)


class Says(unittest.TestCase):
    """F46, F47 and F48: what a refusal says, and what it shows. Warnings all three."""

    def warned(self, fault: str, *others: str) -> dict[str, Any]:
        """The run ends as it would without them, unless another check has a red of its own."""
        code, d = checked(fault)
        self.assertEqual((code, d["verdict"]), (1, "fail") if others else (0, "pass"))
        return by_id(d)

    def test_the_sound_one_passes_all_three(self) -> None:
        d = by_id(checked()[1])
        self.assertEqual({d[i]["status"] for i in ("F46", "F47", "F48")}, {"pass"})
        self.assertEqual({d[i]["severity"] for i in ("F46", "F47", "F48")}, {"warning"})
        self.assertEqual({x["chain_asked"] for x in d["F47"]["detail"]["cases"].values()}, {0})
        self.assertEqual({x["http"] for x in d["F48"]["detail"]["cases"].values()}, {200, 400})

    def test_a_refusal_without_a_reason_is_warned(self) -> None:
        d = self.warned("mute", "F12", "F15", "F16")
        self.assertEqual((d["F46"]["status"], d["F47"]["status"]), ("fail", "pass"))
        self.assertEqual(d["F46"]["detail"]["error"].count("/verify"), 4)
        self.assertEqual(d["F46"]["detail"]["error"].count("/settle"), 4)

    def test_a_malformed_amount_that_reaches_the_chain_or_is_taken_is_warned(self) -> None:
        cases = self.warned("chain_first")["F47"]["detail"]["cases"].values()
        self.assertEqual({(x["refused"], x["chain_asked"]) for x in cases}, {(True, 1)})
        cases = self.warned("number_too")["F47"]["detail"]["cases"]
        self.assertEqual({k for k, x in cases.items() if not x["refused"]}, {"a_number /verify", "a_number /settle"})

    def test_a_trace_in_an_answer_is_warned_and_not_repeated(self) -> None:
        d = self.warned("shows_trace")
        self.assertEqual(d["F48"]["detail"]["cases"]["not_json /verify"]["shows"],
                         ["a stack trace", "a path of the server's own files"])
        self.assertNotIn("/srv/pay", json.dumps(d))

    def test_an_answer_that_never_came_is_no_pass(self) -> None:
        d = self.warned("hangs_up")
        self.assertEqual(d["F48"]["status"], "not_run")
        self.assertIn("no answer came to: not_json /verify, not_json /settle", d["F48"]["detail"]["reason"])

    def test_a_service_that_a_body_ended_is_f15s_to_name_and_not_graded_here(self) -> None:
        d = by_id(checked("ends_on_null")[1])
        self.assertIn("null_payment /verify", d["F15"]["detail"]["error"])
        self.assertTrue(d["F15"]["detail"]["cases"]["non_object /verify"]["why"].startswith("isValid false"))
        self.assertEqual({d[i]["status"] for i in F.LAST}, {"not_run"})
        self.assertEqual(F.LAST, F.PAID[-3:], "each is a check that needs --start")

    def test_what_is_a_trace_and_what_is_none(self) -> None:
        for text in ("Error: x\n    at f (/app/a/b.js:1:2)\n    at g (node:internal/x:3:4)",
                     "Traceback (most recent call last):",
                     'File "/app/x.py", line 7, in f', "goroutine 1 [running]:",
                     "    at Server.emit (node:events:517:28)", "\tat com.shop.Pay.check(Pay.java:41)",
                     "at parse (pay.js:3:1)", "x (file:///app/src/pay.mjs:10:2)",
                     json.dumps({"error": "boom\n    at async f (C:\\app\\pay.ts:1:2)"}), "/srv/app/pay.go:41 +0x1d"):
            with self.subTest(text):
                self.assertTrue(F.inside(text))
        for text in ("", "invalid_payload", "see https://docs.example.org/errors/pay.js:3",
                     "Unexpected token n in JSON at position 1",
                     "expected string at paymentRequirements.amount", "POST /verify at 12:30:41", "read docs/errors.md",
                     "  at port 127.0.0.1:4022", "refused\n  at line:12", "at 12:30:41", "  at node:12",
                     "the request to http://127.0.0.1:4022/verify failed"):
            with self.subTest(text):
                self.assertEqual(F.inside(text), [])


class Purse(unittest.TestCase):
    """F49: what /verify says to a payer without the money. A warning; that payment never goes to /settle."""

    def said(self, d: dict[str, Any]) -> tuple[str, str]:
        x = by_id(d)["F49"]["detail"]["cases"]
        return x["a_payer_without_the_money"]["said"], x["the_payer_with_the_money"]["said"]

    def test_the_sound_one_says_no_to_an_empty_purse_and_yes_to_a_full(self) -> None:
        code, d = checked()
        self.assertEqual((code, by_id(d)["F49"]["status"], by_id(d)["F49"]["severity"]), (0, "pass", "warning"))
        self.assertEqual((self.said(d), by_id(d)["F1"]["status"]), (("refused", "taken"), "pass"))

    def test_a_yes_to_a_payer_whose_empty_purse_was_read_is_warned(self) -> None:
        code, d = checked("empty_is_fine")
        self.assertEqual((code, d["verdict"], ids(d, "fail"), self.said(d)), (0, "pass", {"F49"}, ("taken", "taken")))
        self.assertIn("heard that the money isn't there, and said yes", by_id(d)["F49"]["detail"]["error"])

    def test_a_service_that_leaves_the_balance_to_settle_is_told_and_not_warned(self) -> None:
        code, d = checked("leaves_the_purse")
        self.assertEqual((code, ids(d, "fail"), d["complete"], self.said(d)), (0, set(), True, ("taken", "taken")))
        self.assertIn("it is left to /settle", by_id(d)["F49"]["detail"]["note"])

    def test_nothing_of_it_goes_to_settle_and_who_refuses_everybody_has_shown_nothing(self) -> None:
        asked: list[str] = []

        def ask(path: str, *_: Any) -> dict[str, Any]:
            asked.append(path)
            return {"said": says[len(asked) - 1]}

        with ChainDouble() as chain:
            wire = F.Wire("http://127.0.0.1:9", chain, 1)
            wire.ask = ask   # type: ignore[method-assign]
            says = ["refused", "taken"]
            self.assertTrue(F.Run(wire, F.Payer()).f49()[0])
            self.assertEqual(asked, ["/verify", "/verify"])
            for said, why in ((["refused", "refused"], "proves nothing"), (["broken", "taken"], "no plain answer")):
                asked, says = [], said
                with self.assertRaisesRegex(F.NotRun, why):
                    F.Run(wire, F.Payer()).f49()


class Nonsense(unittest.TestCase):
    """What a service answers may be nonsense. It ends no run: a check says pass, fail, or why it can't be graded."""
    DEEP = "[" * 100000
    VALUES = ("null", "-1", "1e999", "NaN", "9" * 5000, '"' + "9" * 5000 + '"', '""', "[]", '{"a": [1]}', "true",
              "[" * 900 + "]" * 900, DEEP)

    def test_an_answer_of_nonsense_ends_no_check_that_reads_it(self) -> None:
        body = [b""]

        class Says(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                self.rfile.read(int(self.headers["content-length"]))
                self.send_response(200)
                self.send_header("content-length", str(len(body[0])))
                self.end_headers()
                self.wfile.write(body[0])

        with ThreadingHTTPServer(("127.0.0.1", 0), Says) as server, ChainDouble(beside := SvmDouble()) as chain:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            wire = F.Wire(f"http://127.0.0.1:{server.server_port}", chain, 5)
            solana = F.SvmPayer(beside, V.b58encode(V.public(V.throwaway_key())))
            runs = F.Run(wire, F.Payer()), F.Run(wire.beside(beside), solana)
            for run in runs:
                run.w.chain.asked_about.add(run.w.chain.name(run.p.address))   # type: ignore[union-attr]
            whole = [v.encode() for v in self.VALUES]
            form = '{"isValid": %s, "success": %s, "invalidReason": %s, "errorReason": %s, "transaction": %s}'
            inside = [(form % (a, a, v, v, v)).encode() for v in self.VALUES for a in ("true", "false", v)]
            for body[0] in (*whole, *inside, b"\xff\xfe", b""):
                for run in runs:
                    for cid in ("f3", "f44", "f49"):
                        with self.subTest(body=body[0][:60], check=cid, on=run.offer["network"]):
                            try:
                                ok, detail = getattr(run, cid)()
                            except F.NotRun as e:
                                self.assertTrue(str(e))
                                continue
                            self.assertIsInstance(ok, bool)
                            json.loads(json.dumps(detail, allow_nan=False))
                            self.assertFalse(ok and cid == "f3", "nothing was settled")

    def test_a_fee_payer_of_nonsense_is_none(self) -> None:
        for kinds in (5, "x", None, {}, [None, 7, {"scheme": "exact", "network": F.SVM_NETWORK, "extra": 3}],
                      *([{"scheme": "exact", "network": F.SVM_NETWORK, "extra": {"feePayer": who}}]
                        for who in (None, 7, "", "0OIl", "1" * 10**6, "z" * 10**6, ["x"]))):
            wire = F.Wire("http://127.0.0.1:9", None, 1)
            wire.get = lambda path, kinds=kinds: (200, {"kinds": kinds})   # type: ignore[method-assign, misc]
            self.assertIsNone(F.fee_payer(wire), str(kinds)[:80])


class Control(unittest.TestCase):
    def not_graded(self, code: int, d: dict[str, Any]) -> None:
        self.assertEqual((code, d["verdict"], d["complete"], ids(d, "pass")), (2, "not_graded", False, set()))

    def test_one_that_refuses_everything_is_not_graded(self) -> None:
        code, d = checked("refuses_all")
        self.not_graded(code, d)
        self.assertIn("a refusal proves nothing", d["control"]["reason"])

    def test_one_that_only_says_it_settled_is_not_graded(self) -> None:
        code, d = checked("lies")
        self.not_graded(code, d)
        self.assertIn("never got a transaction of that name", d["control"]["reason"])

    def test_one_on_another_chain_is_not_graded_and_never_asked_to_settle(self) -> None:
        for fault in ("empty_purse", "elsewhere"):
            with self.subTest(fault), tempfile.TemporaryDirectory() as t:
                log = os.path.join(t, "posts")
                code, d = checked(fault, log)
                self.not_graded(code, d)
                self.assertIn("X402_RPC_URL", d["next"])
                with open(log, encoding="utf-8") as f:
                    asked = f.read().split()
                self.assertIn("/verify", asked)
                self.assertNotIn("/settle", asked)

    def test_one_that_never_starts_is_not_graded(self) -> None:
        code, out, _ = cli("--start", "exit 3", "--url", f"http://127.0.0.1:{free_port()}")
        self.not_graded(code, json.loads(out))
        d = F.run(f"http://127.0.0.1:{free_port()}", "exec sleep 30", wait=0.5)
        self.assertIn("nobody answered", d["error"])
        self.assertEqual({r["status"] for r in d["checks"]}, {"not_run"})


class Reach(unittest.TestCase):
    def test_another_host_is_refused_before_anything_is_sent(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            mark = os.path.join(t, "started")
            for url in ("http://192.0.2.1:4022", "http://localhost:4022", "http://example.com:4022", "https://127.0.0.1:4022",
                        "http://0.0.0.0:4022", "http://127.0.0.1@192.0.2.1:4022", "http://127.0.0.1"):
                with self.subTest(url):
                    code, out, err = cli("--start", f"touch {shlex.quote(mark)}", "--url", url)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn("on this machine", err)
                    self.assertFalse(os.path.exists(mark))
        for url in ("http://127.0.0.1:4022", "http://127.9.9.9:4022", "http://[::1]:4022"):
            F.target(url)

    def test_main_networks_alone_get_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            log = os.path.join(t, "posts")
            code, d = checked("main_only", log)
            self.assertEqual((code, d["verdict"]), (2, "not_graded"))
            self.assertFalse(os.path.exists(log))
            checked("", log)   # the same server writes down what it does get
            self.assertTrue(os.path.getsize(log))


class Answers(unittest.TestCase):
    def test_an_error_html_and_a_death_are_fails(self) -> None:
        for fault, (code, d) in each(("error", "html", "dies")).items():
            with self.subTest(fault):
                self.assertEqual((code, d["verdict"]), (1, "fail"))
                # F16 comes after F15: a service that has ended by then is not blamed twice
                red = {"F1", "F2", "F13", "F14", "F15", "F24"} | ({"F16"} if fault != "dies" else set())
                self.assertLessEqual(red, ids(d, "fail"))
                self.assertEqual("F16" in ids(d, "not_run"), fault == "dies")

    def test_a_key_a_pace_or_an_unknown_call_is_not_run_and_says_what_is_needed(self) -> None:
        for fault, needs in (("wants_key", "key"), ("wants_pace", "pace"), ("unknown_call", "eth_madeUpCall")):
            with self.subTest(fault):
                _, d = checked(fault)
                self.assertEqual(ids(d, "fail"), set())
                for i in ("F1", "F2", "F13", "F24"):
                    self.assertEqual(by_id(d)[i]["status"], "not_run")
                    self.assertIn(needs, by_id(d)[i]["detail"]["reason"])
                if fault == "unknown_call":   # signed so: no failure; but it says that these were no pass
                    self.assertEqual((d["verdict"], d["complete"]), ("pass", False))
                    self.assertRegex(d["next"], r"not graded, and no pass: .*F1, F2.*F24")

    def test_the_same_transaction_again_is_told_and_not_failed(self) -> None:
        ran = each(("tells_again", "shares_its_answer", "", "pending"))
        for fault, want in (("tells_again", {"F3": 2}), ("shares_its_answer", {"F3": 2, "F44": 3}), ("", {}), ("pending", {})):
            with self.subTest(fault or "sound"):
                code, d = ran[fault]
                self.assertEqual((code, d["verdict"], ids(d, "fail"), d["complete"]), (0, "pass", set(), True))
                self.assertEqual([(w["check"], w["warning"]) for w in d.get("warnings", [])],
                                 [(i, F.told_again(n)) for i, n in want.items()])
                for i in want:
                    self.assertEqual((by_id(d)[i]["status"], by_id(d)[i]["severity"]), ("pass", "error"))
        said = F.told_again(2)
        for part in ("told as paid 2 times with one transaction", "the payer paid once", "scheme_exact.md:41",
                     "MUST produce a settlement failure, never a success", "should say so in it"):
            self.assertIn(part, said.replace("The payer", "the payer"))

    def test_who_answers_everything_with_an_error_or_with_nothing_gets_no_pass(self) -> None:
        faults = [f"{of}_{what}" for of in ("everything", "payments") for what in ("404", "500", "429", "200")]
        faults.append("payments_silence")
        for fault, (code, d) in each(faults).items():
            with self.subTest(fault):
                self.assertNotEqual((code, d["complete"]), (0, True))
                for i in ("F3", "F44", "F49"):
                    self.assertEqual(by_id(d)[i]["status"], "not_run", i)
                    self.assertTrue(by_id(d)[i]["detail"]["reason"], i)

    def test_a_service_that_refuses_with_a_4xx_and_says_so_in_its_body_is_sound(self) -> None:
        """A well-formed payment that it refuses, a second one of the same above all. A body without form is F15's."""
        statuses = ("409", "404", "410", "412")
        ran = each([f"says_no_{x}" for x in (*statuses, "500")])
        for status in statuses:
            code, d = ran[f"says_no_{status}"]
            with self.subTest(status):
                self.assertEqual((code, ids(d, "fail"), d["complete"]), (0, set(), True))
                self.assertEqual(ids(d, "not_run"), ids(checked()[1], "not_run"))
        self.assertNotEqual(ran["says_no_500"][0], 0, "a 500 that says no in its body is an error and no refusal")
        for i in ("F3", "F44"):
            self.assertEqual(by_id(ran["says_no_500"][1])[i]["status"], "not_run", i)

    def test_which_statuses_can_say_no(self) -> None:
        asked = (None, 0, 200, 201, 302, 400, 401, 402, 403, 404, 408, 409, 410, 422, 425, 429, 500, 503)
        self.assertEqual([x for x in asked if F.says_no(x)], [200, 400, 402, 404, 409, 410, 422])

    # The last step alone: the second /settle, a copy, the payer without the money. The yes before it is sound.
    def no_plain_refusal(self) -> dict[str, dict[str, Any]]:
        if not self.LAST:
            ran = each(f"refuses_with_{x}" for x in ("408", "409", "425", "429", "500", "503", "nothing"))
            self.LAST.update({fault: by_id(d) for fault, (_, d) in ran.items()})
        return self.LAST

    LAST: dict[str, dict[str, Any]] = {}

    def test_f3_takes_no_error_and_no_silence_for_a_refusal(self) -> None:
        for fault, d in self.no_plain_refusal().items():
            with self.subTest(fault):
                self.assertEqual(d["F3"]["status"], "not_run")
                self.assertIn("slower pace" if fault.endswith("429") else "neither yes nor no", d["F3"]["detail"]["reason"])

    def test_f3_looks_at_the_chain_and_at_a_yes_before_it_calls_an_answer_none(self) -> None:
        with ChainDouble() as chain:
            wire = F.Wire("http://127.0.0.1:9", chain, 1)
            payer = F.Payer()
            chain.asked_about.add(chain.name(payer.address))
            taken = {"said": "taken", "transaction": "0x01", "success": True}
            for second, moved, want in (({"said": "broken", "success": None, "why": "HTTP 503"}, 2, "moved 2 times on the"),
                                        ({"said": "broken", "success": True, "why": F.NOT_SENT}, 1, None)):
                said = iter((taken, {**second, "transaction": None}))
                wire.ask = lambda *_, said=said: next(said)   # type: ignore[method-assign]
                with mock.patch.object(chain, "transfers", lambda _, n=moved: {"sent": n, "went_through": n}):
                    ok, detail = F.Run(wire, payer).f3()
                self.assertFalse(ok, "a second transfer, or a second yes, is a fault behind any answer")
                if want:
                    self.assertIn(want, detail["error"])

    def test_f44_takes_no_error_and_no_silence_for_a_refusal(self) -> None:
        for fault, d in self.no_plain_refusal().items():
            with self.subTest(fault):
                self.assertEqual(d["F44"]["status"], "not_run")
                self.assertIn("slower pace" if fault.endswith("429") else "no plain answer came to 2 of the 3 copies",
                              d["F44"]["detail"]["reason"])

    def test_f49_takes_no_error_and_no_silence_for_a_refusal(self) -> None:
        for fault, d in self.no_plain_refusal().items():
            with self.subTest(fault):
                self.assertEqual(d["F49"]["status"], "not_run")
                self.assertIn("slower pace" if fault.endswith("429") else "no plain answer", d["F49"]["detail"]["reason"])

    def test_with_two_chains_the_warning_of_one_is_not_lost(self) -> None:
        def row(**detail: str) -> dict[str, Any]:
            return {"check": "F3 x", "pass": True, "status": "pass", "severity": "error", "detail": detail}
        both = F.together({"eip155:84532": row(warning="look"), F.SVM_NETWORK: row()})
        self.assertEqual((both["status"], both["detail"]["warning"]), ("pass", "on eip155:84532: look"))
        self.assertNotIn("error", both["detail"])
        alone = row(warning="look")
        self.assertIs(F.together({"eip155:84532": alone}), alone)


class Chain(unittest.TestCase):
    def test_the_token_refuses_what_the_contract_refuses(self) -> None:
        payer, other = eip712.throwaway_key(), eip712.throwaway_key()
        me, now = eip712.key_address(payer), int(time.time())
        head = next(k for k, form in TRANSFERS.items() if form == "vrs")

        def call(by: int = payer, value: int = 10, after: int = now - 5, before: int = now + 60,
                 nonce: int = 1) -> dict[str, Any]:
            m = {"from": me, "to": F.PAY_TO, "value": value, "validAfter": after, "validBefore": before,
                 "nonce": f"0x{nonce:064x}"}
            domain = dict(TOKEN_DOMAIN, chainId=CHAIN_ID, verifyingContract=TOKEN)
            s = bytes.fromhex(eip712.sign_digest(by, eip712.transfer_digest(domain, m))[2:])
            words = [int(me, 16), int(F.PAY_TO, 16), value, after, before, nonce, s[64]]
            data = "0x" + head + "".join(f"{w:064x}" for w in words) + s[:64].hex()
            return chain.answer({"id": 1, "method": "eth_call", "params": [{"to": TOKEN, "data": data}, "latest"]})

        with ChainDouble() as chain:
            chain.fund(me, 100)
            self.assertEqual(call()["result"], "0x")
            chain.used.add((me.lower(), f"0x{2:064x}"))
            for why, answer in (("expired", call(before=now - 1)), ("not yet valid", call(after=now + 50)),
                                ("used", call(nonce=2)),
                                ("invalid signature", call(by=other)), ("exceeds balance", call(value=101))):
                with self.subTest(why):
                    self.assertIn(why, answer["error"]["message"])


class Result(unittest.TestCase):
    def test_every_s_and_f_check_stands_once_and_not_run_says_why(self) -> None:
        with open(os.path.join(ROOT, "corpus", "report.schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        for fault in ("", "refuses_all"):
            _, d = checked(fault)
            self.assertEqual([r["check"].split()[0] for r in d["results"]], [i for i in S.CATALOG if i[0] in "SF"])
            self.assertLessEqual(set(schema["required"]), set(d))
            self.assertIn(d["kind"], schema["properties"]["kind"]["enum"])
            self.assertIn(f"--url {d['target']}", d["repeat"])
            for i, r in by_id(d).items():
                self.assertIn(r["status"], ("pass", "fail", "not_run"))
                if r["status"] == "not_run":
                    self.assertTrue(r["detail"]["reason"], i)
            self.assertIn(F.LATER, by_id(d)["F23"]["detail"]["reason"])

    def test_no_key_and_no_signature_stand_in_it(self) -> None:
        for fault in ("", "signer"):
            text = json.dumps(checked(fault)[1])
            self.assertIsNone(re.search(r"0x[0-9a-fA-F]{128,}", text))
            self.assertNotIn('"signature"', text)
            # 32 bytes: a transaction of the stand-in, and nothing else
            named = set(re.findall(r'"transaction": "(0x[0-9a-f]{64})"', text))
            self.assertEqual(set(re.findall(r"(?<![0-9a-f])(0x[0-9a-f]{64})(?![0-9a-f])", text)) - named, set())



class Texts(unittest.TestCase):
    def test_the_list_is_what_a_run_grades(self) -> None:
        code, out, err = cli("--list-checks")
        self.assertEqual(code, 0, err)
        listed = {c["id"] for c in json.loads(out)["checks"]}
        self.assertEqual(listed, set(F.GRADED))
        self.assertEqual(ids(checked()[1], "pass"), listed - set(F.NOT_ON[NETWORK]))

    def test_the_page_the_help_and_the_agents_path_say_it(self) -> None:
        def text(path: str) -> str:
            with open(os.path.join(ROOT, path), encoding="utf-8") as f:
                return " ".join(f.read().split())

        page = text("docs/USING.md")
        begin, end = "## Check your facilitator on your own machine", "## Check your client from the command line"
        page = page[page.index(begin):page.index(end)]
        index = next(c for c in json.loads(text("agent/index.json"))["start_here"] if c["for"] == "facilitator")["use"]
        for name, said in (("page", page), ("help", " ".join(cli("--help")[1].split())), ("agent/index.json", index),
                           ("llms.txt", text("docs/site/llms.txt"))):
            with self.subTest(name):
                self.assertIn(F.LATER, said)
                self.assertRegex(said, r"[Nn]othing is paid")
                self.assertIn("X402_RPC_URL", said)
                self.assertRegex(said, r"facilitator --start")
        for shown in ("signed by somebody else", "over `/verify` and `/settle`", "issues/4696", "another host is refused"):
            self.assertIn(shown, page)


if __name__ == "__main__":
    unittest.main()
