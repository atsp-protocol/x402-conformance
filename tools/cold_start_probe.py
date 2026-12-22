#!/usr/bin/env python3
"""XC-356: does the hosted MCP server answer its very first caller after a start? One run, measured from outside.

It sends ONE MCP tools/list to the MCP host of deploy/cloudflare/hosts.json, with no retry of its own, then five more.
tools/list is used because the edge never answers it from its cache. The front Worker says in X-Container-Start-Ms how
long it held a request for a start; an answer from a ready container carries no such header.

  PASS      the first call was answered 200 with the header, and the five after it 200 without it        exit 0
  FAIL      the first call was not 200, or a later one was not 200 or carries the header                 exit 1
  NOT COLD  the first call was answered 200 without the header: a ready container, nothing was measured  exit 3

The seconds are recorded and decide nothing. A host other than the one in hosts.json stops the probe before any request.

    python3 tools/cold_start_probe.py --live --go    the one live run, right after the owner's deploy and on the owner's
                                                     go: writes evidence/cold-start/live-<utc>.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
HOSTS_FILE = ROOT / "deploy" / "cloudflare" / "hosts.json"
SCHEMA = "x402-conformance.cold-start/1"
METHOD = "tools/list"
WARM_CALLS = 5
START_HEADER = "x-container-start-ms"
CACHE_HEADER = "x402-conformance-cache"
TIMEOUT_S = 60.0
EXITS = {"PASS": 0, "FAIL": 1, "NOT COLD": 3}

# A send returns (status, headers in lower case). Status 0: no answer came.
Send = Callable[[str, bytes, "dict[str, str]"], "tuple[int, dict[str, str]]"]


class OffHost(Exception):
    """The address is not the MCP host of hosts.json."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None


def send_once(url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str]]:
    """One POST. No retry, and a redirect is not followed: it would lead to another host."""
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT_S) as r:
            r.read()
            return r.status, {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        e.read()
        return e.code, {k.lower(): v for k, v in e.headers.items()}
    except (urllib.error.URLError, OSError):
        return 0, {}


def mcp_base(hosts_file: Path = HOSTS_FILE) -> str:
    return json.loads(hosts_file.read_text(encoding="utf-8"))["mcp_base"].rstrip("/")


def run(base: str, send: Send = send_once, hosts_file: Path = HOSTS_FILE) -> dict[str, Any]:
    """One first call and, whatever it said, five later ones. The record; nothing is written."""
    own = urlsplit(mcp_base(hosts_file))
    asked = urlsplit(base)
    if (asked.scheme, asked.netloc) != (own.scheme, own.netloc):
        raise OffHost(f"{base} is not the MCP host of {hosts_file.name}: nothing was sent")
    url = base.rstrip("/") + "/mcp"
    urls: list[str] = []
    headers = {"content-type": "application/json", "accept": "application/json, text/event-stream",
               "user-agent": "x402-conformance-cold-start-probe"}

    def call(n: int) -> dict[str, Any]:
        body = json.dumps({"jsonrpc": "2.0", "id": n, "method": METHOD, "params": {}}).encode()
        urls.append(url)
        began = time.monotonic()
        status, got = send(url, body, headers)
        ms = got.get(START_HEADER)
        return {"status": status, "seconds": round(time.monotonic() - began, 3), "retry_after": got.get("retry-after"),
                "start_ms": int(ms) if ms is not None and ms.isascii() and ms.isdigit() else ms,
                "from_cache": got.get(CACHE_HEADER) == "hit", "retried": 0}

    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    first = call(1)
    warm = [call(n) for n in range(2, 2 + WARM_CALLS)]
    return {"schema": SCHEMA, "run_at": at, "method": METHOD, "urls": urls, "first": first, "warm": warm,
            "verdict": verdict(first, warm)}


def verdict(first: dict[str, Any], warm: list[dict[str, Any]]) -> str:
    if first["status"] != 200:
        return "FAIL"
    if first["start_ms"] is None:
        return "NOT COLD"
    held = type(first["start_ms"]) is int and 0 < first["start_ms"] <= first["seconds"] * 1000 and not first["from_cache"]
    ready = len(warm) == WARM_CALLS and all(w["status"] == 200 and w["start_ms"] is None for w in warm)
    return "PASS" if held and ready else "FAIL"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="XC-356: one measured first call to the hosted MCP server after a start.")
    ap.add_argument("--live", action="store_true", help="send the calls to the MCP host of deploy/cloudflare/hosts.json")
    ap.add_argument("--go", action="store_true", help="the owner's go for this one run")
    a = ap.parse_args(argv)
    if not (a.live and a.go):
        print("cold_start_probe: nothing sent. The one live run is --live --go, right after the owner's deploy.")
        return 2
    record = run(mcp_base())
    out = ROOT / "evidence" / "cold-start" / f"live-{record['run_at'].replace('-', '').replace(':', '')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"cold_start_probe: {record['verdict']}: first {record['first']}; written to {out.relative_to(ROOT)}")
    return EXITS[record["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
