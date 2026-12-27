"""P3 warns of an offer whose resource lies on a name reserved for examples (RFC 2606): a line copied from a page and not
filled in. It fails nothing, and another host than the one that was asked is no warning. Both languages say the same."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import unittest
from typing import Any

from x402conf.harness import P3, check_402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "10000", "maxTimeoutSeconds": 300,
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "extra": {"name": "USDC", "version": "2"}}
WARNED = ("https://example.com/paid", "http://api.example.org/x?y=1", "https://EXAMPLE.net:8443/x",
          "https://shop.example/paid", "https://user@api.example.com/x", "https://paid.invalid/", "https://example.com./x")
SILENT = ("https://shop.test/paid", "http://localhost:4021/paid", "http://127.0.0.1:4021/paid",
          "https://api.shop.dev/paid", "mcp://tool/forecast", "https://notexample.com/x",
          "https://\u0131nvalid/x", "http\u017f://example.com/x",   # letters that only look like ours
          "https://example.com.shop.dev/x", "https://shop.dev/example.com", "https://shop.dev/?u=https://example.com/")
CASES = [(url, version) for version in (1, 2) for url in (*WARNED, *SILENT)]


def answer(url: str, version: int) -> dict[str, Any]:
    if version == 1:
        offer = {**{k: v for k, v in OFFER.items() if k != "amount"}, "maxAmountRequired": "10000", "resource": url,
                 "description": "", "mimeType": "application/json", "network": "base-sepolia"}
        said: dict[str, Any] = {"x402Version": 1, "error": "", "accepts": [offer]}
        return {"status": 402, "headers": {}, "body": json.dumps(said), "ms": 5}
    said = {"x402Version": 2, "error": "", "accepts": [OFFER],
            "resource": {"url": url, "description": "", "mimeType": "application/json"}}
    header = base64.b64encode(json.dumps(said).encode()).decode()
    return {"status": 402, "headers": {"payment-required": header}, "body": "{}", "ms": 5}


def p3(url: str, version: int) -> dict[str, Any]:
    sent = answer(url, version)
    rows: list[Any] = check_402({**sent, "body": sent["body"].encode()})
    return next(r for r in rows if r["check"] == P3)


class PlaceholderResource(unittest.TestCase):
    def test_a_resource_on_a_reserved_name_is_a_warning_of_p3_and_fails_nothing(self) -> None:
        for version in (1, 2):
            for url in WARNED:
                got = p3(url, version)
                self.assertTrue(got["pass"], (version, url, got))
                said = got["detail"].get("warnings") or []
                self.assertEqual([w["severity"] for w in said], ["warning"], (version, url, got))
                self.assertIn("reserved for examples (RFC 2606)", said[0]["warning"])

    def test_every_other_host_is_silent(self) -> None:
        for version in (1, 2):
            for url in SILENT:
                self.assertNotIn("warnings", p3(url, version)["detail"], (version, url))

    def test_both_languages_say_the_same(self) -> None:
        script = ("import { check402 } from './ts/dist/src/resource.js'; let s = ''; for await (const c of process.stdin) "
                  "s += c; const p3 = (a) => check402(a).find((r) => r.check.startsWith('P3 ')).detail; "
                  "console.log(JSON.stringify(JSON.parse(s).map(p3)));")
        out = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                             input=json.dumps([answer(url, version) for url, version in CASES]), timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-600:])
        self.assertEqual(json.loads(out.stdout), [p3(url, version)["detail"] for url, version in CASES])


if __name__ == "__main__":
    unittest.main()
