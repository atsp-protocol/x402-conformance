#!/usr/bin/env python3
"""The uptime monitor of the two hosted surfaces (XC-314).

    python3 tools/uptime.py [--hosts deploy/cloudflare/hosts.json] [--out uptime.json] [--issue]

Three checks, only on the two hosts in deploy/cloudflare/hosts.json:
  healthz      GET <mcp_base>/healthz answers 200
  initialize   POST <mcp_base>/mcp, an MCP initialize, answers 200 with a serverInfo name
  range P1     the Range's P1 case trips P1 (one unpaid GET of <range_base>/range/P1, graded by the suite)

Every request names the suite in its User-Agent and waits out a cold container's 503 with Retry-After, as an agent
does. It prints one JSON line (and writes it to --out), and exits 0 when all three pass, 1 otherwise.

--issue (the workflow) keeps one GitHub issue, labelled 'uptime': a failure opens it, or comments on it when it is
already open; a recovery comments and closes it. It needs GITHUB_TOKEN and GITHUB_REPOSITORY and writes issues only.
Nothing is committed: the project site reads the status from the latest run of uptime.yml at view time.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

HOSTS = ROOT / "deploy" / "cloudflare" / "hosts.json"
LABEL = "uptime"
TITLE = "Hosted surfaces: the uptime monitor sees a failure"
COLD_RETRIES = 6
COLD_WAIT_MAX_S = 15.0

# A fetch returns (status, headers, body). Tests pass their own, recording every URL.
Fetch = Callable[[str, str, Any], "tuple[int, dict[str, str], bytes]"]


class OffHost(Exception):
    pass


def user_agent() -> str:
    from x402conf import harness as H
    return H.user_agent()


def http_fetch(url: str, method: str = "GET", body: Any = None) -> tuple[int, dict[str, str], bytes]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"user-agent": user_agent(), "accept": "application/json, text/event-stream"}
    if data is not None:
        headers["content-type"] = "application/json"
    for attempt in range(COLD_RETRIES + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=headers),
                                        timeout=60) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            hdrs, raw = {k.lower(): v for k, v in e.headers.items()}, e.read()
            if e.code != 503 or "retry-after" not in hdrs or attempt == COLD_RETRIES:
                return e.code, hdrs, raw
            try:
                time.sleep(max(0.0, min(float(hdrs["retry-after"]), COLD_WAIT_MAX_S)))
            except ValueError:
                time.sleep(COLD_WAIT_MAX_S)
        except (urllib.error.URLError, OSError) as e:
            return 0, {}, str(e).encode()
    return 0, {}, b""


def load_hosts(path: Path | str = HOSTS) -> tuple[str, str]:
    with open(path, encoding="utf-8") as f:
        h = json.load(f)
    return h["range_base"].rstrip("/"), h["mcp_base"].rstrip("/")


def _first_json(raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8", "replace")
    for line in text.splitlines():  # Streamable HTTP may answer as an event stream
        if line.startswith("data:") and line[5:].strip():
            try:
                return json.loads(line[5:])
            except ValueError:
                pass
    try:
        doc = json.loads(text)
        return doc if isinstance(doc, dict) else {}
    except ValueError:
        return {}


def check(range_base: str, mcp_base: str, fetch: Fetch = http_fetch,
          grade: Callable[[str], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """The three checks. Every URL is built from the two bases and nothing else; any other host raises OffHost."""
    allowed = {urlparse(range_base).netloc, urlparse(mcp_base).netloc}

    def get(url: str, method: str = "GET", body: Any = None) -> tuple[int, dict[str, str], bytes]:
        if urlparse(url).netloc not in allowed:
            raise OffHost(url)
        return fetch(url, method, body)

    if grade is None:
        from x402conf import harness as H

        def grade(url: str) -> list[dict[str, Any]]:
            if urlparse(url).netloc not in allowed:
                raise OffHost(url)
            return H.run_resource(url).get("checks", [])

    results = []
    s, _, raw = get(f"{mcp_base}/healthz")
    results.append({"check": "healthz", "ok": s == 200, "http": s})
    s, _, raw = get(f"{mcp_base}/mcp", "POST", {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "x402-conformance uptime", "version": "1"}}})
    name = _first_json(raw).get("result", {}).get("serverInfo", {}).get("name")
    results.append({"check": "initialize", "ok": s == 200 and bool(name), "http": s, "server": name})
    try:
        p1 = [c for c in grade(f"{range_base}/range/P1") if str(c.get("check", "")).split(" ")[0] == "P1"]
        # The Range serves P1's planted answer with a 200. A Range that is down fails P1 as well, so the status has to be seen.
        seen = [d.get("http") if isinstance(d := c.get("detail"), dict) else None for c in p1]
        tripped = bool(p1) and all(c.get("pass") is False for c in p1) and all(h == 200 for h in seen)
        row = {"check": "range P1", "ok": tripped, "graded": len(p1), "http": seen[0] if seen else None}
        why = next((d["error"] for c in p1 if isinstance(d := c.get("detail"), dict) and "error" in d), None)
        results.append(row if tripped or why is None else {**row, "error": str(why)[:300]})
    except OffHost:
        raise
    except Exception as e:  # noqa: BLE001 - an unreachable Range is a failed check, not a crash
        results.append({"check": "range P1", "ok": False, "error": f"{type(e).__name__}: {e}"[:300]})
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"at": stamp, "range_base": range_base, "mcp_base": mcp_base,
            "ok": all(r["ok"] for r in results), "checks": results}


class Issues:
    """One labelled issue on the repository, through the GitHub REST API (issues only)."""

    def __init__(self, repo: str, token: str, api: str = "https://api.github.com"):
        self.repo, self.token, self.api = repo, token, api.rstrip("/")

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        req = urllib.request.Request(f"{self.api}/repos/{self.repo}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"authorization": f"Bearer {self.token}", "user-agent": user_agent(),
                                              "accept": "application/vnd.github+json",
                                              "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
        return json.loads(raw) if raw else None

    def open_one(self) -> dict[str, Any] | None:
        found = self._call("GET", f"/issues?state=open&labels={LABEL}&per_page=10") or []
        found = [i for i in found if "pull_request" not in i]
        return found[0] if found else None

    def record(self, run: dict[str, Any], run_url: str = "") -> str:
        """Open, comment on, or close the one issue. Returns what it did."""
        bad = [c["check"] for c in run["checks"] if not c["ok"]]
        where = f"\n\nRun: {run_url}" if run_url else ""
        detail = "```json\n" + json.dumps(run, indent=1) + "\n```"
        current = self.open_one()
        if not run["ok"]:
            text = f"At {run['at']}: failing: {', '.join(bad)}.{where}\n\n{detail}"
            if current:
                self._call("POST", f"/issues/{current['number']}/comments", {"body": text})
                return "commented"
            self._call("POST", "/issues", {"title": TITLE, "labels": [LABEL], "body": text})
            return "opened"
        if current:
            self._call("POST", f"/issues/{current['number']}/comments",
                       {"body": f"At {run['at']}: all three checks pass again.{where}"})
            self._call("PATCH", f"/issues/{current['number']}", {"state": "closed"})
            return "closed"
        return "none"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hosts", default=str(HOSTS))
    ap.add_argument("--out")
    ap.add_argument("--issue", action="store_true", help="open, comment on or close the one 'uptime' issue")
    a = ap.parse_args(argv)
    run = check(*load_hosts(a.hosts))
    if a.issue:
        repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
        if not repo or not token:
            print("uptime: --issue needs GITHUB_REPOSITORY and GITHUB_TOKEN", file=sys.stderr)
            return 2
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        run["issue"] = Issues(repo, token, os.environ.get("GITHUB_API_URL", "https://api.github.com")).record(
            run, f"{server}/{repo}/actions/runs/{run_id}" if run_id else "")
    line = json.dumps(run, sort_keys=True)
    print(line)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(line + "\n")
    return 0 if run["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
