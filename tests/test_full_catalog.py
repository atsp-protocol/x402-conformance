"""XC-324: agent/catalog.json carries every public fact about every check, each equal to the file that owns it, in one
versioned shape, and the MCP resource, the file and the hosted copy are the same bytes.

The sources are read here directly (tables split by hand, sections cut by heading), not through the generator's own
helpers, so a fault in the generator cannot agree with itself."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_coverage  # noqa: E402
from x402conf.spec import CATALOG as spec_catalog  # noqa: E402
from x402conf.spec import retired_for  # noqa: E402

MCP = os.path.join(ROOT, "ts", "mcp")
BIN = os.path.join(MCP, "dist", "src", "bin.js")
CHECK_ID = r"[A-Z]\d+[a-z]?"


def read(rel: str, root: str = ROOT) -> str:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def table(text: str, columns: int) -> dict[str, list[str]]:
    """The rows of a Markdown table whose first cell is a check id or a range of them, with '\\|' read as '|'."""
    out = {}
    for line in text.splitlines():
        cells = [c.strip().replace("\0", "|") for c in line.replace("\\|", "\0").split("|")[1:-1]]
        if len(cells) == columns and re.fullmatch(CHECK_ID + r"(-[A-Z]\d+)?", cells[0]):
            out[cells[0]] = cells
    return out


def partial_checkout(tmp: str) -> str:
    """What the generator reads, and nothing else, so a test can change a source without touching this checkout."""
    os.symlink(os.path.join(ROOT, "src"), os.path.join(tmp, "src"))
    shutil.copytree(os.path.join(ROOT, "agent"), os.path.join(tmp, "agent"))
    os.makedirs(os.path.join(tmp, "docs", "site"))
    for rel in ("check-ids.json", "SPEC.md", "FIXES.md", os.path.join("site", "llms.txt")):
        shutil.copy(os.path.join(ROOT, "docs", rel), os.path.join(tmp, "docs", rel))
    shutil.copytree(os.path.join(ROOT, "docs", "spec-snapshots"), os.path.join(tmp, "docs", "spec-snapshots"))
    return tmp


def surface(root: str, *args: str) -> int:
    tool = os.path.join(ROOT, "tools", "agent_surface.py")
    return subprocess.run([sys.executable, tool, "--root", root, *args], capture_output=True, timeout=60).returncode


def node(script: str, *args: str) -> str:
    if not shutil.which("node"):
        raise AssertionError("node is needed for this test: a missing tool fails, never skips")
    r = subprocess.run(["node", "--input-type=module", "-e", script, *args], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-800:])
    return r.stdout


def build_mcp() -> None:
    """The stdio server as it is published, built when it is missing or holds another catalogue."""
    held = os.path.join(MCP, "dist", "agent", "catalog.json")
    if os.path.exists(BIN) and os.path.exists(held) and read(held) == read("agent/catalog.json"):
        return
    npm = shutil.which("npm")
    if not npm:
        raise AssertionError("npm is needed for this test: a missing tool fails, never skips")
    for d in (os.path.join(ROOT, "ts"), MCP):
        if not os.path.isdir(os.path.join(d, "node_modules")):
            subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=d, check=True, capture_output=True, timeout=300)
        subprocess.run([npm, "run", "build"], cwd=d, check=True, capture_output=True, timeout=300)


def mcp_resources(uris: list[str]) -> list[str]:
    """Each resource's text, read from the stdio server over JSON-RPC."""
    messages = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    messages += [{"jsonrpc": "2.0", "id": i, "method": "resources/read", "params": {"uri": u}} for i, u in enumerate(uris, 1)]
    p = subprocess.Popen(["node", BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    assert p.stdin and p.stdout
    got: dict[int, str] = {}
    try:
        for m in messages:
            p.stdin.write(json.dumps(m) + "\n")
        p.stdin.flush()
        for line in p.stdout:
            a = json.loads(line)
            if a.get("id"):
                got[a["id"]] = a["result"]["contents"][0]["text"]
            if len(got) == len(uris):
                break
    finally:
        p.stdin.close()
        p.terminate()
        p.wait(timeout=20)
        p.stdout.close()
    return [got[i] for i in range(1, len(uris) + 1)]


class FullCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = read("agent/catalog.json")
        cls.catalog = json.loads(cls.text)
        cls.checks: dict[str, dict[str, Any]] = {c["id"]: c for c in cls.catalog["checks"]}

    def test_every_public_field_is_in_the_json_for_every_check_equal_to_its_source(self) -> None:
        coverage, spec = table(read("docs/COVERAGE.md"), 6), table(read("docs/SPEC.md"), 4)
        registry = json.loads(read("docs/check-ids.json"))
        ids = {e["id"]: e for e in registry["ids"]}
        anchors = {e["id"]: e.get("anchor") for e in registry["checks"]}
        fixes = "\n" + read("docs/FIXES.md")
        self.assertEqual(set(self.checks), set(coverage))
        # XC-398: a deprecated check that has a follower still runs, so it stays in the catalogue and is called deprecated there
        self.assertEqual({i for i, c in self.checks.items() if c["status"] == "active"},
                         {i for i, e in ids.items() if e["status"] == "active"})
        followed = {i for i in ids if spec_catalog[i].get("deprecated") in self.checks}
        self.assertEqual({i for i, c in self.checks.items() if c["status"] != "active"}, followed)
        self.assertEqual({ids[i]["status"] for i in followed}, {"deprecated"})
        for i, c in self.checks.items():
            with self.subTest(check=i):
                _, profile, basis, where, controls, faulty = coverage[i]
                self.assertEqual((c["profile"], c["basis"], c["where_it_runs"]), (profile, basis, where))
                self.assertEqual((len(c["controls"]), len(c["faulty_builds"])), (int(controls), int(faulty)))
                self.assertEqual((c["property"], c["first_release"]), (ids[i]["property"], ids[i]["first_release"]))
                # docs/SPEC.md: its own row, or the row of the range or family it belongs to
                row = spec[c["spec"]["row"]]
                self.assertEqual((c["spec"]["tests_that"], c["spec"]["text"]), (row[1], row[2]))
                if i in spec:
                    self.assertEqual(c["spec"]["row"], i)
                    self.assertTrue(row[1].startswith(c["title"]), "a title is the first sentence of its row")
                else:
                    family = re.match(r"[A-Z]\d+", i).group(0)  # type: ignore[union-attr]
                    self.assertIn(c["spec"]["row"], (family, "R0-R10"))
                    self.assertEqual(c["title"], ids[i]["property"])
                # docs/FIXES.md: the whole section, from its heading to the next
                section = fixes.split(f"\n## {i}\n", 1)[1].split("\n## ", 1)[0].strip("\n")
                self.assertEqual(c["fix"]["text"], section)
                self.assertTrue(c["fix"]["docs"].endswith(f"docs/FIXES.md#{i.lower()}"))
                # the quoted lines, cut from the snapshot itself; a check with no recorded lines says so
                quote, anchor = c["spec"]["quote"], anchors.get(i)
                self.assertEqual(quote is None, not anchor)
                if anchor:
                    a, b = quote["lines"]
                    lines = read(f"docs/spec-snapshots/{quote['snapshot']}/{quote['file']}").splitlines()[a - 1:b]
                    self.assertEqual(quote["text"], "\n".join(lines))
                    self.assertEqual(hashlib.sha256(quote["text"].encode()).hexdigest(), anchor["quoted_text_sha256"])
                    self.assertEqual((quote["file"], a, b), (anchor["spec_file"], anchor["line_start"], anchor["line_end"]))

    def test_the_route_and_the_statuses_say_what_the_code_does(self) -> None:
        self.assertEqual(set(build_coverage.ROUTES), set(build_coverage.RUNS))
        paid, tools = read("ts/mcp/src/paid.ts"), read("ts/mcp/src/tools.ts")
        for tool in (build_coverage.CHECK_TOOL, build_coverage.FULL_TOOL):
            self.assertIn(f'"{tool}"', paid + tools)
        # the Python harness grades S, F and P, and returns "unsupported" in one place: a first request without an answer,
        # which is P1's or S0's (XC-431); the module of P17 returns it for a list of which no row may be asked
        harness = read("src/x402conf/harness.py")
        self.assertEqual(harness.count('"unsupported"'), 1)
        self.assertIn('"status": "unsupported"', harness[harness.index("def not_answered("):].split("\ndef ")[0])
        self.assertEqual({i for i, c in self.checks.items() if i[0] in "SFP" and "unsupported" in c["statuses"]},
                         {"P1", "S0", "P17"})
        advertised = read("src/x402conf/advertised.py")
        self.assertEqual({i for i, c in self.checks.items() if "not_run" in c["statuses"]}, {"P10", "P17"})
        self.assertTrue('"unsupported"' in advertised and '"not_run"' in advertised)
        sources = {f: read(f"ts/src/{f}") for f in os.listdir(os.path.join(ROOT, "ts", "src")) if f.endswith(".ts")}
        for i, c in self.checks.items():
            with self.subTest(check=i):
                where, route = c["where_it_runs"], c["route"]
                self.assertEqual("own_ci" in route["kinds"], "Action" in where)
                self.assertEqual("hosted" in route["kinds"], bool(route["hosted"]))
                self.assertEqual("testnet_paid" in route["kinds"], "x402conf devnet" in where)
                self.assertEqual("offline_double" in route["kinds"], "x402conf offline" in where or i == "F16")
                if "live_read_only" in route["kinds"]:
                    self.assertIsNone(route["keys"], "an unpaid check signs nothing")
                    if set(route["method"]) - {"GET"}:
                        self.assertTrue(route["permission"], "off loopback, anything but a GET needs the operator's permission")
                # the module that defines the check's label says which statuses it returns
                own = [t for t in sources.values() if re.search(rf'export const {i.upper()}\s*=\s*["`]{i} ', t)]
                for t in own:
                    self.assertEqual("not_run" in c["statuses"], '"not_run"' in t)
                    labels = re.findall(r'export const ([A-Z]\d+[A-Z]?)\s*=\s*["`][A-Z]\d+[a-z]? ', t)
                    # one occasion of a check that was not asked is no word on the check (C4's and C14's own maker's word)
                    whole = re.sub(r'(occasion: [A-Z]+|\.\.\.row), status: "not_applicable"', "", t)
                    # a module that grades several checks names the one it returns the status for
                    of_it = (rf'check: {i.upper()}, [^}}]*status: "not_applicable"|say\({i.upper()}, "not_applicable"'
                             rf'|\b{i.lower()}\("not_applicable"')
                    na = (re.search(of_it, t) if len(labels) > 1
                          else 'status: "not_applicable"' in whole or "notApplicable(" in t
                          or re.search(r'\b(res|say)\("not_applicable"', t))
                    # and of a deprecated check every report says it (XC-451), whatever the module returns
                    self.assertEqual("not_applicable" in c["statuses"], bool(na or retired_for(i)))
                    # resource.ts gives it to one of its checks alone, by name: P1, when nothing answered (XC-431)
                    named = re.findall(r'\.\.\.r\((\w+), false,[^\n]*status: "unsupported"', t)
                    self.assertEqual("unsupported" in c["statuses"], i in named if named else '"unsupported"' in t)

    def test_the_catalog_validates_against_its_versioned_schema(self) -> None:
        from x402conf.discovery import Validator

        schema = json.loads(read("agent/schemas/catalog.schema.json"))
        self.assertEqual(schema["properties"]["schema"]["const"], self.catalog["schema"])
        self.assertRegex(self.catalog["schema"], r"^x402-conformance\.check-catalog/\d+$")
        one = schema["properties"]["checks"]["items"]
        for c in self.catalog["checks"]:   # one at a time: the validator counts its steps
            v = Validator(one)
            self.assertEqual((v.validate(c), v.could_not_grade, v.not_graded), ([], [], set()), c["id"])
        head = Validator({**schema, "properties": {**schema["properties"], "checks": {"type": "array", "minItems": 1}}})
        self.assertEqual(head.validate({**self.catalog, "checks": [0]}), [])
        # it can fail: a field left out, a field of the wrong kind, a status that does not exist
        c = self.catalog["checks"][0]
        for bad in ({k: v for k, v in c.items() if k != "fix"}, {**c, "title": 7}, {**c, "statuses": ["pass", "maybe"]}):
            self.assertTrue(Validator(one).validate(bad))

    def test_the_mcp_resource_the_file_and_the_hosted_copy_are_byte_equal(self) -> None:
        hosted = node(
            "const [mod, held] = process.argv.slice(1);"
            "const { wellKnown } = await import('file://' + mod);"
            "const r = wellKnown('/agent/catalog.json', {}, (await import('file://' + held)).default);"
            "if (r.status !== 200 || !r.headers.get('content-type').includes('json')) process.exit(3);"
            "if (wellKnown('/agent/catalog.json', {}).status !== 404) process.exit(4);"
            "process.stdout.write(await r.text());",
            os.path.join(ROOT, "deploy", "cloudflare", "well-known", "well-known.js"),
            os.path.join(ROOT, "deploy", "cloudflare", "well-known", "catalog.js"))
        self.assertEqual(hosted, self.text)
        front = read("deploy/cloudflare/mcp-container/src/index.js")
        self.assertIn('import catalog from "../../well-known/catalog.js";', front)
        self.assertRegex(front, r"wellKnown\([^\n]*, env, catalog\)")
        build_mcp()
        some = ["S0", "P1", "R11a", "C5", "F21"]
        whole, *entries = mcp_resources(["x402://agent/catalog", *(f"x402://checks/{i}" for i in some)])
        self.assertEqual(whole, self.text)
        for i, entry in zip(some, entries, strict=True):
            self.assertEqual(json.loads(entry), self.checks[i])
        self.assertIn("agent/catalog.json", read("docs/site/llms.txt"))

    def test_a_planted_drift_in_one_spec_line_fails_the_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            partial_checkout(tmp)
            self.assertEqual(surface(tmp), 0)
            self.assertEqual(surface(tmp, "--check"), 0)
            anchor = next(e for e in json.loads(read("docs/check-ids.json"))["checks"] if e.get("anchor"))["anchor"]
            snapshot = f"docs/spec-snapshots/{anchor['upstream_commit']}/{anchor['spec_file']}"
            first = read(snapshot).splitlines()[anchor["line_start"] - 1]
            for rel, old, new in ((snapshot, first, first + " (edited)"), ("docs/SPEC.md", "| S0 | ", "| S0 | edited: "),
                                  ("docs/FIXES.md", "\n## P1\n", "\n## P1\nedited\n")):
                with self.subTest(source=rel):
                    path, before = os.path.join(tmp, rel), read(rel)
                    self.assertIn(old, before)
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(before.replace(old, new, 1))
                    self.assertEqual(surface(tmp, "--check"), 1)
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(before)
                    self.assertEqual(surface(tmp, "--check"), 0)


if __name__ == "__main__":
    unittest.main()
