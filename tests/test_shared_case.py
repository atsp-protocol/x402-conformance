"""XC-445: a case that somebody shares holds what the suite wrote, and of everything else its kind and its length."""
import base64
import copy
import json
import re
import unittest
import urllib.parse
from pathlib import Path

from x402conf import cli as C

ROOT = Path(__file__).resolve().parent.parent
WORD = "zebrafish-7Q"
B64 = base64.b64encode(json.dumps({"payer": "0x" + "ab" * 20, "note": WORD}).encode()).decode()
HIDDEN = (WORD, "sk_live", "/srv/", B64, B64[:24], "ab" * 20)
# shapes that a list of words could let through: a card, a phone, a code, a price, a key in pairs, our own words shouted
SHAPES = ("4111 1111 1111 1111", "+41 79 555 01 23", "48213", "1234.56", "c1:f2:a0:b2:c3:f4", "10.0.0.5", "1984-03-12",
          "SECRET KEY")


def planted(word: str = WORD) -> dict:
    return {"http": 500, "body": f"<h1>Error at /srv/{word}/app.py token=sk_live_{word}</h1>", "body_excerpt": word,
            "header": B64, "payment_response": B64, word: 1, "X-" + word: {"value": word},
            "error": f"raised ValueError: {word}", "why": f"isValid false, {word}", "reason": word, "invalidReason": word,
            "note": f'the server said "{word} is broken" and answered 402', "outcome": f"asked to pay again `{word}`",
            "problems": [f"the server answered {word} to an unpaid request",
                         {"index": 0, "scheme": word, "extra": {word: word}}],
            "location": f"https://{word}.example.com/x", "url": f"http://127.0.0.1/{word}?key={word}", "payTo": word}


def report(detail: object, **over: object) -> dict:
    return {"schema": "x402-conformance.report/1", "tool": "x402-conformance", "version": "2.1.0", "via": "cli-py",
            "kind": "resource-server", "target": f"https://{WORD}.example.com/a?b={WORD}",
            "results": [{"check": f"R14 {WORD}", "pass": False, "status": "fail", "severity": "error", "detail": detail}],
            "summary": {"checks": 1, "failed": 1, "failed_ids": ["R14"], "unsupported": False}, **over}


def shared() -> tuple[dict, dict]:
    d = json.loads((ROOT / "corpus/fixtures/shared-input.json").read_text(encoding="utf-8"))
    return d["report"], d["stack"]


class Planted(unittest.TestCase):
    def test_no_planted_word_is_in_the_case(self) -> None:
        text = json.dumps(C.anonymise(report(planted())), ensure_ascii=False)
        for h in HIDDEN:
            self.assertNotIn(h, text)
        for s in SHAPES:
            got = json.dumps(C.anonymise(report(planted(s)))["results"][0]["detail"], ensure_ascii=False)
            self.assertNotIn(s, got)

    def test_no_planted_word_is_in_the_link(self) -> None:
        for s in (WORD, *SHAPES):
            link = urllib.parse.unquote_plus(C.share_url(C.anonymise(report(planted(s)))) or "")
            self.assertIn("template=corpus-case.yml", link)
            for h in (*HIDDEN, s):
                self.assertNotIn(h, link)

    def test_base64_is_not_a_way_round(self) -> None:
        for where in ("header", "error", "reason", "body", "payment_response", B64):
            text = json.dumps(C.anonymise(report({where: B64, "problems": [f"it sent {B64}", B64]})))
            self.assertNotIn(B64[:16], text)
            self.assertNotIn(B64[-16:], text)


class Sharer(unittest.TestCase):
    def test_no_planted_word_of_the_stack_is_in_the_case_or_the_link(self) -> None:
        plants = ("https://shop.example.com/x", "/srv/app/main.py", "0x" + "ab" * 20, "my shop runs hono on aws", "10.0.0.5",
                  "shop.example.com")
        for p in plants:
            members = ("framework", "sdk", "sdk_version", "network", "language", "extra")
            case = C.anonymise(report({}), dict.fromkeys(members, p))
            self.assertEqual(set(case["stack"].values()), {f"<text, {len(p)} characters>"})
            self.assertNotIn(p, urllib.parse.unquote_plus(C.share_url(case) or ""))
        kept = {"framework": "next.js 15.1.0", "sdk": "@x402/hono", "sdk_version": "2.35.0-rc.1",
                "network": "eip155:84532", "language": "Go"}
        self.assertEqual(C.anonymise(report({}), kept)["stack"], kept)

    def test_a_report_with_an_unknown_member_is_refused_without_its_value(self) -> None:
        bad = {"version": report({}, version=WORD), "entry point": report({}, via=WORD), "kind": report({}, kind=WORD)}
        for name, member in (("status", "status"), ("severity", "severity"), ("id of one of its checks", "check")):
            bad[name] = report({})
            bad[name]["results"][0][member] = WORD
        bad["id"] = report({}, summary={"failed_ids": [WORD]})
        for name, r in bad.items():
            with self.subTest(name), self.assertRaises(C.NotACase) as said:
                C.anonymise(r)
            self.assertIn(name, str(said.exception))
            self.assertNotIn(WORD, str(said.exception))

    def test_a_report_of_an_older_release_still_makes_a_case(self) -> None:
        old = report({"served": 8}, version="2.0.0", summary={"checks": 1, "failed": 1, "failed_ids": ["R28"]})
        old["results"][0]["check"] = "R28 parallel copies"
        self.assertEqual(C.anonymise(old)["failed_ids"], ["R28"])
        # and a retired check as a report shows it today, by the report's own maker: severity info, counted nowhere
        now = C.make_report("resource-server", "http://127.0.0.1:1/x", [{"check": "R28 x", "pass": False, "detail": {}},
                                                                       {"check": "R14 x", "pass": False, "detail": {}}])
        self.assertEqual([r["severity"] for r in C.anonymise(now)["results"]], ["info", "error"])
        ids = {i["id"] for i in json.loads((ROOT / "docs/check-ids.json").read_text(encoding="utf-8"))["ids"]}
        self.assertEqual(ids - set(C.S.CATALOG), set(), "an id that was ever in the catalogue is still known")
        released = set(re.findall(r"(?m)^## (\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")))
        self.assertEqual(released - C._VERSIONS, set(), "every released version is known")


class Same(unittest.TestCase):
    def test_both_ports_make_the_same_case(self) -> None:
        # ts/test/shared-case.test.ts holds the other port to the same file, byte for byte
        want = (ROOT / "corpus/fixtures/shared-expected.json").read_text(encoding="utf-8")
        self.assertEqual(json.dumps(C.anonymise(*shared()), indent=1) + "\n", want)

    def test_a_case_still_says_what_failed(self) -> None:
        says = "it answered 402 to a payment that had settled: the client is asked to pay again for what it bought"
        r = C.anonymise(report({"problems": [says], "http": 402}))["results"][0]
        self.assertEqual((r["id"], r["status"], r["detail"]), ("R14", "fail", {"problems": [says], "http": 402}))
        self.assertTrue(r["check"].startswith("R14 ") and WORD not in r["check"])


class Kept(unittest.TestCase):
    def test_an_unknown_member_is_replaced(self) -> None:
        self.assertEqual(C.scrub({"hasCustomerName": "Ann", "status": 500}),
                         {"<member 1, 15 characters>": "<text, 3 characters>", "status": 500})

    def test_a_listed_member_that_a_server_writes_is_caught(self) -> None:
        def leaks() -> bool:
            return WORD in json.dumps(C.anonymise(report(planted())))
        self.assertFalse(leaks())
        whole = C._own
        try:
            C._own = lambda v: v   # planted: a list of members kept as they are, with the server's own words in them
            self.assertTrue(leaks())
        finally:
            C._own = whole


class Corpus(unittest.TestCase):
    def test_every_case_there_is_keeps_the_rule(self) -> None:
        cases = sorted((ROOT / "corpus/cases").rglob("*.json"))
        self.assertGreater(len(cases), 100)
        for path in cases:
            for r in json.loads(path.read_text(encoding="utf-8"))["results"]:
                with self.subTest(path.name):
                    self.assertEqual(C.scrub(copy.deepcopy(r["detail"])), r["detail"])


class Page(unittest.TestCase):
    def test_using_says_what_a_raw_report_holds(self) -> None:
        page = " ".join((ROOT / "docs/USING.md").read_text(encoding="utf-8").split())
        for s in ("the address with its query", "the start of an error page", "The copy from `--share` is the one to hand on",
                  "read it before you send it", "Numbers stay"):
            self.assertIn(s, page)


if __name__ == "__main__":
    unittest.main()
