"""XC-425: what a server sends is read as JSON, with no word that JSON doesn't have, and true is no version."""
import base64
import copy
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any

from x402conf import discovery as D
from x402conf import harness as H
from x402conf import untrusted
from x402conf.buyer_facts import buyer_facts

ROOT = Path(__file__).resolve().parents[1]
WORDS = ("Infinity", "-Infinity", "NaN")
OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "extra": {"name": "USDC", "version": "2"}}
RESOURCE = {"url": "https://a.example/x", "description": "d", "mimeType": "text/plain"}
V2: dict[str, Any] = {"x402Version": 2, "resource": RESOURCE, "accepts": [OFFER]}
V1: dict[str, Any] = {"x402Version": 1, "error": "pay", "accepts": [{
    **{k: v for k, v in OFFER.items() if k != "amount"}, "network": "base-sepolia", "maxAmountRequired": "1000",
    "resource": "https://a.example/x", "description": "d", "mimeType": "text/plain"}]}


def answer(text: str, *, header: bool = True, body: str = "{}") -> dict[str, Any]:
    if header:
        sent = base64.b64encode(text.encode()).decode()
        return {"status": 402, "headers": {"payment-required": sent}, "body": body.encode()}
    return {"status": 402, "headers": {}, "body": text.encode()}


def grades(a: dict[str, Any]) -> dict[str, str]:
    return {r["check"].split(" ")[0]: "pass" if r["pass"] else "fail" for r in H.check_402(a)}


def with_word(doc: dict[str, Any], word: str) -> str:
    """The document's text with one member more whose value is the bare word."""
    return json.dumps(doc)[:-1] + f', "more": {word}}}'


def manifest(text: str) -> list[str]:
    """P10's problems with a manifest of this text."""
    class Answer:
        status, headers = 200, {"Content-Type": "application/json"}

        def __enter__(self) -> "Answer":
            return self

        def __exit__(self, *a: object) -> None:
            pass

        def read(self, _n: int) -> bytes:
            return text.encode()

    wk = D.fetch_well_known("https://a.example/x", opener=lambda req, timeout: Answer())
    (p10,) = D.check_well_known(wk, "https://a.example/x", [OFFER])
    return list(p10["detail"]["problems"])


class Words(unittest.TestCase):
    def test_infinity_and_nan_in_a_header_fail_p2(self) -> None:
        self.assertEqual(grades(answer(json.dumps(V2)))["P2"], "pass")
        for word in WORDS:
            with self.subTest(word=word):
                g = grades(answer(with_word(V2, word)))
                self.assertEqual(g["P2"], "fail")
                self.assertNotIn("P3", g, "a header that can't be read says nothing more")
                # as text inside a string the word is a word like any other
                self.assertEqual(grades(answer(with_word(V2, f'"{word}"')))["P2"], "pass")

    def test_infinity_and_nan_in_a_v1_body_and_in_a_manifest_are_no_json(self) -> None:
        good = json.dumps({"x402Version": 2, "resources": ["https://a.example/x"]})
        self.assertEqual((grades(answer(json.dumps(V1), header=False))["P2"], manifest(good)), ("pass", []))
        for word in WORDS:
            with self.subTest(word=word):
                self.assertEqual(grades(answer(with_word(V1, word), header=False))["P2"], "fail")
                (why,) = manifest(good[:-1] + f', "more": {word}}}')
                self.assertRegex(why, r"^the manifest is not (JSON|a JSON object)$")
                with self.assertRaises(ValueError):
                    untrusted.loads(f"[{word}]")

    def test_a_number_written_out_is_read_however_large(self) -> None:
        for text in ("1e400", "-1e400", "1" + "0" * 400, "0.1", "-0"):
            with self.subTest(text=text[:12]):
                self.assertEqual(untrusted.loads(text), json.loads(text))
                self.assertEqual(grades(answer(with_word(V2, text)))["P2"], "pass")


class Version(unittest.TestCase):
    def test_a_version_of_true_fails_p3_and_a_version_of_2_0_passes(self) -> None:
        g = grades(answer(json.dumps({**V2, "x402Version": True})))
        self.assertEqual((g["P2"], g["P3"]), ("pass", "fail"))
        self.assertNotIn("P4", g)
        self.assertEqual(grades(answer(json.dumps({**V1, "x402Version": True}), header=False))["P2"], "fail")
        for v in (2, 2.0):
            self.assertEqual(set(grades(answer(json.dumps({**V2, "x402Version": v}))).values()), {"pass"}, v)
        for v in (False, "2", 3, 1.5, None, [2]):
            self.assertEqual(grades(answer(json.dumps({**V2, "x402Version": v})))["P3"], "fail", v)
        # a body beside the header, and the block for a buyer's program: true makes no V1 offer of either
        both = H.check_402(answer(json.dumps(V2), body=json.dumps({**V1, "x402Version": True})))
        said = [r for r in both if r["check"].startswith("P11 ")]
        self.assertIsNone(said[0]["detail"]["differing"][0]["body"]["amount"])
        self.assertIsNone(buyer_facts([], {**V1, "x402Version": True})["offers"][0]["amount"])
        self.assertEqual(buyer_facts([], V1)["offers"][0]["amount"], "1000")

    def test_a_manifest_with_a_version_of_true_is_named(self) -> None:
        def said(v: Any) -> list[str]:
            return manifest(json.dumps({"x402Version": v, "resources": ["https://a.example/x"]}))

        self.assertEqual(said(True), ["x402Version is True, not 1 or 2"])
        self.assertEqual([said(v) for v in (1, 2, 2.0, None)], [[]] * 4)


class Both(unittest.TestCase):
    def test_the_typescript_side_gives_the_same_verdicts(self) -> None:
        cases = [answer(with_word(V2, w)) for w in (*WORDS, '"NaN"', "1e400", "1" + "0" * 400)]
        cases += [answer(with_word(V1, w), header=False) for w in (*WORDS, "7")]
        for v in (True, False, 1, 2, 2.0, 1.5, "2", None):
            for doc, header in ((V2, True), (V1, False)):
                cases.append(answer(json.dumps({**copy.deepcopy(doc), "x402Version": v}), header=header))
            cases.append(answer(json.dumps(V2), body=json.dumps({**V1, "x402Version": v})))
        built = ROOT / "ts/dist/src/resource.js"
        self.assertTrue(shutil.which("node") and built.exists(), "node and the built suite are needed: never a skip")
        script = (f"import {{check402}} from {json.dumps(built.as_uri())}; let s = '';"
                  "for await (const c of process.stdin) s += c;"
                  "console.log(JSON.stringify(JSON.parse(s).map((a) => Object.fromEntries(check402(a)"
                  ".map((r) => [r.check.split(' ')[0], r.pass ? 'pass' : 'fail'])))));")
        p = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60,
                           input=json.dumps([{**c, "body": c["body"].decode()} for c in cases]))
        self.assertEqual(p.returncode, 0, p.stderr[-600:])
        theirs = json.loads(p.stdout)
        self.assertEqual(len(theirs), len(cases))
        for c, t in zip(cases, theirs, strict=True):
            self.assertEqual(grades(c), t, c)

    def test_the_page_names_the_last_release_with_the_two_mistakes(self) -> None:
        page = " ".join((ROOT / "docs/RESULT-BUNDLE.md").read_text(encoding="utf-8").split())
        part = page.split("**Where the two readings differed.**", 1)[1].split("## ", 1)[0]
        for words in ("Up to and including release 2.0.0", "`Infinity`", "`NaN`", "`x402Version: true`",
                      "later releases don't make it"):
            self.assertIn(words, part)
        self.assertNotIn("differ today", page)


if __name__ == "__main__":
    unittest.main()
