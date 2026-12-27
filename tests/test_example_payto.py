"""XC-478: an offer whose payTo is an address that the specification prints as its example is warned of: whoever copied it is
paid into somebody else's address. A warning, and no other verdict. Python and Node say the same words."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import unittest
from typing import Any

from x402conf import cli, harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = {"eip155:84532": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
            "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1": "2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4"}
OWN = {"eip155:84532": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
       "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1": "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"}


def answer(network: str, pay_to: str) -> dict[str, Any]:
    evm = network.startswith("eip155:")
    offer = {"scheme": "exact", "network": network, "payTo": pay_to, "amount": "10000", "maxTimeoutSeconds": 60,
             "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e" if evm else "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
             "extra": {"name": "USDC", "version": "2"} if evm else {"feePayer": OWN[network]}}
    raw = json.dumps({"x402Version": 2, "error": "Payment required", "resource": {"url": "http://127.0.0.1/paid"},
                      "accepts": [offer]})
    return {"status": 402, "body": raw, "ms": 1, "url": "http://127.0.0.1/paid",
            "headers": {"content-type": "application/json", "payment-required": base64.b64encode(raw.encode()).decode()}}


def python(a: dict[str, Any]) -> tuple[list[tuple[str, bool]], list[str]]:
    rows = harness.check_402({**a, "body": a["body"].encode()})
    return [(r["check"].split()[0], r["pass"]) for r in rows], [w["warning"] for w in cli.warnings_of(rows)]


class Warn(unittest.TestCase):
    def test_an_example_address_gets_a_warning_and_no_other_verdict(self) -> None:
        for network, example in EXAMPLES.items():
            with self.subTest(network):
                (checks, warned), (sound, none) = python(answer(network, example)), python(answer(network, OWN[network]))
                self.assertEqual(checks, sound, "no verdict moves")
                self.assertTrue(all(ok for _, ok in checks), checks)
                self.assertEqual(none, [])
                self.assertEqual(len(warned), 1, warned)
                self.assertIn(f'payTo "{example}" is an address the x402 specification prints as an example', warned[0])

    def test_python_and_node_say_the_same(self) -> None:
        cases = [answer(n, a) for table in (EXAMPLES, OWN) for n, a in table.items()]
        script = ("const [m, c] = process.argv.slice(1); const { check402 } = await import(m);"
                  "const { warningsOf } = await import(m.replace('resource.js', 'report.js'));"
                  "const one = (a) => { const r = check402(a);"
                  " return [r.map((x) => [x.check.split(' ')[0], x.pass]), warningsOf(r).map((w) => w.warning)]; };"
                  "console.log(JSON.stringify(JSON.parse(c).map(one)));")
        module = "file://" + os.path.join(ROOT, "ts", "dist", "src", "resource.js")
        p = subprocess.run(["node", "--input-type=module", "-e", script, module, json.dumps(cases)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        node = [([(i, ok) for i, ok in checks], warned) for checks, warned in json.loads(p.stdout)]
        self.assertEqual(node, [python(a) for a in cases])


if __name__ == "__main__":
    unittest.main()
