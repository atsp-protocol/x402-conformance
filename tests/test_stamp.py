"""XC-399: the page of the stamp says first what a stamp does not prove and agrees with the code, the live run records whom
the offers pay without a request more, and no private key is in the tree."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import url_run as U  # noqa: E402

MODULE = ROOT / "ts" / "dist" / "src" / "stamp.js"
PRIVATE = re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\s*[A-Za-z0-9+/]{16}|\"d\"\s*:\s*\"[A-Za-z0-9_-]{43}\"")


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise AssertionError(f"{tool} is needed for this test: a missing tool fails, never skips")
    return path


def code(js: str) -> Any:
    """What the built module says; it is built when its output is missing."""
    if not MODULE.is_file():
        for cmd in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
            subprocess.run([need("npm"), *cmd], cwd=ROOT / "ts", check=True, capture_output=True, timeout=900)
    r = subprocess.run([need("node"), "--input-type=module", "-e",
                        f"const S=await import({json.dumps(MODULE.as_uri())});console.log(JSON.stringify({js}))"],
                       capture_output=True, text=True, timeout=60, check=True)
    return json.loads(r.stdout)


class Stamp(unittest.TestCase):
    page = (ROOT / "docs" / "STAMP.md").read_text(encoding="utf-8")

    def words(self) -> str:
        return " ".join(self.page.split())

    def test_the_page_says_what_a_stamp_does_not_prove_before_the_first_example(self) -> None:
        start, example = self.page.index("## What a stamp does not prove"), self.page.index("```")
        self.assertLess(start, example)
        before = " ".join(self.page[start:example].split())
        for said in ("one run of one release", "It is no certificate", "No payment was made", "nothing about settlement",
                     "nothing about the seller's other addresses", "may have changed its server since",
                     "A missing stamp says nothing against a seller"):
            self.assertIn(said, before)
        self.assertNotRegex(self.words(), r"(?i)\bcertif(?:ies|ied)\b|\ba certificate\b")

    def test_the_page_names_every_member_and_every_answer(self) -> None:
        got = code("[S.STAMP_MEMBERS,S.STAMP_ANSWERS]")
        members = self.page[self.page.index("## What a stamp says"):self.page.index("## How one is made")]
        named = [m for row in re.findall(r"(?m)^\| (`[^|]+`) \|", members) for m in re.findall(r"`([^`]+)`", row)]
        self.assertEqual(named, got[0])
        self.assertEqual(re.findall(r"(?m)^\| `([a-z ]+)` \| ", self.page[:self.page.index("## For a seller")]), got[1])

    def test_the_page_says_when_a_withdrawal_reaches_a_buyer(self) -> None:
        self.assertIn("A withdrawal reaches you with your next update and not before", self.words())
        self.assertIn(f"no stamp lives longer than {code('S.STAMP_DAYS')} days after its run", self.words())

    def test_the_page_says_that_the_wire_form_is_not_part_of_the_specification(self) -> None:
        self.assertIn("The wire form is mine. It is not part of the x402 specification", self.words())

    def test_the_json_on_the_page_is_what_the_helper_gives(self) -> None:
        block = re.search(r"(?ms)^```json\n(.*?)^```", self.page)
        assert block is not None
        self.assertEqual(json.loads(block[1]), code("S.stampExtension('HEADER.PAYLOAD.SIGNATURE').declaration"))
        self.assertIn(f"under {code('S.STAMP_HEADER_MAX'):,} bytes", self.words())
        # the names the page's examples import are there, and the package exports them where the page says
        for name in ("stampHook", "checkStamp", "stampExtension"):
            self.assertIn(name, self.page)
            self.assertEqual(code(f"typeof S.{name}"), "function")
        self.assertIn("./stamp", json.loads((ROOT / "ts/package.json").read_text("utf-8"))["exports"])

    def test_the_live_run_records_the_recipients_and_sends_no_request_more(self) -> None:
        from tests import test_url_run as R

        site = R.paywall()
        doc = R.run(site)
        self.assertEqual(doc["recipients"], [{"network": "eip155:8453", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"}])
        self.assertEqual([(q["method"], q["url"]) for q in site.seen], [("GET", R.WK), ("GET", R.URL)])
        self.assertEqual(U._recipients({"headers": {}, "body": b"nonsense"}), [])
        one = {"network": "eip155:1", "payTo": "0x1"}
        body = {"accepts": [one, one, {"network": 5, "payTo": "x"}, {"network": "eip155:1"}, "text"]}
        self.assertEqual(U._recipients({"headers": {}, "body": json.dumps(body).encode()}), [one])

    def test_no_private_key_is_in_the_tree(self) -> None:
        # put together here, so that this file itself holds nothing that looks like a key
        planted = (b"-----BEGIN " + b"PRIVATE KEY-----\n" + b"A" * 28, b'{"kty":"OKP","d":"' + b"A" * 43 + b'"}')
        self.assertTrue(all(PRIVATE.search(p) for p in planted), "the pattern finds one")
        files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.split(b"\0")
        paths = [ROOT / f.decode() for f in files if f]
        found = [str(p.relative_to(ROOT)) for p in paths if p.is_file() and PRIVATE.search(p.read_bytes())]
        self.assertEqual(found, [])
        keys = json.loads((ROOT / "ts/src/stamp-keys.json").read_text("utf-8"))
        for k in keys["keys"]:
            self.assertEqual(set(k), {"kid", "x", "from", "until"}, "public members only")


if __name__ == "__main__":
    unittest.main()
