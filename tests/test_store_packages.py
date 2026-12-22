"""XC-310: the store packages hold no typed value, the Teams manifest fits Microsoft's schema 1.30, and --check fails on
a stale package. store/schemas/teams-1.30.json is the part of that schema the manifest uses; it refuses anything else."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("store_packages", ROOT / "tools" / "store_packages.py")
packages = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(packages)  # type: ignore[union-attr]

SOURCES = ("registry/metadata.json", "deploy/cloudflare/hosts.json", "src/x402conf/__init__.py", "docs/site/brand/mark.svg",
           "docs/site/brand/approval.json", "docs/site/brand/icon-512.png", "docs/site/brand/icon-192.png",
           "docs/site/brand/icon-48.png")
# Words of the package formats themselves, which name no fact about this project.
FORMAT = {"streamable-http", "none", "None", "reads", "1.30", "mcptools.json", "outline.png", "color.png", "icon.png",
          "./assets/icon.png", "./assets/logo.png", packages.TEAMS_SCHEMA, f"{packages.AGENT_PLUGINS}/plugin.schema.json",
          f"{packages.AGENT_PLUGINS}/mcp.schema.json"}


def strings(o: Any) -> set[str]:
    if isinstance(o, dict):
        return set().union(*(strings(v) for v in o.values())) if o else set()
    if isinstance(o, list):
        return set().union(*(strings(v) for v in o)) if o else set()
    return {o} if isinstance(o, str) else set()


def copy(tmp: str) -> Path:
    root = Path(tmp)
    for rel in SOURCES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, root / rel)
    shutil.copytree(ROOT / "store", root / "store")
    for rel in packages.ROOT_FILES:
        shutil.copy(ROOT / rel, root / rel)
    return root


def run(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = packages.main(["--root", str(root), *args])
    return rc, out.getvalue()


class StorePackages(unittest.TestCase):
    def test_every_package_value_comes_from_metadata_hosts_or_icons(self) -> None:
        m = json.loads((ROOT / "registry/metadata.json").read_text(encoding="utf-8"))
        hosts = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))
        mark = (ROOT / "docs/site/brand/mark.svg").read_text(encoding="utf-8")
        known = strings(packages.fill(m, hosts["range_base"] + "/range")) | {hosts["mcp_base"] + "/mcp"}
        known |= {m["website"] + v for v in m["store"]["pages"].values()} | set(re.findall(r"#[0-9a-f]{6}", mark))
        for rel in ("openai/plugin.json", "openai/mcp.json", "teams/manifest.json", "teams/mcptools.json",
                    "connector-directory/listing.json"):
            raw = (ROOT / "store" / rel).read_bytes()
            self.assertTrue(raw.isascii(), rel)
            doc = json.loads(raw)
            loose = strings(doc) - known - FORMAT - {doc.get("version")}
            self.assertLessEqual(loose, {doc["id"]} if rel == "teams/manifest.json" else set(), rel)
        for rel, data in packages.outputs(ROOT).items():   # no address of ours but the hosted one, and no e-mail address
            if not rel.endswith(".png"):
                self.assertIsNone(re.search(rb"workers\.dev|[\w.+-]+@[\w-]+\.[a-z]{2,}", data), rel)
        brand = ROOT / "docs/site/brand"
        for made, source in (("openai/assets/logo.png", "icon-512.png"), ("openai/assets/icon.png", "icon-192.png"),
                             ("teams/color.png", "icon-192.png"), ("connector-directory/icon.png", "icon-512.png")):
            self.assertEqual((ROOT / "store" / made).read_bytes(), (brand / source).read_bytes(), made)
        with tempfile.TemporaryDirectory() as tmp:   # other sources give other packages, with nothing of ours left in them
            root = copy(tmp)
            (root / "deploy/cloudflare/hosts.json").write_text(json.dumps(
                {"mcp_base": "https://mcp.example.test", "range_base": "https://range.example.test"}), encoding="utf-8")
            other = json.loads(json.dumps(m).replace("atsp-protocol", "someone-else").replace("Optitransfer", "Another"))
            (root / "registry/metadata.json").write_text(json.dumps(other), encoding="utf-8")
            for rel, data in packages.outputs(root).items():
                if not rel.endswith(".png"):
                    self.assertIsNone(re.search(rb"x402conformance\.dev|atsp-protocol|Optitransfer", data), rel)

    def test_the_teams_manifest_validates_against_schema_1_30(self) -> None:
        from x402conf.discovery import Validator

        schema = json.loads((ROOT / "store/schemas/teams-1.30.json").read_text(encoding="utf-8"))
        manifest = json.loads((ROOT / "store/teams/manifest.json").read_text(encoding="utf-8"))
        v = Validator(schema)
        self.assertEqual((v.validate(manifest), v.could_not_grade), ([], []))
        # the one rule this validator does not grade, checked here: every kind of sign-in but 'None' names a reference
        self.assertEqual(v.not_graded, {"if", "then"})
        auth = manifest["agentConnectors"][0]["toolSource"]["remoteMcpServer"]["authorization"]
        self.assertTrue(auth == {"type": "None"} or auth.get("referenceId"), auth)
        for bad in ({**manifest, "manifestVersion": "1.29"}, {**manifest, "id": "not-a-guid"}, {**manifest, "extra": 1},
                    {k: x for k, x in manifest.items() if k != "icons"}, {**manifest, "accentColor": "blue"},
                    {**manifest, "description": {**manifest["description"], "short": "x" * 81}}):
            self.assertTrue(Validator(schema).validate(bad))
        teams = ROOT / "store/teams"
        named = {manifest["icons"]["color"]: 192, manifest["icons"]["outline"]: 32}
        for name, size in named.items():
            self.assertEqual(struct.unpack(">II", (teams / name).read_bytes()[16:24]), (size, size), name)
        w, _, px = packages._brand().read_png((teams / "outline.png").read_bytes())
        self.assertEqual({px[i:i + 3] for i in range(0, len(px), 4)}, {b"\xff\xff\xff"}, "the outline icon is white")
        self.assertEqual((px[3], max(px[3::4])), (0, 255), "on a clear ground")
        server = manifest["agentConnectors"][0]["toolSource"]["remoteMcpServer"]
        self.assertTrue((teams / server["mcpToolDescription"]["file"]).is_file())
        # the length limits the stores publish for the other two packages
        ui = json.loads((ROOT / "store/openai/plugin.json").read_text(encoding="utf-8"))["extensions"]["com.openai"]
        for key, most in (("displayName", 30), ("shortDescription", 30), ("longDescription", 4000), ("developerName", 80)):
            self.assertLessEqual(len(ui["interface"][key]), most, key)
        self.assertLessEqual(max(len(p) for p in ui["interface"]["defaultPrompt"]), 128)
        self.assertEqual([len(ui["review"]["test_cases"][k]) for k in ("positive", "negative")], [5, 3])
        listing = json.loads((ROOT / "store/connector-directory/listing.json").read_text(encoding="utf-8"))
        for key, most in (("name", 100), ("one_liner", 200), ("description", 2000), ("categories", 5)):
            self.assertLessEqual(len(listing[key]), most, key)

    def test_check_fails_on_a_planted_stale_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = copy(tmp)
            self.assertEqual(run(root, "--check")[0], 0)
            for rel in sorted(packages.outputs(root)):
                p = root / rel
                good = p.read_bytes()
                if rel.endswith(".png"):
                    w, h, px = packages._brand().read_png(good)
                    p.write_bytes(packages._brand().png(px[:-1] + bytes([px[-1] ^ 1]), w))
                else:
                    p.write_bytes(good.replace(b"x402", b"x403", 1))
                self.assertIn(f"{rel} is stale", run(root, "--check")[1])
                p.unlink()
                self.assertIn(f"{rel} is missing", run(root, "--check")[1])
                p.write_bytes(good)
            (root / "store/teams/notes.txt").write_text("left over", encoding="utf-8")
            self.assertIn("not generated", run(root, "--check")[1])
            (root / "store/teams/notes.txt").unlink()
            meta = root / "registry/metadata.json"
            meta.write_text(meta.read_text(encoding="utf-8").replace("Optitransfer", "Another"), encoding="utf-8")
            self.assertEqual(run(root, "--check")[0], 1, "the source moved and the packages did not")
            run(root)
            self.assertEqual(run(root, "--check")[0], 0)

    def test_the_described_tools_are_the_ones_the_hosted_server_lists(self) -> None:
        from tests.test_full_catalog import build_mcp

        build_mcp()
        dist = ROOT / "ts" / "mcp" / "dist" / "src"
        script = ("const [d] = process.argv.slice(1); const { HOSTED_TOOLS } = await import(`file://${d}/http.js`);"
                  "const { createServer } = await import(`file://${d}/server.js`);"
                  "const { Client } = await import('@modelcontextprotocol/sdk/client/index.js');"
                  "const { InMemoryTransport } = await import('@modelcontextprotocol/sdk/inMemory.js');"
                  "const c = new Client({ name: 't', version: '0' }); const [a, b] = InMemoryTransport.createLinkedPair();"
                  "await Promise.all([createServer(HOSTED_TOOLS).connect(b), c.connect(a)]);"
                  "console.log(JSON.stringify((await c.listTools()).tools)); await c.close();")
        p = subprocess.run(["node", "--input-type=module", "-e", script, str(dist)], cwd=ROOT / "ts" / "mcp",
                           capture_output=True, text=True, timeout=60, env=dict(os.environ))
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        keys = ("name", "title", "description", "inputSchema", "annotations")
        served = [{k: t.get(k) for k in keys} for t in json.loads(p.stdout)]
        described = json.loads((ROOT / "registry/metadata.json").read_text(encoding="utf-8"))["store"]["hosted_tools"]
        self.assertEqual(described, served, "registry/metadata.json store.hosted_tools differs from the server's tools/list")


class RootFiles(unittest.TestCase):
    """XC-339: .mcp.json and gemini-extension.json at the root name the hosted server and nothing else."""

    def test_both_root_files_hold_only_values_from_metadata_and_hosts(self) -> None:
        m = json.loads((ROOT / "registry/metadata.json").read_text(encoding="utf-8"))
        hosts = json.loads((ROOT / "deploy/cloudflare/hosts.json").read_text(encoding="utf-8"))
        hosted = hosts["mcp_base"] + "/mcp"
        known = strings(m) | {hosted}
        want = packages.outputs(ROOT)
        self.assertEqual(set(packages.ROOT_FILES), {rel for rel in want if "/" not in rel})
        for rel in packages.ROOT_FILES:
            raw = (ROOT / rel).read_bytes()
            self.assertEqual(raw, want[rel], f"{rel} is not what the generator writes")
            doc = json.loads(raw)
            self.assertEqual(strings(doc) - known - FORMAT - {doc.get("version")}, set(), rel)
            servers = doc["mcpServers"]
            self.assertEqual(list(servers), [m["store"]["slug"]], rel)
            (server,) = servers.values()
            self.assertEqual([v for k, v in server.items() if k in ("url", "httpUrl")], [hosted], rel)
            self.assertLessEqual(set(server), {"type", "url", "httpUrl"}, f"{rel} starts nothing on the user's machine")
            self.assertIsNone(re.search(rb"workers\.dev|[\w.+-]+@[\w-]+\.[a-z]{2,}", raw), rel)

    def test_the_check_fails_on_a_planted_stale_root_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = copy(tmp)
            self.assertEqual(run(root, "--check")[0], 0)
            for rel in packages.ROOT_FILES:
                p = root / rel
                good = p.read_bytes()
                p.write_bytes(good.replace(b"x402conformance.dev", b"example.test", 1))
                rc, out = run(root, "--check")
                self.assertEqual(rc, 1)
                self.assertIn(f"{rel} is stale", out)
                p.unlink()
                self.assertIn(f"{rel} is missing", run(root, "--check")[1])
                p.write_bytes(good)
            self.assertEqual(run(root, "--check")[0], 0)


if __name__ == "__main__":
    unittest.main()
