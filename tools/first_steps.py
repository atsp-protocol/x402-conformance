#!/usr/bin/env python3
"""XC-447: do the first steps we hand to a reader work? Every address on the two pages, and every command they begin with.

    python3 tools/first_steps.py --check               the pages alone: they begin with a command, each address is whole, each
                                                       command is one this checkout has (nothing is sent)
    python3 tools/first_steps.py --live [--out FILE]   after a release: one GET for each address, and each command run once
                                                       with the published packages against a small shop, a buyer and a
                                                       facilitator that this tool starts on 127.0.0.1

A step fails when an address is gone (404, 410), fails (5xx) or gives no answer, or when a command ends with 2 or
gives no report: then the release lacks it, or one of its options. What the checks say about the small shop (0 or 1)
is not judged here. While a release is in flight, its version is in this checkout and in no registry yet: then its
commands are taken from the checkout, by XC-83's rule."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("docs/site/llms.txt", "agent/index.json")
ADDRESS = re.compile(r"https://[^\s)\"'`<>\]]+")
OURS = ("https://atsp-protocol.github.io/x402-conformance", "https://github.com/atsp-protocol/x402-conformance")
KINDS = ["address", "buyer", "facilitator", "mcp-tool", "seller", "seller-post"]
Json = dict[str, Any]

SHOP = '''import http.server, json, os
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(402); self.send_header("content-type", "application/json"); self.end_headers()
        self.wfile.write(b"{}")
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if self.path != "/mcp": return self.do_GET()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers()
        unpaid = {"isError": True, "structuredContent": {}, "content": [{"type": "text", "text": "{}"}]}
        self.wfile.write(json.dumps({"jsonrpc": "2.0", "id": asked.get("id"), "result": unpaid}).encode())
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
BUYER = '''import json, os, urllib.request, urllib.error
try: print(json.dumps({"value": urllib.request.urlopen(os.environ["X402_RESOURCE_URL"], timeout=5).read().decode()}))
except urllib.error.HTTPError as e: print(json.dumps({"error": f"HTTP {e.code}"}))
'''


def read(root: Path = ROOT) -> tuple[str, Json]:
    return (root / PAGES[0]).read_text(encoding="utf-8"), json.loads((root / PAGES[1]).read_text(encoding="utf-8"))


def addresses(root: Path = ROOT) -> list[str]:
    """Every address the two pages give, once each, without the places that a reader fills in."""
    text, index = read(root)
    listed = [*ADDRESS.findall(text), *index["addresses"].values()]
    return list(dict.fromkeys(a.rstrip(".,;:") for a in listed if "<" not in a and not a.endswith("//")))


def static_problems(root: Path = ROOT) -> list[str]:
    text, index = read(root)
    problems = []
    first = re.search(r"(?m)^## (.+)$", text)
    if not first or first[1] != "Start here":
        problems.append("llms.txt doesn't begin with 'Start here'")
    members = [k for k, v in index.items() if isinstance(v, list | dict)]
    if not members or members[0] != "start_here":
        problems.append("agent/index.json: another list stands before start_here")
    commands = index.get("start_here") or []
    if sorted(c["for"] for c in commands) != KINDS:
        problems.append("start_here hasn't one command for each kind of reader")
    for c in commands:
        shown = " ".join({"<COMMAND>": '"<COMMAND>"', "<ARGUMENTS>": "'<ARGUMENTS>'"}.get(w, w) for w in c["command"])
        if f"`{shown}`" not in text:
            problems.append(f"the command for the {c['for']} isn't the same on both pages")
        if "x402conf" in c["command"] and "--fail-on-error" not in c["command"]:
            problems.append(f"the command for the {c['for']} would end with 0 on a failed check")
    for link in re.findall(r"\]\(([^)]*)\)", text):
        if not link.startswith("https://"):
            problems.append(f"llms.txt: an address that is not whole: {link[:80]}")
    for name, a in index.get("addresses", {}).items():
        if not a.startswith(OURS):
            problems.append(f"agent/index.json: {name}: an address that is not whole, or not ours")
    return problems


def dead(url: str) -> str | None:
    """Why this address doesn't do, or None. Asked twice, ten seconds apart: one lost answer is no dead page."""
    why = ""
    for n in range(2):
        if n:
            time.sleep(float(os.environ.get("FIRST_STEPS_PAUSE", "10")))
        try:
            ask = urllib.request.Request(url, headers={"user-agent": "x402-conformance first-steps"})
            with urllib.request.urlopen(ask, timeout=30) as r:  # noqa: S310  an https address of our own pages
                if r.status == 200:
                    return None
                why = f"HTTP {r.status}"
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code not in (404, 410):   # an endpoint that takes a POST alone answers, and that's enough
                return None
            why = f"HTTP {e.code}"
        except OSError as e:
            why = f"no answer ({type(e).__name__})"
    return why


def registry_has(package: str, version: str) -> bool:
    url = (f"https://registry.npmjs.org/{package}/{version}" if package.endswith("-svm")
           else f"https://pypi.org/pypi/{package}/{version}/json")
    try:
        with urllib.request.urlopen(url, timeout=30) as r:  # noqa: S310
            return bool(r.status == 200)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def program(command: list[str], version: str, has: Callable[[str, str], bool], root: Path = ROOT) -> list[str]:
    """What to run: the published package at this checkout's version, or the checkout itself while no registry has it."""
    if command[:3] == ["npx", "-y", "x402-conformance-svm"]:
        head = (["npx", "-y", f"x402-conformance-svm@{version}"] if has("x402-conformance-svm", version)
                else ["node", str(root / "ts/dist/src/cli.js")])
        return head + command[3:]
    if command[:5] == ["pipx", "run", "--spec", "x402-conformance", "x402conf"]:
        head = (["pipx", "run", "--spec", f"x402-conformance=={version}", "x402conf"] if has("x402-conformance", version)
                else [sys.executable, "-m", "x402conf"])
        return head + command[5:]
    raise ValueError("a command that this tool doesn't know how to run")


class _Stand(BaseHTTPRequestHandler):
    """A facilitator that names one test network, and a paid address."""

    def do_GET(self) -> None:
        kinds = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}], "extensions": [], "signers": {}}
        paid = not self.path.endswith("/supported")
        self.send_response(402 if paid else 200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}" if paid else json.dumps(kinds).encode())

    def log_message(self, *_: Any) -> None:
        pass


def missing(kind: str, command: list[str], work: Path, env: Mapping[str, str]) -> str | None:
    """Run one command as the page has it, its places filled in. None when it ran and gave a report."""
    out = work / "result.json"
    out.unlink(missing_ok=True)
    try:
        p = subprocess.run(command, cwd=work, env=dict(env), capture_output=True, text=True, timeout=420)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"it could not be run ({type(e).__name__})"
    said = out.read_text(encoding="utf-8") if out.is_file() else p.stdout
    try:
        doc = json.loads(said)
    except ValueError:
        doc = None
    said_on_stderr = " ".join(p.stderr.split())[:200]
    if not isinstance(doc, dict) or not doc.get("results"):
        return f"exit {p.returncode} and no report: {said_on_stderr}"
    # Exit 0 and 1 are results, and so is 2 where the run graded nothing and its report says so: the rule of the walk
    # (tools/catalog_walk.py, command). Any other code beside a report is said as what it is, and not as "no report".
    graded_nothing = p.returncode == 2 and doc.get("verdict") == "not_graded"
    if p.returncode not in (0, 1) and not graded_nothing:
        return f"exit {p.returncode} beside a report: {said_on_stderr}"
    return None


def commands_problems(index: Json, version: str, has: Callable[[str, str], bool], root: Path = ROOT) -> list[str]:
    work = Path(tempfile.mkdtemp(prefix="first-steps-"))
    stand = ThreadingHTTPServer(("127.0.0.1", 0), _Stand)
    threading.Thread(target=stand.serve_forever, daemon=True).start()
    base = f"127.0.0.1:{stand.server_port}"
    problems = []
    try:
        (work / "shop.py").write_text(SHOP, encoding="utf-8")
        (work / "buyer.py").write_text(BUYER, encoding="utf-8")
        (work / "body.json").write_text("{}", encoding="utf-8")
        with ThreadingHTTPServer(("127.0.0.1", 0), _Stand) as free:
            port = str(free.server_port)
        env = {**os.environ, "PORT": port, "PYTHONPATH": str(root / "src")}
        for c in index["start_here"]:
            script = "buyer.py" if c["for"] == "buyer" else "shop.py"
            filled = [w.replace("https://<YOUR_FACILITATOR>", f"http://{base}").replace("https://<ADDRESS>", f"http://{base}/paid")
                      .replace("<PORT>/<PAID_ROUTE>", f"{port}/paid").replace("<COMMAND>", f"{sys.executable} {script}")
                      .replace("<PORT>/<MCP_PATH>", f"{port}/mcp").replace("<TOOL>", "paid").replace("<ARGUMENTS>", "{}")
                      .replace("<BODY_FILE>", "body.json")
                      for w in c["command"]]
            try:
                why = missing(c["for"], program(filled, version, has, root), work, env)
            except ValueError as e:
                why = str(e)
            if why:
                problems.append(f"the command for the {c['for']}: {why}")
    finally:
        stand.shutdown()
        shutil.rmtree(work, ignore_errors=True)
    return problems


def tree_version(root: Path = ROOT) -> str:
    m = re.search(r'(?m)^version = "([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"))
    return m[1] if m else ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    problems = static_problems()
    asked: list[str] = []
    if a.live:
        asked = addresses()
        problems += [f"{url}: {why}" for url in asked if (why := dead(url))]
        problems += commands_problems(read()[1], tree_version(), registry_has)
    if a.out:
        doc = {"version": tree_version(), "addresses": asked, "problems": problems}
        Path(a.out).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    more = f", {len(asked)} addresses answer, each command runs" if a.live else ""
    print("\n".join(problems) or f"first_steps: the pages are whole{more}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
