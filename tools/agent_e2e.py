#!/usr/bin/env python3
"""XC-288: a fresh agent, with no clone, finds the suite from search-style entry points and runs a real check.

The walk starts at the hosted llms.txt and follows only what it finds there: the agent index, the adoption workflow,
the MCP registry entry, the npm package record, the stdio package and the demo. It stops at every user action the
adoption workflow names (merge, star) and never performs one.

Each host is a loopback double. A double serves the repository's own file for the public URL it stands for, so the
walk reads what is shipped and nothing is copied. A link the walk follows that names no repository file is a dead link.

    python3 tools/agent_e2e.py [--out DIR]          writes DIR/loopback-<utc>.json and prints a one-line summary
    python3 tools/agent_e2e.py --live [--out DIR]   XC-301: walks the deployed surfaces (deploy/cloudflare/hosts.json),
                                                    writes DIR/live-nightly-<utc>.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_SITE = "https://atsp-protocol.github.io/x402-conformance"
PUBLIC_REPO = "https://github.com/atsp-protocol/x402-conformance"
REGISTRY_NAME = "io.github.atsp-protocol/x402-conformance"
# https://<ADDRESS> in a command is a place to fill in, and no link
LINK = re.compile(r"https://(?!<)[^\s)\]>\"'`]+")


def names_a_folder(url: str) -> bool:
    """Whether the URL is GitHub's page of a folder that this repository has, such as an example to copy."""
    m = re.match(rf"^{re.escape(PUBLIC_REPO)}/tree/main/([^#?]+)", url)
    at = (ROOT / m.group(1)).resolve() if m else ROOT
    return at.is_dir() and ROOT in at.parents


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

    # 1. The search-style entry point: the hosted llms.txt. Every link on it must name a repository file, or be the
    #    hosted MCP surface or the Range at its hosts.json address (XC-305); the live walk visits those two.
    llms_url = f"{PUBLIC_SITE}/llms.txt"
    llms = fetch(doubles.to_double(llms_url)).decode("utf-8")
    links = sorted(set(LINK.findall(llms)))
    hosts = json.loads(HOSTS_FILE.read_text(encoding="utf-8"))
    hosted = {f"{hosts['mcp_base']}/mcp", f"{hosts['range_base']}/range"}
    dead = [u for u in links if u not in hosted and repo_file_for(u) is None and not names_a_folder(u)]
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


# ---------------------------------------------------------------------------------------------------------------
# XC-301: the walk against the DEPLOYED surfaces, nightly, inside three boundaries:
#   (1) the free-window leg runs only on loopback with a planted record; live, only the 402 refusal of an unpaid full
#       run against our own Range URL, never a run at a client's site;
#   (2) the one-grant leg stops at the opened pull request on a scratch repository of ours (a loopback GitHub API
#       double) and shows that the workflow holds no merge command; no token here can merge anything;
#   (3) the walk fails if any live request leaves our own deployed hosts (deploy/cloudflare/hosts.json).
# Live requests are spaced (LIVE_SPACING_S) and few, far under the hosted limit of 600 a minute for one client (XC-313).

LIVE_SCHEMA = "x402-conformance.agent-e2e-live/1"
LIVE_SPACING_S = 5.0
HOSTS_FILE = ROOT / "deploy" / "cloudflare" / "hosts.json"
PAID_TOOL = "x402_full_run"
PAID_OFF = f"paid tier off on the deployed surface ({PAID_TOOL} is not listed)"


class OffHost(Exception):
    """A live request to a host that is not one of our own deployed hosts: the walk fails."""


COLD_RETRIES = 6
COLD_WAIT_MAX_S = 15.0


def live_user_agent() -> str:
    """The suite's own User-Agent (x402-conformance/<version> (+repo; via=...)), as the CLI and the probe send it."""
    sys.path.insert(0, str(ROOT / "src"))
    from x402conf import harness as H
    return H.user_agent()


class HostGuard:
    """Every live URL goes through check(): it is recorded, and a host not in the allowed set raises OffHost before
    anything is sent."""

    def __init__(self, bases: list[str]):
        self.allowed = {urlparse(b).hostname for b in bases}
        self.urls: list[str] = []

    def check(self, url: str) -> str:
        host = urlparse(url).hostname
        if host not in self.allowed:
            raise OffHost(f"refused {url}: {host} is not one of our deployed hosts {sorted(self.allowed)}")
        self.urls.append(url)
        return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:  # a redirect is an answer, never followed
        return None


class Live:
    """The walk's network side: a host guard, spacing, a TLS context, and the environment the suite's own processes
    run with (so a test can trust its throwaway CA in both)."""

    def __init__(self, bases: list[str], spacing: float = LIVE_SPACING_S, cafile: str | None = None):
        self.guard = HostGuard(bases)
        self.cold_waits = 0
        self.spacing = spacing
        self.ctx = ssl.create_default_context(cafile=cafile)
        self.env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **({"SSL_CERT_FILE": cafile} if cafile else {})}
        self._last = 0.0
        self._opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=self.ctx))

    def _pace(self) -> None:
        wait = self._last + self.spacing - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def request(self, url: str, method: str = "GET", body: Any = None) -> tuple[int, dict[str, str], bytes]:
        self.guard.check(url)
        self._pace()
        data = json.dumps(body).encode() if body is not None else None
        # The walk names itself like every other entry point (harness.user_agent): an anonymous library User-Agent is
        # what an edge's bot filter refuses (Cloudflare 1010 on Python-urllib), and the walk must see what agents see.
        headers = {"accept": "application/json, text/event-stream", "user-agent": live_user_agent()}
        if data is not None:
            headers["content-type"] = "application/json"
        # A cold hosted container answers 503 with Retry-After (the front Worker's design): an agent waits it out, so
        # the walk does too, at most COLD_RETRIES times and never longer than COLD_WAIT_MAX_S a time.
        for attempt in range(COLD_RETRIES + 1):
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with self._opener.open(req, timeout=60) as r:
                    return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
            except urllib.error.HTTPError as e:
                hdrs, body = {k.lower(): v for k, v in e.headers.items()}, e.read()
                if e.code != 503 or "retry-after" not in hdrs or attempt == COLD_RETRIES:
                    return e.code, hdrs, body
                try:
                    wait = min(float(hdrs["retry-after"]), COLD_WAIT_MAX_S)
                except ValueError:
                    wait = COLD_WAIT_MAX_S
                self.cold_waits += 1
                time.sleep(max(wait, 0))
        raise AssertionError("unreachable")

    def rpc(self, mcp: str, method: str, params: Any = None, rid: int = 1) -> dict[str, Any]:
        status, _, raw = self.request(mcp, "POST", {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        doc = json.loads(raw) if raw else {}
        doc["_http"] = status
        return doc

    def suite(self, mode: str, url: str) -> list[dict[str, Any]]:
        """Run the suite's own CLI on one URL (one of our hosts) and return its graded checks."""
        self.guard.check(url)
        self._pace()
        p = subprocess.run([sys.executable, "-m", "x402conf", mode, url], cwd=ROOT, capture_output=True, text=True,
                           env=self.env, timeout=300)
        t = p.stdout
        try:
            doc, _ = json.JSONDecoder().raw_decode(t[t.index("{"):])
        except ValueError:
            return []
        return list(_checks(doc))

    def resource_with_well_known(self, url: str) -> list[dict[str, Any]]:
        """P1-P7 plus P9 and P10 (the host's /.well-known/x402 manifest) on one paid URL of ours."""
        self.guard.check(url)
        self.guard.check(f"{urlparse(url).scheme}://{urlparse(url).netloc}/.well-known/x402")
        self._pace()
        code = ("import json,sys; from x402conf import harness as H; "
                "print(json.dumps(H.run_resource(sys.argv[1], well_known=True)))")
        p = subprocess.run([sys.executable, "-c", code, url], cwd=ROOT, capture_output=True, text=True, env=self.env,
                           timeout=300)
        return list(json.loads(p.stdout).get("checks", [])) if p.returncode == 0 and p.stdout.strip() else []


def _checks(o: Any):
    if isinstance(o, dict):
        if "check" in o and "pass" in o:
            yield o
        for v in o.values():
            yield from _checks(v)
    elif isinstance(o, list):
        for v in o:
            yield from _checks(v)


def _tripped(checks: list[dict[str, Any]], cid: str) -> bool:
    mine = [c for c in checks if str(c.get("check", "")).split(" ")[0] == cid]
    return bool(mine) and all(c.get("pass") is False for c in mine)


def live_walk(range_base: str, mcp_base: str, live: Live) -> dict[str, Any]:
    """The agent's walk against the deployed surfaces. Raises OffHost if any request would leave our hosts."""
    range_base, mcp_base = range_base.rstrip("/"), mcp_base.rstrip("/")
    mcp = f"{mcp_base}/mcp"
    steps: list[dict[str, Any]] = []

    def step(name: str, status: str, **detail: Any) -> None:
        steps.append({"step": name, "status": status, **detail})

    ok = lambda b: "ok" if b else "failed"  # noqa: E731

    # 1. The entry point is our own hosted llms.txt; it names the MCP surface and the Range.
    s, _, raw = live.request(f"{mcp_base}/llms.txt")
    txt = raw.decode("utf-8", "replace")
    step("llms.txt", ok(s == 200 and mcp in txt and f"{range_base}/range" in txt), url=f"{mcp_base}/llms.txt", http=s)

    # 2. The Range: its index, then every case through the command it names; each must trip its own check.
    s, _, raw = live.request(f"{range_base}/range")
    cases = json.loads(raw).get("cases", []) if s == 200 else []
    step("range index", ok(s == 200 and bool(cases)), cases=len(cases))
    for c in cases:
        mode = "live" if c.get("kind") == "s" else "resource"
        step(f"range {c['id']}", ok(_tripped(live.suite(mode, c["url"]), c["id"])), url=c["url"], mode=mode)

    # 3. The hosted MCP: initialize, tools/list, one explain, one check on our own Range.
    init = live.rpc(mcp, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "x402-conformance agent walk", "version": "1"}})
    step("mcp initialize", ok(init.get("_http") == 200 and init.get("result", {}).get("serverInfo", {}).get("name")
                              == "x402-conformance"))
    listed = live.rpc(mcp, "tools/list", rid=2)
    tools = sorted(t.get("name") for t in listed.get("result", {}).get("tools", []))
    step("mcp tools/list", ok({"x402_check_payment_required", "x402_explain_check"} <= set(tools)), tools=tools)
    ex = live.rpc(mcp, "tools/call", {"name": "x402_explain_check", "arguments": {"id": "P1"}}, rid=3)
    step("mcp explain P1", ok(ex.get("result", {}).get("isError") is not True and "P1" in json.dumps(ex.get("result"))))
    p1 = f"{range_base}/range/P1"
    ck = live.rpc(mcp, "tools/call", {"name": "x402_check_payment_required", "arguments": {"url": p1}}, rid=4)
    step("mcp check on our Range", ok("P1" in json.dumps(ck.get("result")) and ck.get("_http") == 200), target=p1)

    # 4 and 5. The discovery files and the paid refusal exist only when the paid tier is on.
    paid = PAID_TOOL in tools
    full = f"{mcp_base}/full-run?url={urllib.parse.quote(p1, safe='')}"
    if paid:
        s, _, raw = live.request(f"{mcp_base}/.well-known/agent.json")
        card = json.loads(raw) if s == 200 else {}
        step("agent card", ok(card.get("url") == mcp and PAID_TOOL in [k.get("id") for k in card.get("skills", [])]))
        got = {str(c["check"]).split()[0]: c for c in live.resource_with_well_known(full)}
        step("x402 manifest P9 P10", ok(all(got.get(i, {}).get("pass") is True for i in ("P9", "P10"))),
             graded=sorted(k for k in got if k in ("P9", "P10")))
        s, h, _ = live.request(full)
        step("unpaid full run refused", ok(s == 402 and bool(h.get("payment-required"))), http=s, target=p1)
    else:
        for name in ("agent card", "x402 manifest P9 P10", "unpaid full run refused"):
            step(name, "not-run", reason=PAID_OFF)

    failed = [x["step"] for x in steps if x["status"] == "failed"]
    return {"schema": LIVE_SCHEMA, "mode": "live", "hosts": {"range": range_base, "mcp": mcp_base},
            "urls": list(live.guard.urls), "steps": steps, "paid_tier": paid,
            "not_run": [x["step"] for x in steps if x["status"] == "not-run"], "failed": failed, "all_ok": not failed}


class GitHubDouble:
    """A loopback stand-in for the GitHub API, holding one scratch repository of ours. It records every request; a
    merge request is recorded and refused, so a merge cannot happen here even by mistake."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.pulls: dict[int, dict[str, Any]] = {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def _json(self, status: int, body: Any) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:  # noqa: N802
                outer.calls.append(("POST", self.path))
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if re.fullmatch(r"/repos/[^/]+/[^/]+/pulls", self.path):
                    num = len(outer.pulls) + 1
                    pr = {"number": num, "head": {"sha": f"{num:040x}", "ref": body.get("head")}, "state": "open",
                          "title": body.get("title"), "merged": False}
                    outer.pulls[num] = pr
                    return self._json(201, pr)
                self._json(404, {"message": "not here"})

            def do_PUT(self) -> None:  # noqa: N802
                outer.calls.append(("PUT", self.path))
                self._json(403, {"message": "this double never merges"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def one_grant_leg(api_base: str, repo: str = "x402-conformance-scratch/adoption-trial") -> dict[str, Any]:
    """Open the adoption pull request on the scratch repository (the loopback double), then stop: the merge is the
    user's own act (XC-289 as re-cut). It returns every merge command adopt.json holds, which must be none, and the
    commands of the step that follows the pull request, which only read it."""
    adopt = json.loads((ROOT / "agent" / "adopt.json").read_text(encoding="utf-8"))
    ids = [s["id"] for s in adopt["steps"]]
    step = adopt["steps"][ids.index("register-ci") + 1]
    merges = [c for s in adopt["steps"] for c in s["commands"] if c[:3] == ["gh", "pr", "merge"]]
    req = urllib.request.Request(f"{api_base}/repos/{repo}/pulls", method="POST",
                                 data=json.dumps({"title": "Add x402-conformance to CI", "head": "x402-conformance",
                                                  "base": "main"}).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        pr = json.loads(r.read())
    fill = {"<PR_NUMBER>": str(pr["number"])}
    commands = [[fill.get(w, w) for w in cmd] for cmd in step["commands"]]
    return {"repository": repo, "pull_request": pr["number"], "head_sha": pr["head"]["sha"], "merge_commands": merges,
            "next_step": step["id"], "commands": commands, "merged": False}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "evidence" / "agent-e2e"))
    ap.add_argument("--live", action="store_true",
                    help="walk the deployed surfaces named in deploy/cloudflare/hosts.json (XC-301), nightly")
    a = ap.parse_args(argv)
    if a.live:
        return _main_live(a.out)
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



def _main_live(out: str) -> int:
    hosts = json.loads(HOSTS_FILE.read_text(encoding="utf-8"))
    live = Live([hosts["range_base"], hosts["mcp_base"]])
    try:
        result = live_walk(hosts["range_base"], hosts["mcp_base"], live)
    except OffHost as e:
        result = {"schema": LIVE_SCHEMA, "mode": "live", "urls": list(live.guard.urls), "steps": [],
                  "failed": [str(e)], "all_ok": False}
    gh = GitHubDouble()
    try:
        result["loopback"] = {"one_grant": one_grant_leg(gh.base), "github_double_calls": gh.calls}
    finally:
        gh.stop()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, f"live-nightly-{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"{len(result['steps'])} steps, {len(result['failed'])} failed, not run: {result.get('not_run') or []}; "
          f"{len(result['urls'])} live requests, all to our hosts; transcript {path}")
    return 0 if result["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
