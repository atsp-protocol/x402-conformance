#!/usr/bin/env python3
"""XC-288: a fresh agent, with no clone, finds the suite from search-style entry points and runs a real check.

The walk starts at the hosted llms.txt and follows only what it finds there: the agent index, the adoption workflow,
the MCP registry entry, the npm package record, the stdio package and the demo. It stops at every user action the
adoption workflow names (merge, star) and never performs one.

Each host is a loopback double. A double serves the repository's own file for the public URL it stands for, so the
walk reads what is shipped and nothing is copied. A link the walk follows that names no repository file is a dead link.

    python3 tools/agent_e2e.py [--out DIR]     writes DIR/loopback-<utc>.json and prints a one-line summary
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_SITE = "https://atsp-protocol.github.io/x402-conformance"
PUBLIC_REPO = "https://github.com/atsp-protocol/x402-conformance"
REGISTRY_NAME = "io.github.atsp-protocol/x402-conformance"
LINK = re.compile(r"https://[^\s)\]>\"'`]+")


def repo_file_for(url: str) -> Path | None:
    """The repository file a public URL stands for, or None when it names none (a dead link)."""
    if url.startswith(PUBLIC_SITE):
        rest = url[len(PUBLIC_SITE):].split("#")[0].split("?")[0].strip("/")
        candidates = [ROOT / "docs" / "site" / rest / "index.html", ROOT / "docs" / "site" / rest,
                      ROOT / rest, ROOT / "docs" / "site" / f"{rest}.html"]
        # the Pages deploy (.github/workflows/pages.yml) copies agent/** and AGENTS.md under agent/
        if rest == "agent/AGENTS.md":
            candidates.insert(0, ROOT / "AGENTS.md")
        if rest == "":
            candidates = [ROOT / "docs" / "site" / "index.html"]
    elif url.startswith(PUBLIC_REPO):
        rest = url[len(PUBLIC_REPO):].split("#")[0].strip("/")
        m = re.match(r"^(?:blob|tree)/main/(.+)$", rest)
        if rest in ("", "readme"):
            candidates = [ROOT / "README.md"]
        elif m:
            candidates = [ROOT / m.group(1)]
        else:
            candidates = []
    else:
        return None
    for c in candidates:
        try:
            if c.resolve().is_file() and ROOT in c.resolve().parents:
                return c.resolve()
        except OSError:
            continue
    return None


def double_path(url: str) -> str:
    """The loopback path the walk fetches for a public URL."""
    if url.startswith(PUBLIC_SITE):
        return "/site/" + url[len(PUBLIC_SITE):].split("#")[0].lstrip("/")
    return "/repo/" + url[len(PUBLIC_REPO):].split("#")[0].lstrip("/")


class Doubles:
    """Loopback doubles of each host the walk can reach: the site, the repository, the MCP registry and npm."""

    def __init__(self) -> None:
        self.origin = ""
        self.server: ThreadingHTTPServer | None = None

    def start(self) -> str:
        class H(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("content-type", ctype)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                path = unquote(urlparse(self.path).path)
                if path.startswith("/site/") or path == "/site":
                    rel = path[len("/site/"):].strip("/")
                    f = repo_file_for(f"{PUBLIC_SITE}/{rel}")
                elif path.startswith("/repo/"):
                    f = repo_file_for(f"{PUBLIC_REPO}/blob/main/{path[len('/repo/'):]}")
                elif path.startswith("/registry/v0/servers/"):
                    name = path[len("/registry/v0/servers/"):]
                    if name != REGISTRY_NAME:
                        return self._send(404, b'{"error":"not found"}', "application/json")
                    body = (ROOT / "ts" / "mcp" / "server.json").read_bytes()
                    return self._send(200, body, "application/json")
                elif path.startswith("/npm/"):
                    name = path[len("/npm/"):]
                    pkg = json.loads((ROOT / "ts" / "mcp" / "package.json").read_text(encoding="utf-8"))
                    if name != pkg.get("name"):
                        return self._send(404, b'{"error":"not found"}', "application/json")
                    body = json.dumps({"name": pkg["name"], "version": pkg["version"],
                                       "bin": pkg.get("bin"), "repository": pkg.get("repository")}).encode()
                    return self._send(200, body, "application/json")
                else:
                    f = None
                if f is None:
                    return self._send(404, b"not found", "text/plain")
                ctype = "text/html" if f.suffix == ".html" else "application/json" if f.suffix == ".json" \
                    else "text/plain; charset=utf-8"
                self._send(200, f.read_bytes(), ctype)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.origin

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    def to_double(self, url: str) -> str:
        return self.origin + double_path(url)


def stdio_tools(bin_js: Path) -> list[str] | None:
    """Start the stdio server and return the names of the tools it lists, or None if it does not answer."""
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "agent-e2e", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    try:
        p = subprocess.run(["node", str(bin_js)], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in p.stdout.splitlines():
        try:
            reply = json.loads(line)
        except ValueError:
            continue
        if reply.get("id") == 2 and "result" in reply:
            return [t.get("name", "") for t in reply["result"].get("tools", [])]
    return None


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read()


def ensure_stdio_built() -> None:
    """Build the stdio package in CI's order (ts, then ts/mcp) when its entry point is missing, as the parity runner
    does for its harnesses (XC-174). It never skips: without node or npm the build raises and the test fails."""
    if (ROOT / "ts" / "mcp" / "dist" / "src" / "bin.js").is_file():
        return
    for folder in (ROOT / "ts", ROOT / "ts" / "mcp"):
        for cmd in (["npm", "ci", "--no-audit", "--no-fund"], ["npm", "run", "build"]):
            subprocess.run(cmd, cwd=folder, check=True, timeout=900)


def walk(doubles: Doubles) -> dict[str, Any]:
    """The agent's walk. Each step records its url, its outcome and what it found."""
    steps: list[dict[str, Any]] = []

    def step(name: str, ok: bool, **detail: Any) -> bool:
        steps.append({"step": name, "ok": ok, **detail})
        return ok

    # 1. The search-style entry point: the hosted llms.txt. Every link on it must name a repository file.
    llms_url = f"{PUBLIC_SITE}/llms.txt"
    llms = fetch(doubles.to_double(llms_url)).decode("utf-8")
    links = sorted(set(LINK.findall(llms)))
    dead = [u for u in links if repo_file_for(u) is None]
    step("llms.txt", not dead and bool(links), url=llms_url, links=len(links), dead_links=dead)

    # 2. The agent index, which llms.txt names.
    index_url = f"{PUBLIC_SITE}/agent/index.json"
    if not step("agent index", index_url in links, url=index_url):
        return _finish(steps, gates=[], check=None)
    index = json.loads(fetch(doubles.to_double(index_url)))

    # 3. The adoption workflow, which the index names. The agent reads its user actions and stops at each one.
    adopt_url = f"{PUBLIC_SITE}/agent/adopt.json"
    adopt_ok = step("adoption workflow", adopt_url in links and bool(index.get("machine_readable")),
                    url=adopt_url)
    adopt = json.loads(fetch(doubles.to_double(adopt_url))) if adopt_ok else {}
    gates = list(adopt.get("autonomy", {}).get("user_actions", []))

    # 4. The MCP registry entry the index names; it names the npm package.
    entry = next((e for e in index.get("entry_points", []) if e.get("kind") == "mcp"), None)
    reg_ok = step("mcp registry", bool(entry) and entry.get("registry_name") == REGISTRY_NAME)
    server = json.loads(fetch(doubles.origin + f"/registry/v0/servers/{REGISTRY_NAME}")) if reg_ok else {}
    pkg_id = next((p.get("identifier") for p in server.get("packages", []) if p.get("registryType") == "npm"), None)
    step("registry names the npm package", pkg_id == entry.get("package") if entry else False, package=pkg_id)

    # 5. The npm package record, then the stdio package it names.
    npm_ok = False
    if pkg_id:
        npm = json.loads(fetch(doubles.origin + f"/npm/{pkg_id}"))
        npm_ok = step("npm package record", npm.get("version") == server.get("version"), version=npm.get("version"))
    # 5b. The stdio package: build it if missing, start it and ask it for its tools over MCP (initialize, tools/list).
    ensure_stdio_built()
    stdio = ROOT / "ts" / "mcp" / "dist" / "src" / "bin.js"
    tools = stdio_tools(stdio) if stdio.is_file() else None
    step("stdio package lists its tools", npm_ok and bool(tools), path="ts/mcp/dist/src/bin.js", tools=tools,
         reason=None if stdio.is_file() else "not built: run npm ci and npm run build in ts/mcp first")

    # 6. The demo: a real check run against a bundled mock on loopback.
    demo = subprocess.run([sys.executable, "-m", "x402conf", "demo"], cwd=ROOT, capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, timeout=300)
    summary = next((ln for ln in demo.stdout.splitlines() if "checks pass" in ln), "")
    check = {"command": "x402conf demo", "returncode": demo.returncode, "summary": summary}
    step("demo check result", demo.returncode == 0 and bool(summary), **check)

    # 7. The consent gates: the agent stops at each user action, and performs none.
    for g in gates:
        step(f"consent gate: {g}", True, gate=g, performed=False)
    return _finish(steps, gates=gates, check=check)


def _finish(steps: list[dict[str, Any]], gates: list[str], check: dict[str, Any] | None) -> dict[str, Any]:
    return {"schema": "x402-conformance.agent-e2e/1", "mode": "loopback", "steps": steps,
            "gates": gates, "check": check, "all_ok": all(s["ok"] for s in steps)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "evidence" / "agent-e2e"))
    a = ap.parse_args(argv)
    doubles = Doubles()
    doubles.start()
    try:
        result = walk(doubles)
    finally:
        doubles.stop()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"loopback-{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    bad = [s["step"] for s in result["steps"] if not s["ok"]]
    print(f"{len(result['steps'])} steps, {len(bad)} not ok{': ' + ', '.join(bad) if bad else ''}; transcript {path}")
    return 0 if result["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
