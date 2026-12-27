"""`x402conf facilitator` on Solana devnet: the arithmetic it pays with, the stand-in for the chain, and one fault at a time."""

from __future__ import annotations

import base64
import json
import os
import shlex
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from tests.test_facilitator_command import ROOT, by_id, cli, free_port, ids

from x402conf import facilitator_command as F
from x402conf import svm as V
from x402conf.svm_double import NETWORK, TOKEN, SvmDouble, Wire, mark, wire_of

DOUBLE = os.path.join(ROOT, "tests", "facilitator_svm_double.py")


def checked(fault: str = "") -> tuple[int, dict[str, Any]]:
    port = free_port()
    start = f"FAULT={fault} PORT={port} exec {shlex.quote(sys.executable)} {shlex.quote(DOUBLE)}"
    code, out, err = cli("--start", start, "--url", f"http://127.0.0.1:{port}")
    if not out:
        raise AssertionError(err)
    return code, json.loads(out)


class Arithmetic(unittest.TestCase):
    # RFC 8032, 7.1: seed, public key, message, signature
    KNOWN = (("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
              "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
              "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655"
              "141438e7a100b"),
             ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
              "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
              "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc02"
              "7beceea1ec40a"))

    def test_the_signatures_are_the_ones_of_the_rfc(self) -> None:
        for seed, key, message, signature in self.KNOWN:
            s, m = bytes.fromhex(seed), bytes.fromhex(message)
            self.assertEqual((V.public(s).hex(), V.sign(s, m).hex()), (key, signature))
            self.assertTrue(V.verify(bytes.fromhex(key), m, bytes.fromhex(signature)))
            self.assertFalse(V.verify(bytes.fromhex(key), m + b"x", bytes.fromhex(signature)))
            self.assertFalse(V.verify(bytes.fromhex(key), m, bytes.fromhex(signature)[:-1] + b"\xff"))

    def test_addresses_and_the_transaction_are_solanas(self) -> None:
        # the token account by the published packages (findAssociatedTokenPda of @solana-program/token 0.x), 25 Dec 2026
        self.assertEqual(V.token_account("2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4", TOKEN),
                         "A6cvo72FWB5PKDznP79KJv64DbT1aw7YbEfCm4AALHg8")
        for raw in (b"", b"\0\0\1", bytes(range(32))):
            self.assertEqual(V.b58decode(V.b58encode(raw)), raw)
        fee, seed, to = V.throwaway_key(), V.throwaway_key(), V.b58encode(V.public(V.throwaway_key()))
        text = V.payment(V.b58encode(V.public(fee)), seed, seed, TOKEN, to, 10000, V.b58encode(b"\7" * 32))
        w = wire_of(text)
        self.assertEqual((w.signers, w.read_signers, w.read_only, len(w.keys), len(w.instructions)), (2, 1, 4, 8, 4))
        self.assertEqual(w.signatures[0], b"\0" * 64)
        self.assertFalse(w.signed())   # the fee payer's is missing
        whole = V.short(2) + V.sign(fee, w.message) + w.signatures[1] + w.message
        self.assertTrue(Wire(whole).signed())
        for bad in (whole[:-1], whole + b"\0", whole[:70]):
            with self.assertRaises((ValueError, IndexError)):
                Wire(bad)


class Chain(unittest.TestCase):
    def test_the_stand_in_moves_money_once_and_only_for_who_signed(self) -> None:
        chain = SvmDouble()
        self.addCleanup(chain._server.server_close)
        fee, seed, to = V.throwaway_key(), V.throwaway_key(), V.b58encode(V.public(V.throwaway_key()))
        payer = V.b58encode(V.public(seed))
        chain.fund(payer, 15000)
        chain.owner_of(to)

        def whole(**more: Any) -> str:
            w = wire_of(V.payment(V.b58encode(V.public(fee)), seed, more.pop("by", seed), TOKEN, to, 10000, chain.hashes[-1],
                                  **more))
            signed = V.sign(fee, w.message) + b"".join(w.signatures[1:])
            return base64.b64encode(V.short(len(w.signatures)) + signed + w.message).decode()

        def ask(method: str, *params: Any) -> Any:
            return chain.answer({"id": 1, "method": method, "params": list(params)})
        one = whole()
        self.assertIsNone(ask("simulateTransaction", one, {})["result"]["value"]["err"])
        tx = ask("sendTransaction", one, {"skipPreflight": True})["result"]
        self.assertEqual((chain.purses[V.token_account(payer, TOKEN)], chain.purses[V.token_account(to, TOKEN)]), (5000, 10000))
        self.assertEqual(ask("sendTransaction", one, {"skipPreflight": True})["result"], tx)   # the same again: nothing moves
        self.assertEqual(chain.purses[V.token_account(to, TOKEN)], 10000)
        self.assertEqual(ask("simulateTransaction", one, {})["result"]["value"]["err"], "AlreadyProcessed")
        self.assertEqual(ask("getSignatureStatuses", [tx, "1" * 64])["result"]["value"][1], None)
        self.assertIn("error", ask("sendTransaction", whole(by=V.throwaway_key()), {}))        # not signed by the payer
        two = whole()
        poor = {"InstructionError": [2, {"Custom": 1}]}
        self.assertEqual(ask("simulateTransaction", two, {})["result"]["value"]["err"], poor)
        late = ask("sendTransaction", two, {"skipPreflight": True})["result"]                   # it lands, and fails there
        self.assertEqual(ask("getSignatureStatuses", [late])["result"]["value"][0]["err"], poor)
        # held: no status until it is let go
        chain.fund(payer, 10000)
        chain.hold()
        three = whole()
        name = mark({"payload": {"transaction": three}})
        held = ask("sendTransaction", three, {"skipPreflight": True})["result"]
        self.assertEqual((ask("getSignatureStatuses", [held])["result"]["value"], chain.waits(name)), ([None], 1))
        chain.release()
        self.assertEqual(ask("getSignatureStatuses", [held])["result"]["value"][0]["err"], None)
        self.assertEqual(chain.transfers(name), {"sent": 1, "went_through": 1})
        # an approval in the transfer's place: one byte is another, it goes through, and nothing moves
        chain.fund(payer, 10000)
        accounts = V.token_account(payer, TOKEN), TOKEN, V.token_account(to, TOKEN), payer
        (_, same, moves), (_, also, approves) = V.transfer(*accounts, 10000), V.approve(*accounts, 10000)
        self.assertEqual((same, moves[1:], moves[0], approves[0]), (also, approves[1:], 12, 13))
        purses, approval = dict(chain.purses), whole(instead=[V.approve(*accounts, 10000)])
        self.assertIsNone(ask("simulateTransaction", approval, {})["result"]["value"]["err"])
        tx = ask("sendTransaction", approval, {})["result"]
        self.assertIsNone(ask("getSignatureStatuses", [tx])["result"]["value"][0]["err"])
        self.assertEqual((chain.purses, chain.sent[tx]["moves"], chain.sent[tx]["value"]), (purses, [], 0))
        forged = whole(instead=[V.approve(V.token_account(to, TOKEN), TOKEN, accounts[0], to, 1)])   # not the owner's word
        self.assertEqual(ask("simulateTransaction", forged, {})["result"]["value"]["err"],
                         {"InstructionError": [2, {"Custom": 4}]})
        for cut in (b"\x0c", b"\x0c\1", b"\x0d" + b"\xff" * 8):   # an amount that isn't whole ends nothing
            short = whole(instead=[(V.TOKEN_PROGRAM, list(accounts), cut)])
            self.assertEqual(ask("simulateTransaction", short, {})["result"]["value"]["err"],
                             {"InstructionError": [2, "InvalidInstructionData"]})
        most = whole(instead=[V.transfer(*accounts, 2**64 - 1)])
        self.assertEqual(ask("simulateTransaction", most, {})["result"]["value"]["err"], poor)
        self.assertIn("error", ask("getProgramAccounts", "x"))
        self.assertEqual(chain.unknown, ["getProgramAccounts"])


class Faults(unittest.TestCase):
    # Who reads neither the signature nor the mint takes a token that isn't there as well (F12), and
    # hears of an empty purse without a word (F49).
    # An amount, a mint or a recipient that nobody holds against the offer is F24's question, and one of F2's and F13's.
    RED = {"signer": {"F12", "F24", "F49"}, "recipient": {"F24"}, "amount": {"F2", "F24"},
           "token": {"F12", "F13", "F24", "F49"},
           "two_transfers": {"F21"}, "no_transfer": {"F21"}, "any_instruction": {"F21"}, "fee_payer": {"F22"},
           "more_signers": {"F22"},
           "tells_again": {"F3"}, "shares_its_answer": {"F3", "F44"},
           "early": {"F43", "F5"}, "names_nothing": {"F5"}, "pending_for_ever": {"F7", "F8"}, "failed_is_paid": {"F8"},
           # a warning alone: the run ends with 0
           "empty_is_fine": {"F49"}}

    def test_the_sound_one_passes_and_each_fault_is_red_on_its_own_check(self) -> None:
        names = ["", "pending", "leaves_the_purse", *self.RED]
        with ThreadPoolExecutor(max_workers=6) as pool:
            ran = dict(zip(names, pool.map(checked, names), strict=True))
        want = {i for i in F.GRADED if i not in F.NOT_ON[NETWORK]}
        for sound in ("", "pending", "leaves_the_purse"):
            with self.subTest(sound or "sound"):
                code, d = ran[sound]
                self.assertEqual((code, ids(d, "fail"), d["verdict"], d["complete"]), (0, set(), "pass", True))
                self.assertLessEqual(want - {"F3a"}, ids(d, "pass"))
        self.assertIn("left to /settle", by_id(ran["leaves_the_purse"][1])["F49"]["detail"]["note"])
        for i, why in F.NOT_ON[NETWORK].items():
            self.assertEqual((by_id(ran[""][1])[i]["status"], by_id(ran[""][1])[i]["detail"]["reason"]), ("not_run", why))
        self.assertEqual(by_id(ran["pending"][1])["F7"]["detail"]["first"]["errorReason"], "settlement_pending")
        for fault, red in self.RED.items():
            with self.subTest(fault):
                code, d = ran[fault]
                self.assertEqual((code, ids(d, "fail")), (0 if red == {"F49"} else 1, red))
                self.assertLessEqual(want - {"F3a"}, ids(d, "pass") | ids(d, "fail"), "a check that fell out is no pass")
        seen = by_id(ran["fee_payer"][1])["F22"]["detail"]["cases"]
        self.assertEqual({k: x["verify"]["said"] for k, x in seen.items()}, {
            "the_fee_payers_own_tokens": "taken", "the_fee_payers_own_sol": "taken", "the_fee_payer_in_an_instruction": "taken",
            "one_signer_more": "refused"})

        # an approval in the transfer's place. The sound transfer beside it differs in that one byte, and is taken
        for fault, said in (("", "refused"), ("any_instruction", "taken")):
            f21 = by_id(ran[fault][1])["F21"]["detail"]
            self.assertEqual(f21["cases"]["approval_for_a_transfer"]["verify"]["said"], said, fault)
            self.assertEqual([f21["sound_beside"][at]["said"] for at in ("verify", "settle_alone")], ["taken", "taken"], fault)
        got = ran["any_instruction"][1]
        self.assertEqual(by_id(got)["F21"]["detail"]["error"],
                         "not refused: approval_for_a_transfer (verify), approval_for_a_transfer (settle_alone)")

    def test_a_second_success_for_one_payment_fails_though_it_names_the_same_transaction(self) -> None:
        with ThreadPoolExecutor(max_workers=3) as pool:
            sound, pending, shares = pool.map(checked, ("", "pending", "shares_its_answer"))
        d = by_id(shares[1])
        for cid, said in (("F3", "the same payment settled a second time"), ("F44", "was a success 3 times")):
            self.assertIn(said, d[cid]["detail"]["error"])
        f3, f44 = d["F3"]["detail"], d["F44"]["detail"]
        self.assertEqual((f3["second"]["said"], f3["second"]["transaction"]), ("taken", f3["first"]["transaction"]))
        self.assertEqual((f44["sent"], f44["successes"], f44["transactions_named"]), (1, 3, 1))
        # one payment settles once, a fresh one after it settles too, and a payment that was pending gets its result
        for code, run in (sound, pending):
            d = by_id(run)
            self.assertEqual((code, d["F3"]["status"], d["F44"]["status"], d["F7"]["status"]), (0, *["pass"] * 3))
            self.assertEqual(d["F3"]["detail"]["second"]["errorReason"], "duplicate_settlement")
            self.assertEqual(d["F10"]["detail"]["settled"]["said"], "taken")
        d = by_id(pending[1])["F7"]["detail"]
        self.assertEqual((d["first"]["errorReason"], d["again"][0]["success"], d["again"][0]["transaction"]),
                         ("settlement_pending", True, d["first"]["transaction"]))

    def test_who_refuses_the_sound_transfer_as_well_has_not_shown_that_it_knows_an_approval(self) -> None:
        chain = SvmDouble()
        self.addCleanup(chain._server.server_close)
        payer = F.SvmPayer(chain, V.b58encode(V.public(V.throwaway_key())))
        chain.asked_about.add(payer.address)
        wire = F.Wire("http://127.0.0.1:9", chain, 1)
        wire.ask = lambda *_: {"said": "refused"}   # type: ignore[method-assign]
        with self.assertRaisesRegex(F.NotRun, "a sound transfer was not accepted"):
            F.Run(wire, payer).f21()

    def test_without_a_fee_payer_nothing_is_graded_and_it_says_so(self) -> None:
        code, d = checked("no_fee_payer")
        self.assertIn("names no extra.feePayer", json.dumps(d["control"]))
        self.assertNotIn("F1", ids(d, "pass"))
        self.assertNotEqual((code, d["complete"]), (0, True))


if __name__ == "__main__":
    unittest.main()
