"""XC-405, XC-410: the words the owner signed for the Payments paragraph, their approval, and what the pages say stays
open."""
from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split())


class PaidWords(unittest.TestCase):
    def test_the_payments_paragraph_has_the_signed_words(self) -> None:
        task = next(t for t in json.loads(read("proofline.json"))["tasks"] if t["id"] == "XC-410")
        m = re.search(r"The words, after the first two sentences of the paragraph, which stay: '(.+?restarts\.)'",
                      task["description"])
        assert m is not None
        paragraph = next(p for p in read("docs/legal/privacy.md").split("\n\n") if p.startswith("**Payments.**"))
        self.assertTrue(flat(paragraph).endswith("the paying address is public on that test network. " + m.group(1)), paragraph)

    def test_the_paragraph_names_the_id_of_the_run(self) -> None:
        tasks = {t["id"]: t["description"] for t in json.loads(read("proofline.json"))["tasks"]}
        before = re.search(r"The words, after the two sentences that stand there today: '(.+?restarts\.)'",
                           tasks["XC-405"])
        assert before is not None
        paragraph = flat(next(p for p in read("docs/legal/privacy.md").split("\n\n") if p.startswith("**Payments.**")))
        more = ", the id of its run (the request id that our answers carry)"
        self.assertIn(more + " and whether", paragraph)
        # what XC-405 named is all still named: the id is the one thing more
        self.assertTrue(paragraph.replace(more, "").endswith(before.group(1)), paragraph)

    def test_the_approval_records_that_exact_text(self) -> None:
        got = json.loads(read("docs/legal/approval.json"))["privacy.md"]
        self.assertEqual(got["sha256"], hashlib.sha256((ROOT / "docs/legal/privacy.md").read_bytes()).hexdigest())
        self.assertEqual(got["approved_by"], "the owner")
        self.assertGreaterEqual(got["approved_at"], "2026-12-22T22:12:01Z")   # the signature that approves the words

    def test_the_deploy_page_and_the_readme_say_what_stays(self) -> None:
        for rel in ("deploy/cloudflare/DEPLOY.md", "ts/mcp/README.md"):
            text = flat(read(rel)).lower()
            for part in ("what stays", "while the settlement is under way",
                         "a container that has restarted, or another one, knows nothing of",
                         "the server cannot know whether an answer arrived", "whoever paid can take the free run",
                         "hangs up at cloudflare's edge", "not known"):
                self.assertIn(part, text, rel)
        front = read("deploy/cloudflare/mcp-container/src/front.mjs")
        self.assertIn("ANSWER_TIMEOUT_MS = 180_000", front)
        charge = read("ts/mcp/src/charge.ts")
        n = {k: int(v.replace("_", "")) for k, v in re.findall(r"export const (\w+) = ([\d_]+);", charge)}
        total = (n["FRONT_ANSWER_MS"] - n["SETTLE_CALLS"] * n["FACILITATOR_TIMEOUT_MS"] - n["ANSWER_MARGIN_MS"]) // 1000
        self.assertIn(f"It has {total} s from its arrival", flat(read("deploy/cloudflare/DEPLOY.md")))


if __name__ == "__main__":
    unittest.main()
