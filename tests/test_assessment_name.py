"""XC-320: the paid hosted run is the Full External Assessment, and every text that describes it says what it runs.

"Full run" can be read as all the catalogue's checks. The hosted process can run only the checks ts/mcp/src/paid.ts
lists in ASSESSES: those of one unpaid GET, R16a and R24 (with a permission record, XC-318) and D1 (with a
facilitator). A project running the whole suite in its own CI is a different thing (the matrix's tier 2,
docs/MATRIX.md) and keeps its words. The discovery files are rendered with the paid tier on, as the hosted surface
serves them, not read as source."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "Full External Assessment"
CHECKS = ("P1-P7", "R16a", "R24", "D1", "permission record")
ENV = {"MCP_BASE": "https://mcp.example.test", "RANGE_BASE": "https://range.example.test", "SUITE_VERSION": "2.0.0",
       "X402_PAID_FACILITATOR": "https://facilitator.example.test", "X402_PAID_NETWORKS": "eip155:84532",
       "X402_PAID_PAY_TO_EVM": "0x000000000000000000000000000000000000dEaD", "X402_PAID_AMOUNT": "10000",
       "X402_PAID_PUBLIC_BASE": "https://mcp.example.test"}
# What the paid run was called, and any wording that makes it the whole suite.
OLD = re.compile(r"full read-only (x402 conformance )?run|full x402 run|paid full run|^- full run \(", re.I | re.M)
WHOLE = re.compile(r"(?<!not )(?<!never )\b(all 99|all (the )?checks|every check|the (whole|full|entire) suite)\b", re.I)


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def joined(ts: str) -> str:
    """TypeScript string pieces ("a " + "b") as one string."""
    return re.sub(r'["`]\s*\+\s*["`]', "", ts)


def assesses() -> dict[str, list[str]]:
    """The checks the paid run grades, by what it needs for them: ASSESSES, the list the run takes its steps from."""
    m = re.search(r"export const ASSESSES = \{(.*?)\} as const;", read("ts/mcp/src/paid.ts"), re.S)
    assert m, "ts/mcp/src/paid.ts: ASSESSES is missing"
    return {k: v.split() for k, v in re.findall(r'(\w+): "([^"]+)"', m.group(1))}


def spelled(ids: list[str]) -> str:
    """The ids as paid.ts spells them: three or more in a row are a range."""
    parts: list[str] = []
    i = 0
    while i < len(ids):
        m, j = re.fullmatch(r"([A-Z]+)(\d+)", ids[i]), i + 1
        while m and j < len(ids) and ids[j] == f"{m[1]}{int(m[2]) + j - i}":
            j += 1
        parts += [f"{ids[i]}-{ids[j - 1]}"] if j - i > 2 else ids[i:j]
        i = j
    return f"{', '.join(parts[:-1])} and {parts[-1]}" if len(parts) > 1 else parts[0]


def named(text: str) -> set[str]:
    """Every check id a text names, its ranges written out."""
    ids: set[str] = set()
    for a, lo, b, hi in re.findall(r"\b([A-Z])(\d+)-([A-Z])(\d+)\b", text):
        assert a == b, f"a range over two families: {a}{lo}-{b}{hi}"
        ids |= {f"{a}{n}" for n in range(int(lo), int(hi) + 1)}
    return ids | set(re.findall(r"\b[PRD]\d+[a-z]?\b", text))


def rendered() -> dict[str, str]:
    node = shutil.which("node")
    assert node, "node is needed to render the discovery files: a missing tool fails, never skips"
    js = ("import(process.argv[1]).then((m) => { const e = JSON.parse(process.argv[2]); const c = m.agentCard(e), "
          "x = m.manifest(e); console.log(JSON.stringify({ card: c.skills.filter((s) => s.id === 'x402_full_run')"
          ".map((s) => `${s.name}. ${s.description}`).join(''), manifest: x.resources[0].description, "
          "llms: m.llmsTxt(e) })); })")
    p = subprocess.run([node, "-e", js, os.path.join(ROOT, "deploy/cloudflare/well-known/well-known.js"),
                        json.dumps(ENV)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-600:]
    return json.loads(p.stdout)


def texts() -> dict[str, str]:
    """Every passage that describes the paid hosted run, by where a customer reads it."""
    paid = joined(read("ts/mcp/src/paid.ts"))
    const = re.search(r"export const ASSESSMENT = `([^;]+; [^;]+; [^;`]+)`;", paid)
    tool = re.search(r"mcp\.registerTool\(PAID_TOOL, \{(.*?)inputSchema", paid, re.S)
    assert const and tool, "ts/mcp/src/paid.ts: ASSESSMENT or the paid tool's registration is missing"
    has = assesses()
    sentence = re.sub(r"\$\{spelled\(ASSESSES\.(\w+)\)\}", lambda m: spelled(has[m[1]]), const.group(1))
    row = next(ln for ln in read("ts/mcp/README.md").split("\n") if ln.startswith("| `x402_full_run` |"))
    guide = read("docs/GUIDE.md")
    about = " ".join(next((p for p in guide.split("\n\n") if NAME in p), "").split())
    seen = rendered()
    llms = next(ln for ln in seen["llms"].split("\n") if "/full-run" in ln)
    api = json.loads(read("docs/site/openapi.json"))["paths"]["/full-run"]["get"]
    return {"the 402 description": sentence, "the MCP tool": tool.group(1).replace("${ASSESSMENT}", sentence),
            "ts/mcp/README.md": row, "the agent card": seen["card"], "the x402 manifest": seen["manifest"],
            "the hosted llms.txt": llms, "docs/GUIDE.md": about,
            "the OpenAPI document": f"{api['summary']}. {api['description']}"}


class AssessmentName(unittest.TestCase):
    def test_every_customer_facing_text_names_the_full_external_assessment_and_its_checks(self) -> None:
        for where, text in texts().items():
            with self.subTest(where=where):
                for want in (NAME, *CHECKS):
                    self.assertIn(want, text)
                self.assertRegex(text, r"(local|your own CI|self-hosted)", "it says where the other checks run")
        for rel in ("RELEASES.md", "docs/RELEASES.md", "docs/ROADMAP.md"):
            self.assertIn(NAME, " ".join(read(rel).split()), rel)
        paid = read("ts/mcp/src/paid.ts")
        self.assertEqual(paid.count("description: ASSESSMENT,"), 2, "the HTTP and the MCP 402 share one description")
        self.assertEqual(texts()["the x402 manifest"], texts()["the 402 description"], "the manifest states the 402's terms")

    def test_the_list_in_every_text_is_the_list_the_run_grades(self) -> None:
        has = assesses()
        self.assertEqual(set(has), {"get", "permission", "facilitator"})
        want = {i for ids in has.values() for i in ids}
        for where, text in texts().items():
            with self.subTest(where=where):
                self.assertEqual(named(text), want)
                self.assertIn(spelled(has["get"]), text, "the ids of the GET stand together, as the 402 spells them")
        # the comparison sees one check too few, one too many and a range that is one too long
        text = texts()["the 402 description"]
        for wrong in (text.replace(" and P15", ""), text + " P14.", text.replace("P11-P13", "P11-P14")):
            with self.subTest(wrong=wrong):
                self.assertNotEqual(named(wrong), want)

    def test_no_text_calls_it_a_run_of_the_whole_suite_or_of_all_checks(self) -> None:
        for where, text in texts().items():
            with self.subTest(where=where):
                self.assertIsNone(WHOLE.search(text), text)
                self.assertIsNone(OLD.search(text), text)
        files = subprocess.run(["git", "ls-files", "*.md", "*.html", "*.txt", "*.json", "*.yaml", "ts/mcp/src/*.ts",
                                "deploy/cloudflare/well-known/*.js"], cwd=ROOT, capture_output=True, text=True, check=True)
        for rel in files.stdout.split():
            # the signed contract, its table, past proposals and the changelog's history keep the words they were written in
            if rel.startswith(("docs/proposals/", "evidence/", "matrix/")) or rel in ("proofline.json", "docs/VV.md",
                                                                                      "CHANGELOG.md"):
                continue
            with self.subTest(file=rel):
                self.assertIsNone(OLD.search(joined(read(rel))), rel)

    def test_the_tool_name_and_the_route_are_unchanged(self) -> None:
        self.assertIn('export const PAID_TOOL = "x402_full_run";', read("ts/mcp/src/paid.ts"))
        self.assertIn('=== "/full-run"', read("ts/mcp/src/http.ts"))
        self.assertIn(f"{ENV['MCP_BASE']}/full-run", texts()["the hosted llms.txt"])


if __name__ == "__main__":
    unittest.main()
