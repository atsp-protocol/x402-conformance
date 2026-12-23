"""XC-383: the hosted server's AI catalog and server card: what they hold, that the front answers both by itself, that a
hand-edited file fails, and that the one live read asks our own host only."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ai_catalog as A  # noqa: E402

BASE = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))["mcp_base"]
RECORD = json.loads((ROOT / "ts/mcp/server.json").read_text(encoding="utf-8"))


class Catalog(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog, self.card = A.from_module((ROOT / A.MODULE).read_text(encoding="utf-8"))
        self.entries = {e["type"]: e for e in self.catalog["entries"]}

    def test_the_catalog_holds_three_entries_each_with_identifier_type_one_of_url_or_data_and_two_to_five_questions(
            self) -> None:
        self.assertEqual(self.catalog["specVersion"], "1.0")
        self.assertTrue(self.catalog["host"]["displayName"])
        self.assertEqual(set(self.entries), {"application/a2a-agent-card+json", "application/mcp-server-card+json",
                                             "application/agent-skills+md"})
        self.assertEqual(len(self.catalog["entries"]), 3)
        publisher = re.escape(BASE.removeprefix("https://"))
        for e in self.catalog["entries"]:
            self.assertRegex(e["identifier"], rf"^urn:air:{publisher}:[a-z0-9./-]+:[a-z]+$")   # under the hosted name
            self.assertEqual(("url" in e) + ("data" in e), 1)
            self.assertTrue(e["url"].startswith("https://"))
            self.assertTrue(e["description"])
            self.assertTrue(2 <= len(e["representativeQueries"]) <= 5)
            self.assertTrue(all(q.endswith("?") for q in e["representativeQueries"]))
        self.assertEqual(len({e["identifier"] for e in self.catalog["entries"]}), 3)
        self.assertEqual(self.entries["application/a2a-agent-card+json"]["url"], f"{BASE}/.well-known/agent-card.json")
        self.assertEqual(self.entries["application/mcp-server-card+json"]["url"], f"{BASE}/mcp/server-card")
        skill = self.entries["application/agent-skills+md"]["url"].split("/main/", 1)[1]
        self.assertTrue((ROOT / skill).is_file(), skill)
        # a question names only checks that exist
        known = {c["id"] for c in json.loads((ROOT / "agent/catalog.json").read_text(encoding="utf-8"))["checks"]}
        asked = " ".join(q for e in self.catalog["entries"] for q in e["representativeQueries"])
        self.assertLessEqual(set(re.findall(r"\b[A-Z]\d+[a-z]?\b", asked)), known)

    def test_the_server_card_holds_what_its_schema_requires_and_the_one_remote_address(self) -> None:
        # the four members schema.json requires at the commit the tool names, inside its limits, and the address
        self.assertEqual(set(self.card), {"$schema", "name", "version", "description", "remotes"})
        self.assertEqual(self.card["$schema"], "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json")
        self.assertRegex(self.card["name"], r"^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$")
        self.assertRegex(self.card["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(1 <= len(self.card["description"]) <= 100)
        self.assertEqual(self.card["remotes"], [{"type": "streamable-http", "url": f"{BASE}/mcp"}])
        source = (ROOT / "tools/ai_catalog.py").read_text(encoding="utf-8")
        page = " ".join((ROOT / "docs/USING.md").read_text(encoding="utf-8").split())
        # the tool names what it was written against, the page says it may change
        for commit in ("26273d71ca20", "28db12c9b4a3"):
            self.assertIn(commit, source)
        self.assertIn("The server card's format is experimental and may change", page)

    def test_both_agree_with_the_registry_record_on_name_and_version(self) -> None:
        mcp = self.entries["application/mcp-server-card+json"]
        self.assertEqual((self.card["name"], self.card["version"], self.card["description"]),
                         (RECORD["name"], RECORD["version"], RECORD["description"]))
        self.assertEqual((mcp["version"], mcp["description"]), (RECORD["version"], RECORD["description"]))
        self.assertTrue(mcp["displayName"].startswith(RECORD["title"]))
        self.assertEqual(self.card["remotes"], RECORD["remotes"])
        with tempfile.TemporaryDirectory() as tmp:   # two sources that disagree make no document
            root = Path(tmp)
            for rel in ("agent/index.json", "ts/mcp/server.json", A.HOSTS):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / rel, root / rel)
            for change in ({"version": "9.9.9"}, {"remotes": [{"type": "streamable-http", "url": "https://other.example/mcp"}]},
                           {"remotes": [*RECORD["remotes"], *RECORD["remotes"]]}):
                (root / "ts/mcp/server.json").write_text(json.dumps({**RECORD, **change}), encoding="utf-8")
                with self.assertRaises(SystemExit):
                    A.documents(root)

    def test_the_front_answers_both_without_the_container_and_with_their_media_types(self) -> None:
        from tests import test_edge_cache as EC

        script = """
const { default: front } = await import("./mcp-container/src/index.js");
const reached = [];
const env = { SUITE_VERSION: "SV", MCP_BASE: "https://mcp.example.test", RANGE_BASE: "https://range.example.test",
  MCP: { getByName: () => ({ fetch: async (req) => { reached.push(req.url); return new Response("container"); } }) } };
const out = {};
for (const p of ["/.well-known/ai-catalog.json", "/mcp/server-card", "/llms.txt"]) {
  const r = await front.fetch(new Request("https://mcp.invalid" + p), env, {});
  out[p] = { status: r.status, type: r.headers.get("content-type"), cors: r.headers.get("access-control-allow-origin"),
    body: await r.text() };
}
console.log(JSON.stringify({ out, reached }));
"""
        r = EC.run_node(script, EC.stub_durable_object)
        for path, media, doc in ((A.CATALOG_PATH, A.CATALOG_TYPE, self.catalog), (A.CARD_PATH, A.CARD_TYPE, self.card)):
            got = r["out"][path]
            self.assertEqual((got["status"], got["type"], got["cors"]), (200, media, "*"))
            self.assertEqual(json.loads(got["body"]), doc)
        self.assertIn("https://mcp.example.test/.well-known/ai-catalog.json", r["out"]["/llms.txt"]["body"])
        self.assertEqual(r["reached"], [], "neither wakes the container")

    def test_neither_document_carries_a_trust_claim_or_a_paid_tool(self) -> None:
        def members(doc: Any) -> set[str]:
            if isinstance(doc, dict):
                return set(doc) | {m for v in doc.values() for m in members(v)}
            return {m for v in doc for m in members(v)} if isinstance(doc, list) else set()

        found = members(self.catalog) | members(self.card)
        for claim in ("signature", "additionalSignatures", "trustManifests", "trustManifest", "attestations", "provenance",
                      "digest", "publisher", "identityType", "_meta"):
            self.assertNotIn(claim, found)
        text = json.dumps([self.catalog, self.card]).lower()
        for word in ("x402_full_run", "full-run", "full external assessment", "certif", "trusted", "endorse", "range.",
                     "/range"):
            self.assertNotIn(word, text)
        # every address in them is ours: the hosted server, this repository, and the schema the card names
        for url in re.findall(r"https?://[^\"\s]+", text):
            self.assertTrue(url.startswith((BASE, "https://github.com/atsp-protocol/x402-conformance",
                                            "https://raw.githubusercontent.com/atsp-protocol/x402-conformance/",
                                            "https://static.modelcontextprotocol.io/schemas/v1/")), url)

    def test_a_hand_edited_file_fails_the_check(self) -> None:
        self.assertEqual(A.stale(), [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("agent/index.json", "ts/mcp/server.json", A.HOSTS, A.MODULE, A.PAGE):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / rel, root / rel)
            self.assertEqual(A.stale(root), [])
            for rel, old, new in ((A.MODULE, "never serves", "Never serves"), (A.PAGE, 'rel="ai-catalog"', 'rel="ard"'),
                                  (A.HOSTS, BASE, "https://mcp.example.com")):
                text = (root / rel).read_text(encoding="utf-8")
                (root / rel).write_text(text.replace(old, new, 1), encoding="utf-8")
                if rel == A.HOSTS:   # another address, and the registry's record still names the old one
                    with self.assertRaises(SystemExit):
                        A.stale(root)
                else:
                    self.assertEqual(A.stale(root), [rel])
                (root / rel).write_text(text, encoding="utf-8")
            (root / A.MODULE).unlink()
            self.assertEqual(A.stale(root), [A.MODULE])
        page = (ROOT / A.PAGE).read_text(encoding="utf-8")
        self.assertEqual(page.count('rel="ai-catalog"'), 1)
        self.assertLess(page.index('rel="ai-catalog"'), page.index("</head>"))

    def test_a_live_read_asks_no_host_but_the_one_in_hosts_json(self) -> None:
        sent: list[tuple[str, str]] = []
        served = {BASE + A.CATALOG_PATH: (200, A.CATALOG_TYPE, json.dumps(self.catalog).encode()),
                  BASE + A.CARD_PATH: (200, A.CARD_TYPE, json.dumps(self.card).encode())}

        def send(url: str, accept: str) -> tuple[int, str, bytes]:
            sent.append((url, accept))
            return served[url]

        def release(version: Any) -> tuple[dict[str, Any], dict[str, Any]] | None:
            return (self.catalog, self.card) if version == self.card["version"] else None

        for base in ("https://mcp.example.com", BASE.replace("https://", "http://"), BASE + ".example.com", BASE + ":8443"):
            with self.assertRaises(A.OffHost):
                A.read_live(base, send, release=release)
        self.assertEqual(sent, [], "no request before the host is known")
        good = A.read_live(BASE, send, release=release)
        self.assertEqual((good["verdict"], good["problems"], good["version"]), ("PASS", [], RECORD["version"]))
        self.assertEqual(sent, [(BASE + A.CATALOG_PATH, A.CATALOG_TYPE), (BASE + A.CARD_PATH, A.CARD_TYPE)])
        for path, answer, says in (
                (A.CARD_PATH, (200, A.CARD_TYPE, json.dumps({**self.card, "description": "x"}).encode()),
                 "the documents differ"),
                (A.CATALOG_PATH, (503, "", b""), "not two times 200"),
                (A.CATALOG_PATH, (200, "text/html", json.dumps(self.catalog).encode()), "the media types were"),
                (A.CARD_PATH, (200, A.CARD_TYPE, b"<html>"), "is no release that has these documents")):
            before = served[BASE + path]
            served[BASE + path] = answer
            bad = A.read_live(BASE, send, release=release)
            served[BASE + path] = before
            self.assertEqual(bad["verdict"], "FAIL")
            self.assertTrue(any(says in p for p in bad["problems"]), bad["problems"])
            # a verdict somebody wrote over is not believed
            self.assertTrue(A.problems({**bad, "verdict": "PASS", "problems": []}, release=release))
        for version in ("0.0.1", "--help", "2.0.0:README.md", None):
            self.assertIsNone(A.released(version))
        run = subprocess.run([sys.executable, str(ROOT / "tools/ai_catalog.py"), "--live"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("nothing sent", run.stdout)


if __name__ == "__main__":
    unittest.main()
