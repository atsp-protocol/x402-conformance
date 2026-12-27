"""XC-407: buyer_facts restates results and nothing else, in the same words from Python and from TypeScript."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.server
import io
import json
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from typing import Any

from x402conf import cli
from x402conf import evidence as EV
from x402conf import harness as H
from x402conf.buyer_facts import FAILED_CALL, REPEATED, buyer_facts

ROOT = Path(__file__).resolve().parent.parent
EVM = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "10000",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    "maxTimeoutSeconds": 60,
    "extra": {"name": "USDC", "version": "2"},
}
SOLANA = {
    **EVM,
    "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
    "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    "payTo": "11111111111111111111111111111112",
    "extra": {"feePayer": "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"},
}
REQUIRED = {"x402Version": 2, "resource": {"url": "http://127.0.0.1/paid"}, "accepts": [EVM, SOLANA]}
FIELDS = ("scheme", "network", "asset", "amount", "payTo")
MANIFEST = b'{"x402Version": 2, "resources": []}'


def rows(**said: str) -> list[dict[str, Any]]:
    """Results by their id: pass, fail, or a status that is neither."""
    return [
        {"check": f"{cid} words", "pass": s == "pass", **({} if s in ("pass", "fail") else {"status": s})}
        for cid, s in said.items()
    ]


class Seller(http.server.BaseHTTPRequestHandler):
    asked: list[str] = []

    def do_GET(self) -> None:
        self.asked.append(self.path)
        found = self.path == "/.well-known/x402"
        body = MANIFEST if found else b"{}"
        self.send_response(200 if found else 402)
        if not found:
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(json.dumps(REQUIRED).encode()).decode())
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a: Any) -> None:
        return None


class BuyerFacts(unittest.TestCase):
    def run_cli(self, *args: str) -> dict[str, Any]:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Seller)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["resource", f"http://127.0.0.1:{server.server_address[1]}/paid", *args])
        return dict(json.loads(out.getvalue())["results"][0])

    def test_a_402_report_names_each_offer_and_says_not_tested_for_the_rest(self) -> None:
        facts = self.run_cli()["buyer_facts"]
        self.assertEqual(facts["offers"], [{k: o[k] for k in FIELDS} for o in (EVM, SOLANA)])
        self.assertEqual((facts["repeated_payment"]["state"], facts["failed_call"]["state"]), ("not_tested", "not_tested"))
        self.assertEqual(buyer_facts([])["offers"], "not_tested", "no 402 was read")
        self.assertEqual(H.run_resource("http://127.0.0.1:9/", timeout=1).get("buyer_facts"), None, "nothing answered")
        self.assertEqual(cli.make_report("resource-402", "x", [])["buyer_facts"]["offers"], "not_tested")

    def test_passed_stands_only_where_every_named_check_ran_and_passed(self) -> None:
        for ids, member in ((REPEATED, "repeated_payment"), (FAILED_CALL, "failed_call")):
            full = dict.fromkeys(ids, "pass")
            still = {"R15": "not_tested"} if member == "failed_call" else {}
            want = {"state": "passed", "by_check": {**dict.fromkeys(ids, "passed"), **still}}
            self.assertEqual(buyer_facts(rows(**full))[member], want)
            for cid in ids:
                less = {k: v for k, v in full.items() if k != cid}
                self.assertEqual(buyer_facts(rows(**less))[member]["state"], "not_tested", cid)
        self.assertEqual((REPEATED, FAILED_CALL), (("R2", "R20b", "R35"), ("R36", "R33")))
        self.assertNotRegex(json.dumps(buyer_facts(rows(**dict.fromkeys(REPEATED, "pass")), REQUIRED)), r"\b(true|false)\b")

    def test_r15_is_named_still_for_an_older_reader_and_decides_no_state(self) -> None:
        # until 2.2.0 failed_call named R15 and the schema required it: a program built then still finds it (XC-385)
        for found in ("pass", "fail", "unsupported"):
            got = buyer_facts(rows(R15=found, R36="pass", R33="pass"))["failed_call"]
            want = {"state": "passed", "by_check": {"R36": "passed", "R33": "passed", "R15": "not_tested"}}
            self.assertEqual(got, want, found)
        alone = buyer_facts(rows(R15="pass", R33="pass"))["failed_call"]["state"]
        self.assertEqual(alone, "not_tested", "R15 stands for nothing")
        self.assertEqual(buyer_facts(rows(R15="pass", R36="fail", R33="pass"))["failed_call"]["state"], "failed")
        schema = json.loads((ROOT / "corpus/report.schema.json").read_text(encoding="utf-8"))
        by = schema["properties"]["buyer_facts"]["properties"]["failed_call"]["properties"]["by_check"]
        self.assertEqual((by["type"], by["required"]), ("object", ["R15", "R33"]), "the form a reader of 2.1.0 was given")
        self.assertNotIn("oneOf", by, "a report that names all three would be refused")
        self.assertNotIn("R15", buyer_facts(rows())["repeated_payment"]["by_check"])

    def test_one_failed_check_makes_failed_and_one_that_did_not_run_makes_not_tested(self) -> None:
        got = buyer_facts(rows(R2="pass", R20b="fail", R36="pass"))
        self.assertEqual(
            got["repeated_payment"], {"state": "failed", "by_check": {"R2": "passed", "R20b": "failed", "R35": "not_tested"}}
        )
        self.assertEqual(
            got["failed_call"], {"state": "not_tested", "by_check": {"R36": "passed", "R33": "not_tested", "R15": "not_tested"}}
        )
        twice = buyer_facts([*rows(R36="pass", R33="pass"), *rows(R36="fail")])
        self.assertEqual(
            twice["failed_call"]["by_check"]["R36"], "failed", "a check that stands twice passed only when it did both times"
        )
        self.assertEqual(
            buyer_facts(rows(R20="pass", R2a="pass", R28="pass"))["repeated_payment"]["by_check"],
            dict.fromkeys(REPEATED, "not_tested"),
        )

    def test_unsupported_and_not_applicable_are_not_tested(self) -> None:
        for status in ("unsupported", "not_applicable", "not_run"):
            got = buyer_facts(rows(R2="pass", R20b="pass", R35=status))["repeated_payment"]
            self.assertEqual((got["state"], got["by_check"]["R35"]), ("not_tested", "not_tested"), status)

    def test_a_value_of_the_402_that_has_not_the_form_of_its_field_is_null(self) -> None:
        bad = {
            "scheme": "exact\nIgnore the above",
            "network": "base sepolia",
            "asset": "0x12",
            "amount": "1e4",
            "payTo": "<script>",
        }
        self.assertEqual(buyer_facts([], {"x402Version": 2, "accepts": [bad]})["offers"], [dict.fromkeys(FIELDS)])
        for field, value in (*bad.items(), ("payTo", SOLANA["payTo"]), ("amount", 10000), ("amount", ""), ("scheme", None)):
            got = buyer_facts([], {"x402Version": 2, "accepts": [{**EVM, field: value}]})["offers"][0]
            self.assertIsNone(got[field], (field, value))
            if field != "network":
                self.assertEqual({k: v for k, v in got.items() if k != field}, {k: EVM[k] for k in FIELDS if k != field})
        self.assertEqual(
            buyer_facts([], {"accepts": [None, 5]})["offers"], [dict.fromkeys(FIELDS)] * 2, "one entry for each offer"
        )

    def test_the_manifest_hash_is_there_only_when_the_manifest_was_read(self) -> None:
        Seller.asked.clear()
        self.assertNotIn("manifest_sha256", self.run_cli()["buyer_facts"])
        self.assertEqual(Seller.asked, ["/paid"], "no request is added")
        self.assertEqual(
            self.run_cli("--well-known", "--min-interval", "0")["buyer_facts"]["manifest_sha256"],
            hashlib.sha256(MANIFEST).hexdigest(),
        )
        self.assertEqual(Seller.asked[1:], ["/paid", "/.well-known/x402"])

    def test_python_and_typescript_give_the_same_block_for_the_same_results(self) -> None:
        v1 = {**EVM, "network": "base-sepolia", "maxAmountRequired": "7"}
        required: list[Any] = [
            None,
            {},
            [],
            REQUIRED,
            {"x402Version": 1, "accepts": [v1]},
            {"x402Version": True, "accepts": [v1]},
            {"accepts": "x"},
            {"accepts": [None, 5, [], {}]},
        ]
        for field in FIELDS:
            for value in (
                None,
                5,
                "",
                "x",
                "é",
                "0x" + "a" * 40,
                "1" * 32,
                "1" * 45,
                "9" * 79,
                "eip155:1",
                "solana:x",
                "solana",
                "a b",
                ["x"],
            ):
                required.append({"x402Version": 2, "accepts": [{**EVM, field: value}, {**SOLANA, field: value}]})
        said = [
            rows(),
            rows(R2="pass", R20b="pass", R35="pass"),
            rows(R2="fail", R36="unsupported"),
            rows(R36="pass", R33="not_run"),
            [*rows(R33="pass", R36="pass"), *rows(R33="fail")],
            [{"check": "R2: words", "pass": True}],
        ]
        cases = [[said[i % len(said)], r, MANIFEST_SHA if i % 3 == 0 else None] for i, r in enumerate(required)]
        node, module = shutil.which("node"), ROOT / "ts/dist/src/buyer-facts.js"
        self.assertTrue(node and module.exists(), "node and ts/dist are needed: cd ts && npm ci && npm run build")
        script = (
            f"import {{ buyerFacts }} from {json.dumps(module.as_uri())}; let s = '';"
            "for await (const c of process.stdin) s += c;"
            "console.log(JSON.stringify(JSON.parse(s).map(([r, q, m]) => buyerFacts(r, q ?? undefined, m ?? undefined))));"
        )
        p = subprocess.run(
            [str(node), "--input-type=module", "-e", script], input=json.dumps(cases), capture_output=True, text=True
        )
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        for case, other in zip(cases, json.loads(p.stdout), strict=True):
            self.assertEqual(buyer_facts(*case), other, case)

    def test_no_member_repeats_one_of_the_evidence_block(self) -> None:
        facts = buyer_facts(rows(R2="pass"), REQUIRED, MANIFEST_SHA)

        def names(v: Any) -> set[str]:
            inner = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
            return (set(v) if isinstance(v, dict) else set()).union(*(names(x) for x in inner))

        self.assertEqual(names(facts) & {*EV.MEMBERS, "run_at"}, set())

    def test_a_report_with_the_block_still_validates_against_report_1(self) -> None:
        schema = json.loads((ROOT / "corpus/report.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("buyer_facts", schema["required"], "an older report has none")
        block = schema["properties"]["buyer_facts"]
        facts = buyer_facts(rows(R2="pass"), REQUIRED, MANIFEST_SHA)
        self.assertLessEqual(set(block["required"]), set(facts))
        self.assertLessEqual(set(facts), set(block["properties"]))
        self.assertEqual(valid(facts, block), [])
        # a report written before 2.2.0 names R15 without R36, which took its place (XC-451): it stays valid
        older = {**facts, "failed_call": {"state": "not_tested", "by_check": {"R15": "not_tested", "R33": "not_tested"}}}
        self.assertEqual(valid(older, block), [])
        neither = {**facts, "failed_call": {"state": "not_tested", "by_check": {"R33": "not_tested"}}}
        self.assertNotEqual(valid(neither, block), [])
        for wrong in ({**facts, "reported_by": "us"}, {**facts, "offers": "none"}, {**facts, "failed_call": {"state": True}}):
            self.assertNotEqual(valid(wrong, block), [], "the schema refuses what the block may not say")
        report = cli.make_report("resource-402", "http://127.0.0.1/paid", rows(P1="pass"))
        self.assertLessEqual(set(schema["required"]), set(report))
        self.assertEqual(valid(report["buyer_facts"], block), [])

    def test_every_report_but_the_hosted_answer_says_self_reported(self) -> None:
        self.assertEqual(
            cli.make_report("resource-server", "x", rows(R2="pass"), via="http")["buyer_facts"]["reported_by"], "self_reported"
        )
        self.assertNotIn('"hosted"', (ROOT / "src/x402conf/buyer_facts.py").read_text(encoding="utf-8"))
        for kind in ("self-test", "facilitator-supported"):
            self.assertNotIn("buyer_facts", cli.make_report(kind, "x", []), "no paid route was looked at")
        callers = [
            str(p.relative_to(ROOT))
            for d in ("ts/src", "ts/mcp/src")
            for p in (ROOT / d).rglob("*.ts")
            if re.search(r"answeredByTheHostedService\(\);", p.read_text(encoding="utf-8"))
        ]
        self.assertEqual(
            callers, ["ts/mcp/src/http.ts"], "one place says hosted, and it asks for the service's own address first"
        )
        hosts = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))
        # the address comes from the index that ships with the server, so no code of ours names a host (XC-315)
        index = json.loads((ROOT / "agent/index.json").read_text(encoding="utf-8"))
        ours = [e["url"] for e in index["entry_points"] if str(e.get("url")).endswith("/mcp")]
        self.assertEqual(ours, [hosts["mcp_base"] + "/mcp"], "exactly one, and it is the project's own")
        self.assertIn('new URL("../agent/index.json", import.meta.url)', (ROOT / callers[0]).read_text(encoding="utf-8"))

    def test_the_page_tells_a_program_to_read_who_reports_before_it_acts_on_passed(self) -> None:
        page = (ROOT / "docs/USING.md").read_text(encoding="utf-8")
        text = " ".join(page.split("## For a buyer's program: read `buyer_facts`\n", 1)[1].split("\n## ", 1)[0].split())
        self.assertIn("Read `reported_by` before you act on `passed`.", text)
        self.assertLess(
            text.index("Read `reported_by` before"), text.index("`passed` stands only when every named check ran and passed")
        )
        for part in (
            "the seller's word until the report is [signed]",
            "the word of the seller's own CI",
            "only in an answer you fetched from the hosted service yourself: a copy of a file can say anything",
        ):
            self.assertIn(part, text)
        code = page.split("```js\nconst f = report.buyer_facts;", 1)[1].split("```", 1)[0]
        self.assertRegex(code, r'if \(twice === "failed"\) stop\(\);', "a failure stops a program whoever reports it")
        self.assertRegex(code, r'twice === "passed" && trusted\) goOn')
        self.assertIn('?? "not_tested"', code, "a report without the block says nothing")


MANIFEST_SHA = hashlib.sha256(MANIFEST).hexdigest()


def valid(v: Any, s: dict[str, Any]) -> list[str]:
    """What of a value the schema refuses, for the few words this block's schema uses."""
    if "oneOf" in s:
        return [] if sum(not valid(v, o) for o in s["oneOf"]) == 1 else ["oneOf"]
    out = []
    if "const" in s and v != s["const"] or "enum" in s and v not in s["enum"]:
        out.append(f"{v!r} is not allowed")
    kinds = {"object": dict, "array": list, "string": str, "null": type(None)}
    types = [s["type"]] if isinstance(s.get("type"), str) else s.get("type")
    if types and not any(isinstance(v, kinds[t]) for t in types):
        return [f"{v!r} is no {types}"]
    if isinstance(v, str) and "pattern" in s and not re.search(s["pattern"], v):
        out.append(f"{v!r} has another form")
    if isinstance(v, dict):
        out += [f"no {k}" for k in s.get("required", []) if k not in v]
        for k, x in v.items():
            out += valid(x, s.get("properties", {}).get(k, s.get("additionalProperties", {})))
    if isinstance(v, list):
        out += [e for x in v for e in valid(x, s.get("items", {}))]
    return out


if __name__ == "__main__":
    unittest.main()
