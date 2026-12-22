#!/usr/bin/env python3
"""XC-310: the packages the remote app stores ask for, generated and never typed.

    python3 tools/store_packages.py           write store/openai, store/teams and store/connector-directory
    python3 tools/store_packages.py --check   exit 1 when a file is missing, stale or left over

The texts and the hosted tools come from registry/metadata.json, the server's address from
deploy/cloudflare/hosts.json, the pictures and the colour from docs/site/brand (the approved mark, XC-307) and the
version from the tree. Nothing here submits anything: that is the owner's own act, store by store.

    openai   an Agent Plugins package (plugin.json, mcp.json, assets), as OpenAI's plugin upload takes it
    teams    a Microsoft 365 / Teams app package: manifest.json (schema 1.30), mcptools.json, intro.md and two icons
    connector-directory   listing.json: the fields a hosted-connector directory's form asks for

The support address is in no file. Each package links the site's support page (XC-306); where a store's form wants an
e-mail address, the owner types it there.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STORE = Path("store")
PACKAGES = ("openai", "teams", "connector-directory")
AGENT_PLUGINS = "https://agent-plugins.org/schemas/1.0.0"
ROOT_FILES = (".mcp.json", "gemini-extension.json")   # XC-339
TEAMS_SCHEMA = "https://developer.microsoft.com/json-schemas/teams/v1.30/MicrosoftTeams.schema.json"


def _brand() -> Any:
    spec = importlib.util.spec_from_file_location("brand_icons", Path(__file__).resolve().parent / "brand_icons.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def load(root: Path, rel: str) -> dict[str, Any]:
    return json.loads((root / rel).read_text(encoding="utf-8"))


def text(doc: Any) -> bytes:
    """ASCII JSON: Microsoft's certification refuses other characters in its manifest and tool files."""
    return (json.dumps(doc, indent=1, ensure_ascii=True) + "\n").encode()


def fill(value: Any, range_url: str) -> Any:
    """The review prompts with the Range's own address in place of {range}."""
    if isinstance(value, dict):
        return {k: fill(v, range_url) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, range_url) for v in value]
    return value.replace("{range}", range_url) if isinstance(value, str) else value


def outline(brand: Any, mark: bytes, size: int = 32) -> bytes:
    """The mark's white line alone on a clear ground: the outline icon Teams asks for, 32 by 32."""
    line = brand.render(mark, size)
    ground = brand.colour(re.search(r'<rect [^>]*fill="([^"]+)"', mark.decode()).group(1))  # type: ignore[union-attr]
    out = bytearray()
    for i in range(0, len(line), 4):
        # the pixel lies between the ground colour and white: how far is how much of the line covers it
        out += bytes((255, 255, 255, round((line[i] - ground[0]) * 255 / (255 - ground[0]))))
    return brand.png(bytes(out), size)


def intro(m: dict[str, Any], s: dict[str, Any], mcp: str, pages: dict[str, str]) -> bytes:
    tools = "\n".join(f"- **{t['title']}** (`{t['name']}`): {t['description']}" for t in s["hosted_tools"])
    limits = "\n".join(f"- {x}" for x in s["limits"])
    return (f"# {m['title']}\n\n{s['long']}\n\n## Connect\n\nServer address: `{mcp}` (Streamable HTTP). No account and no "
            f"key are needed.\n\n## Tools\n\n{tools}\n\n## Known issues and limitations\n\n{limits}\n\n## Links\n\n"
            f"- Source code ({m['license']}): {m['repository']}\n- Website: {m['website']}\n- Support: {pages['support']}\n"
            f"- Privacy: {pages['privacy']}\n- Terms: {pages['terms']}\n").encode()


def outputs(root: Path = ROOT) -> dict[str, bytes]:
    """Every file of every package and the two files at the root of the repository (ROOT_FILES), as path -> bytes."""
    brand = _brand()
    m, hosts = load(root, "registry/metadata.json"), load(root, "deploy/cloudflare/hosts.json")
    s = m["store"]
    mark = brand.approved_mark(root)
    colour = re.search(r'<rect [^>]*fill="(#[0-9a-fA-F]{6})"', mark.decode()).group(1)  # type: ignore[union-attr]
    icon = {n: (root / brand.BRAND / f"icon-{n}.png").read_bytes() for n in brand.SIZES}
    version = re.search(r'^__version__ = "([^"]+)"', (root / "src/x402conf/__init__.py").read_text(encoding="utf-8"),
                        re.M).group(1)  # type: ignore[union-attr]
    mcp, range_url = f"{hosts['mcp_base']}/mcp", f"{hosts['range_base']}/range"
    pages = {k: m["website"] + v for k, v in s["pages"].items()}
    openai = {
        "$schema": f"{AGENT_PLUGINS}/plugin.schema.json", "name": s["slug"], "version": version,
        "description": m["description"], "author": {"name": s["publisher"], "url": m["website"]}, "homepage": m["website"],
        "repository": m["repository"], "license": m["license"], "keywords": s["keywords"],
        "extensions": {"com.openai": {
            "interface": {
                "displayName": m["title"], "shortDescription": s["short"], "longDescription": s["long"],
                "developerName": s["publisher"], "category": s["openai_category"],
                "capabilities": [t["title"] for t in s["hosted_tools"]], "websiteURL": m["website"],
                "supportURL": pages["support"], "privacyPolicyURL": pages["privacy"], "termsOfServiceURL": pages["terms"],
                "defaultPrompt": s["prompts"], "brandColor": colour, "composerIcon": "./assets/icon.png",
                "logo": "./assets/logo.png"},
            "review": {"test_cases": fill(s["review"], range_url)}}},
    }
    teams = {
        "$schema": TEAMS_SCHEMA, "manifestVersion": "1.30", "version": version,
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, m["repository"])),   # the same id for every version of this app
        "developer": {"name": s["publisher"], "websiteUrl": m["website"], "privacyUrl": pages["privacy"],
                      "termsOfUseUrl": pages["terms"]},
        "name": {"short": m["title"], "full": m["title"]}, "description": {"short": s["short"], "full": s["long"]},
        "agentConnectors": [{
            "id": s["slug"], "displayName": m["title"], "description": s["one_liner"],
            "toolSource": {"remoteMcpServer": {"mcpServerUrl": mcp, "mcpToolDescription": {"file": "mcptools.json"},
                                               "authorization": {"type": "None"}}}}],
        "icons": {"outline": "outline.png", "color": "color.png"}, "accentColor": colour,
    }
    listing = {
        "name": m["title"], "one_liner": s["one_liner"], "description": s["long"], "categories": s["connector_categories"],
        "server_url": mcp, "transport": "streamable-http", "authentication": "none", "documentation_url": m["website"],
        "privacy_policy_url": pages["privacy"], "support_url": pages["support"], "terms_url": pages["terms"],
        "icon": "icon.png", "slug": s["slug"], "reads_or_writes": "reads",
        "tools": [{k: t[k] for k in ("name", "title", "annotations")} for t in s["hosted_tools"]],
        "use_cases": s["prompts"],
    }
    files = {
        "openai/plugin.json": text(openai),
        "openai/mcp.json": text({"$schema": f"{AGENT_PLUGINS}/mcp.schema.json",
                                 "mcpServers": {s["slug"]: {"type": "streamable-http", "url": mcp}}}),
        "openai/assets/logo.png": icon[512], "openai/assets/icon.png": icon[192],
        "teams/manifest.json": text(teams),
        "teams/mcptools.json": text({"tools": [{k: t[k] for k in ("name", "title", "description", "inputSchema",
                                                                 "annotations")} for t in s["hosted_tools"]]}),
        "teams/intro.md": intro(m, s, mcp, pages), "teams/color.png": icon[192], "teams/outline.png": outline(brand, mark),
        "connector-directory/listing.json": text(listing), "connector-directory/icon.png": icon[512],
    }
    # XC-339: two directories find a server by a file at the root of its repository. Each names the hosted server and
    # nothing else, from the same values as the packages.
    root_files = {
        ".mcp.json": files["openai/mcp.json"],
        "gemini-extension.json": text({"name": s["slug"], "version": version, "description": m["description"],
                                       "mcpServers": {s["slug"]: {"httpUrl": mcp}}}),
    }
    return {f"{STORE}/{k}": v for k, v in files.items()} | root_files


def same(brand: Any, path: str, old: bytes, new: bytes) -> bool:
    """Equal bytes, or for a picture equal pixels: another zlib may pack the same picture differently."""
    if old == new:
        return True
    if not path.endswith(".png"):
        return False
    try:
        return brand.read_png(old) == brand.read_png(new)
    except Exception:  # noqa: BLE001  (not a picture this repository wrote)
        return False


def problems(root: Path) -> list[str]:
    brand, want = _brand(), outputs(root)
    out = []
    for rel, data in want.items():
        p = root / rel
        if not p.is_file():
            out.append(f"{rel} is missing")
        elif not same(brand, rel, p.read_bytes(), data):
            out.append(f"{rel} is stale")
    for package in PACKAGES:
        for p in sorted((root / STORE / package).rglob("*")):
            rel = p.relative_to(root).as_posix()
            if p.is_file() and rel not in want:
                out.append(f"{rel} is in the package and not generated")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 on a missing, stale or left-over file")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.check:
        bad = problems(root)
        for b in bad:
            print(f"store_packages: {b}: run python3 tools/store_packages.py", file=sys.stderr)
        print(f"store_packages: {len(bad)} problem(s)" if bad else "store_packages: current")
        return 1 if bad else 0
    files = outputs(root)
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    print(f"store_packages: wrote {len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
