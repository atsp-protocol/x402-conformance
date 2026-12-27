"""XC-439: P10 names a price that has no address, and P4 a second price in one offer. Our own functions, no network."""
from __future__ import annotations

import base64
import copy
import json
import unittest
from pathlib import Path
from typing import Any

from tests.test_p10_price_note import OFFER, TERMS, URL, VALUE, entry, p10

from x402conf import discovery as D
from x402conf import harness as H

ROOT = Path(__file__).resolve().parents[1]


def priced(**more: Any) -> dict[str, Any]:
    return {"name": VALUE, "price": VALUE, **more}


class List(unittest.TestCase):
    def test_a_priced_entry_without_an_address_is_a_warning_with_count_and_places(self) -> None:
        for bad in (priced(), {"accepts": [OFFER]}, {"amount": "5"}, priced(url=""), priced(url=None), priced(path=7)):
            r = p10([entry([OFFER]), bad, "https://shop.example/b", bad])
            self.assertEqual((r["pass"], r["severity"]), (False, "warning"), bad)
            said = [p for p in r["detail"]["problems"] if "no address" in p]
            self.assertEqual(len(said), 1)
            self.assertIn("2 of 4 entries in resources state a price and no address (place 2, 4)", said[0])
            self.assertNotIn(VALUE, json.dumps(r))
        many = p10([entry([OFFER])] + [priced()] * 5000)
        self.assertLess(len(json.dumps(many)), 2000)

    def test_the_same_list_with_addresses_passes(self) -> None:
        r = p10([entry([OFFER]), priced(url="https://shop.example/b"), priced(resource="https://shop.example/c")])
        self.assertTrue(r["pass"], r)
        self.assertTrue(p10([entry([OFFER]), {"name": "no price, so nothing to ask"}])["pass"])

    def test_a_relative_path_is_an_address(self) -> None:
        for k in ("path", "endpoint", "route", "uri", "href"):
            self.assertTrue(p10([entry([OFFER]), {"method": "GET", k: "/v5/status", "accepts": [OFFER]}])["pass"], k)

    def test_a_manifest_without_resources_says_that_nothing_was_compared(self) -> None:
        served = {"url": "https://shop.example/.well-known/x402", "status": 200}
        for doc in ({"endpoints": [priced()]}, {"prices": {"a": "1"}}, {}):
            r = D.check_well_known({**served, "doc": doc}, URL, [OFFER])[0]
            self.assertTrue(r["pass"], doc)
            self.assertEqual(r["detail"]["note"], "nothing was compared: the manifest has no list under resources")
        # terms at the top, or an MCP server's remotes, are something that was compared
        for doc in ({"accepts": [TERMS]}, {"remotes": [{"url": URL}]}):
            r = D.check_well_known({**served, "doc": doc}, URL, [OFFER])[0]
            self.assertNotIn("nothing was compared", r["detail"].get("note", ""), doc)


class Offer(unittest.TestCase):
    def p4(self, version: int, **more: Any) -> dict[str, Any]:
        o = copy.deepcopy(OFFER)
        if version == 1:
            o.update(network="base-sepolia", maxAmountRequired=o.pop("amount"), resource=URL, description="d",
                     mimeType="text/plain")
        o.update(more)
        pr: dict[str, Any] = {"x402Version": version, "accepts": [o]}
        if version == 2:
            pr["resource"] = {"url": URL, "description": "d", "mimeType": "text/plain"}
        head = {"payment-required": base64.b64encode(json.dumps(pr).encode()).decode()} if version == 2 else {}
        out = [r for r in H.check_402({"status": 402, "headers": head, "body": json.dumps(pr)}) if r["check"].startswith("P4 ")]
        self.assertEqual(len(out), 1)
        return dict(out[0])

    def two(self, r: dict[str, Any]) -> list[str]:
        return [w["warning"] for w in r["detail"].get("warnings", []) if "two prices" in w["warning"]]

    def test_two_prices_give_one_warning_in_both_versions(self) -> None:
        for version, other in ((2, "maxAmountRequired"), (1, "amount")):
            said = self.two(self.p4(version, **{other: "99999"}))
            self.assertEqual(len(said), 1)
            for word in ("1000", "99999", "amount", "maxAmountRequired", "does not forbid"):
                self.assertIn(word, said[0])

    def test_the_same_price_twice_and_no_number_give_none(self) -> None:
        for v in ("1000", "0001000", None, 99999, "$0.02", "", "1.5", ["99999"], {"a": "1"}, "99999\n"):
            self.assertEqual(self.two(self.p4(2, maxAmountRequired=v)), [], v)
        self.assertEqual(self.two(self.p4(2)), [])
        self.assertEqual(self.two(self.p4(2, amount="abc", maxAmountRequired="5")), [])

    def test_a_long_value_is_quoted_and_cut(self) -> None:
        said = self.two(self.p4(2, maxAmountRequired="9" * 5000))
        self.assertEqual(len(said), 1)
        self.assertLess(len(said[0]), 420)
        self.assertIn("9" * 40, said[0])
        self.assertNotIn("9" * 41, said[0])
        self.assertEqual(self.two(self.p4(2, maxAmountRequired="<b>\n" * 1250)), [])   # no number: nothing of it is said

    def test_the_verdict_of_p4_does_not_change(self) -> None:
        for more in ({}, {"maxAmountRequired": "99999"}):
            self.assertTrue(self.p4(2, **more)["pass"])
            self.assertFalse(self.p4(2, amount="abc", **more)["pass"])


class Page(unittest.TestCase):
    def test_the_fix_texts_say_both(self) -> None:
        text = (ROOT / "docs" / "FIXES.md").read_text(encoding="utf-8")
        self.assertIn("state a price and no address", text.split("## P10\n")[1].split("\n## ")[0])
        self.assertIn("An offer that states two prices", text.split("## P4\n")[1].split("\n## ")[0])


if __name__ == "__main__":
    unittest.main()
