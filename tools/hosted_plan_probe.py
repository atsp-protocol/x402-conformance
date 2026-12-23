#!/usr/bin/env python3
"""XC-372: does the hosted MCP server hand out the adoption plan of its own version? One read after the owner's deploy.

It sends ONE tools/list and ONE call of x402_adoption_plan for the path ci to the MCP host of deploy/cloudflare/hosts.json, and
nothing else: no retry, no redirect followed. The answers are data: they are compared and hashed, and nothing in them is
followed. A host other than the one in hosts.json stops the probe before any request.

  PASS   the tool is listed, and the steps handed out equal those of agent/adopt.json at the version the server gives   exit 0
  FAIL   anything else; the record says what                                                                            exit 1

    python3 tools/hosted_plan_probe.py --live --go            the one live read, on the owner's go: writes
                                                              evidence/hosted-plan/live-<utc>.json
    python3 tools/hosted_plan_probe.py --verify-record FILE   hold a record against hosts.json and the release's own file
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
HOSTS_FILE = ROOT / "deploy" / "cloudflare" / "hosts.json"
SCHEMA = "x402-conformance.hosted-plan/1"
TOOL = "x402_adoption_plan"
PATH = "ci"
STEP_PATHS = ("ci", "end")   # what ts/mcp/src/plan.ts takes for the path ci
TIMEOUT_S = 60.0
LARGEST = 4 * 1024 * 1024
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
Json = dict[str, Any]
# A send returns (status, body). Status 0: no answer came.
Send = Callable[[str, bytes], "tuple[int, bytes]"]


class OffHost(Exception):
    """The address is not the MCP host of hosts.json."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None


def send_once(url: str, body: bytes) -> tuple[int, bytes]:
    headers = {"content-type": "application/json", "accept": "application/json, text/event-stream",
               "user-agent": "x402-conformance-hosted-plan-probe"}
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT_S) as r:
            return r.status, r.read(LARGEST)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, OSError):
        return 0, b""


def mcp_base(hosts_file: Path = HOSTS_FILE) -> str:
    base: str = json.loads(hosts_file.read_text(encoding="utf-8"))["mcp_base"]
    return base.rstrip("/")


def result_of(body: bytes) -> Json:
    """The result of a JSON-RPC answer, plain or as one server-sent event; {} when there is none."""
    text = body.decode("utf-8", "replace")
    data = re.findall(r"^data: ?(.*)$", text, re.M)
    try:
        doc = json.loads(data[-1] if data and not text.lstrip().startswith("{") else text)
    except (ValueError, RecursionError):
        return {}
    result = doc.get("result") if isinstance(doc, dict) else None
    return result if isinstance(result, dict) else {}


def steps_sha256(steps: Any) -> str:
    return hashlib.sha256(json.dumps(steps, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def released_steps(version: Any) -> list[Json] | None:
    """The steps of the path in agent/adopt.json at the release of this version, from git; None when there is none."""
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return None
    show = ["git", "-C", str(ROOT), "show", f"refs/tags/v{version}:agent/adopt.json"]
    r = subprocess.run(show, capture_output=True, text=True)
    return [s for s in json.loads(r.stdout)["steps"] if s["path"] in STEP_PATHS] if r.returncode == 0 else None


def problems(record: Json, hosts_file: Path = HOSTS_FILE) -> list[str]:
    """What keeps a record from being a pass, worked out from its facts and never from its own verdict."""
    own, found = f"{mcp_base(hosts_file)}/mcp", []
    if record.get("schema") != SCHEMA:
        found.append(f"schema is not {SCHEMA}")
    if record.get("urls") != [own, own]:
        found.append(f"the two requests did not both go to {own}")
    if TOOL not in (record.get("tools") or []):
        found.append(f"the server does not list {TOOL}")
    steps = released_steps(record.get("version"))
    if steps is None:
        found.append("the version the server gave is no release of this repository")
    elif record.get("steps_sha256") != steps_sha256(steps):
        found.append(f"the steps differ from agent/adopt.json at {record['version']}")
    return found


def run(base: str, send: Send = send_once, hosts_file: Path = HOSTS_FILE) -> Json:
    """One list and one call. The record; nothing is written."""
    own, asked = urlsplit(mcp_base(hosts_file)), urlsplit(base)
    if (asked.scheme, asked.netloc) != (own.scheme, own.netloc):
        raise OffHost(f"{base} is not the MCP host of {hosts_file.name}: nothing was sent")
    url = f"{own.scheme}://{own.netloc}/mcp"
    urls: list[str] = []
    statuses: list[int] = []

    def ask(n: int, method: str, params: Json) -> Json:
        urls.append(url)
        status, body = send(url, json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}).encode())
        statuses.append(status)
        return result_of(body) if status == 200 else {}

    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    listed = ask(1, "tools/list", {}).get("tools")
    names = sorted(str(t.get("name")) for t in listed if isinstance(t, dict)) if isinstance(listed, list) else []
    plan = ask(2, "tools/call", {"name": TOOL, "arguments": {"path": PATH}}).get("structuredContent")
    plan = plan if isinstance(plan, dict) else {}
    record: Json = {"schema": SCHEMA, "run_at": at, "urls": urls, "statuses": statuses, "tools": names, "path": PATH,
                    "version": plan.get("suite_version"), "steps_sha256": steps_sha256(plan.get("steps"))}
    record["problems"] = problems(record, hosts_file)
    record["verdict"] = "FAIL" if record["problems"] else "PASS"
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--live", action="store_true", help="send the two requests to the MCP host of deploy/cloudflare/hosts.json")
    ap.add_argument("--go", action="store_true", help="the owner's go for this one read")
    ap.add_argument("--verify-record", metavar="FILE")
    a = ap.parse_args(argv)
    if a.verify_record:
        record = json.loads(Path(a.verify_record).read_text(encoding="utf-8"))
        found = problems(record)
        print("\n".join(found) if found else f"{a.verify_record}: the hosted plan is that of {record['version']}")
        return 1 if found else 0
    if not (a.live and a.go):
        print("hosted_plan_probe: nothing sent. The one live read is --live --go, after the owner's deploy.")
        return 2
    record = run(mcp_base())
    out = ROOT / "evidence" / "hosted-plan" / f"live-{record['run_at'].replace('-', '').replace(':', '')}.json"
    out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"hosted_plan_probe: {record['verdict']}: {'; '.join(record['problems']) or record['version']}; "
          f"written to {out.relative_to(ROOT)}")
    return 1 if record["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
