"""XC-347: P13 names two mistakes in a bazaar declaration that P9 cannot see when the seller's own schema allows them:
bodyFields, where the pinned extension names the fields body and bodyType, and a NUL escape in a schema pattern. P13
fails as a warning; P9 reads as it did. ts/test/bazaar-lint.test.ts holds the TypeScript check to the same declarations."""

from __future__ import annotations

import base64
import copy
import json
import unittest
from typing import Any

from x402conf import discovery as D
from x402conf import harness as H

ENTRY = {"scheme": "exact", "network": "eip155:84532", "amount": "10000",
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x000000000000000000000000000000000000dEaD",
         "maxTimeoutSeconds": 300, "extra": {"name": "USDC", "version": "2"}}
# the POST example of the pinned extension (specs/extensions/bazaar.md), with one pattern in its schema
BAZAAR: dict[str, Any] = {
    "info": {"input": {"type": "http", "method": "POST", "bodyType": "json", "body": {"query": "example"}},
             "output": {"type": "json", "example": {"results": []}}},
    "schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {
        "input": {"type": "object", "properties": {
            "type": {"type": "string", "const": "http"}, "method": {"type": "string", "enum": ["POST", "PUT", "PATCH"]},
            "bodyType": {"type": "string", "enum": ["json", "form-data", "text"]},
            "body": {"type": "object", "properties": {"query": {"type": "string", "pattern": "^[a-z]+$"}}}},
            "required": ["type", "method", "bodyType", "body"]},
        "output": {"type": "object"}}, "required": ["input"]}}


PLAIN: dict[str, Any] = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": [ENTRY]}
NUL_AT = ["schema", "properties", "input", "properties", "body", "properties", "query", "pattern"]
NUL_SAID = "the pattern holds a NUL escape, which some validators refuse"


def offer(bazaar: Any) -> dict[str, Any]:
    return {**PLAIN, "extensions": {"bazaar": bazaar}}


def results(pr: dict[str, Any]) -> list[dict[str, Any]]:
    """What check_402 says of a 402 that carries this PaymentRequired: the route a user's run takes."""
    header = base64.b64encode(json.dumps(pr).encode()).decode()
    resp = {"status": 402, "headers": {"payment-required": header}, "body": b"{}", "url": "http://127.0.0.1/paid"}
    return [dict(c) for c in H.check_402(resp)]


def checks(bazaar: Any) -> dict[str, dict[str, Any]]:
    return {c["check"].split()[0]: c for c in results(offer(bazaar))}


def with_(path: list[Any], value: Any) -> dict[str, Any]:
    doc = copy.deepcopy(BAZAAR)
    at: Any = doc
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value
    return doc


class BazaarLint(unittest.TestCase):
    def test_bodyfields_fails_p13_as_a_warning(self) -> None:
        # the seller's own schema allows bodyFields, so P9 passes and nothing else tells the seller
        own = with_(["schema", "properties", "input", "properties", "bodyFields"], {"type": "object"})
        own["info"]["input"]["bodyFields"] = {"query": {"type": "string"}}
        got = checks(own)
        self.assertTrue(got["P9"]["pass"], got["P9"]["detail"])
        p13 = got["P13"]
        self.assertEqual((p13["pass"], p13["severity"]), (False, "warning"))
        self.assertEqual([p.split(":")[0] for p in p13["detail"]["problems"]],
                         ["info.input.bodyFields", "schema.properties.input.properties.bodyFields"])
        self.assertIn("body and bodyType", p13["detail"]["problems"][0])
        # in the example alone it is named too
        only = D.bazaar_lint(offer(with_(["info", "input", "bodyFields"], {"query": "x"})))[0]
        self.assertEqual([p.split(":")[0] for p in only["detail"]["problems"]], ["info.input.bodyFields"])
        self.assertEqual([c["pass"] for k, c in got.items() if k != "P13"], [True] * (len(got) - 1), "no other verdict changes")

    def test_a_nul_escape_in_a_pattern_fails_p13_as_a_warning(self) -> None:
        at, where = NUL_AT, ".".join(NUL_AT)
        for name, pattern in (("the character itself, a JSON \\u0000", "^[^\x00]+$"), ("\\x00", r"^[^\x00]+$"),
                              ("\\u0000", r"^[^\u0000]+$"), ("\\u{0}", r"^[^\u{0}]+$"), ("\\0", r"^[^\0]+$")):
            with self.subTest(name):
                p13 = D.bazaar_lint(offer(with_(at, pattern)))[0]
                self.assertEqual((p13["pass"], p13["severity"]), (False, "warning"))
                self.assertEqual(p13["detail"]["problems"], [f"{where}: {NUL_SAID}"])
        keyed = with_([*NUL_AT[:5], "patternProperties"], {r"^x\x00": {"type": "string"}})
        said = D.bazaar_lint(offer(keyed))[0]["detail"]["problems"][0]
        self.assertIn("patternProperties: a pattern holds a NUL escape", said)
        # what is no NUL escape: an escaped backslash before x00, \01, a pattern in the example (not a schema), a word
        for name, doc in (("an escaped backslash", with_(at, r"^a\\x00$")), ("\\01", with_(at, r"^\01$")),
                          ("the word pattern in the example", with_(["info", "input", "body", "pattern"], r"\x00")),
                          ("a description", with_(["schema", "description"], "no \\x00 here"))):
            with self.subTest(name):
                self.assertTrue(D.bazaar_lint(offer(doc))[0]["pass"])
        # the route a user's run takes names it as well, and P9 says what it said before
        before = checks(BAZAAR)["P9"]
        got = checks(with_(at, r"^[^\x00]+$"))
        self.assertFalse(got["P13"]["pass"])
        self.assertEqual(got["P9"]["pass"], before["pass"])

    def test_a_clean_declaration_passes_p13_and_p9_reads_as_before(self) -> None:
        got = checks(BAZAAR)
        p13 = got["P13"]
        self.assertEqual((p13["pass"], p13["severity"], p13["detail"]), (True, "warning", {"problems": []}))
        # P9 is the check it was: the same result with and without the lint beside it, on all three declarations
        nul = with_(NUL_AT, r"^[^\x00]+$")
        fields = with_(["info", "input", "bodyFields"], {"query": "x"})
        for doc in (BAZAAR, nul, fields):
            alone = [dict(c) for c in D.check_bazaar(offer(doc))]
            self.assertEqual([c for c in results(offer(doc)) if c["check"].startswith("P9 ")], alone)
        # no declaration, or one that is not an object: nothing to lint, and P9 alone speaks
        self.assertNotIn("P13", {c["check"].split()[0] for c in results(PLAIN)})
        self.assertEqual(D.bazaar_lint(PLAIN), [])
        self.assertEqual(D.bazaar_lint(offer("not an object")), [])
        self.assertFalse(D.check_bazaar(offer("not an object"))[0]["pass"])
        # a stranger's declaration is walked with a budget, never by recursion
        deep: Any = {"type": "string"}
        for _ in range(5_000):
            deep = {"items": deep}
        self.assertTrue(D.bazaar_lint(offer({"info": {}, "schema": deep}))[0]["pass"])
        wide = {"info": {}, "schema": {"properties": {f"p{i}": {"type": "string"} for i in range(D.LINT_NODES + 5)}}}
        self.assertEqual(D.bazaar_lint(offer(wide))[0]["detail"]["stopped_after"], D.LINT_NODES)


if __name__ == "__main__":
    unittest.main()
