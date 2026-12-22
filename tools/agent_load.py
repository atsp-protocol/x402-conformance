#!/usr/bin/env python3
"""XC-304: one live run of 100 simulated agents on our own hosted surfaces.

Each agent walks the real agent path, once: GET <mcp_base>/llms.txt, MCP initialize, tools/list, one
x402_explain_check, and one x402_check_payment_required of a Range case at <range_base>/range/<id>. The agents start
together. The hosted surface limits one client only past 600 requests a minute, counted in each container (XC-313); a
shared limiter holds the MCP calls to half of that, so the run shows that every agent completes correctly, not raw
throughput. The seven Range cases and the explain answers are cached at the edge for a minute, so most answers come
from there: the run says how many, and shows little of the queue behind them.

The run stops on: a request to any host but the two in deploy/cloudflare/hosts.json (refused before it is sent);
more than 5% 5xx; 1000 requests in all, retries included. It never calls x402_full_run, GET /full-run or anything
that could settle a payment. A 429 or 503 with Retry-After is waited out, retried and counted busy, never failed.

    python3 tools/agent_load.py --live --go     the one live run (the owner's go): writes
                                                evidence/agent-load/live-<utc>.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
HOSTS_FILE = ROOT / "deploy" / "cloudflare" / "hosts.json"
SCHEMA = "x402-conformance.agent-load/1"
AGENTS = 100
REQUEST_CAP = 1000
MAX_5XX_SHARE = 0.05
MIN_FOR_5XX_RULE = 20          # the 5xx share is judged once this many answers are in
MCP_PER_MINUTE = 300           # half of the hosted 600 a minute for one client, which each container counts alone
MAX_RETRY_AFTER_S = 120
CASES = ("P1", "P2", "P3", "P4", "P5", "P6", "P7")
FORBIDDEN = ("x402_full_run", "/full-run")


class Stop(Exception):
    """A stop rule fired: the run ends and says why."""


class Limiter:
    """At most `per_minute` calls in any 60 s, shared by every agent."""

    def __init__(self, per_minute: float):
        self.gap = 60.0 / per_minute if per_minute else 0.0
        self.next = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next)
            self.next = at + self.gap
        if at > now:
            time.sleep(at - now)


class Run:
    def __init__(self, mcp_base: str, range_base: str, allowed_hosts: set[str], *, agents: int = AGENTS,
                 cap: int = REQUEST_CAP, mcp_per_minute: float = MCP_PER_MINUTE, max_retry_after: float = MAX_RETRY_AFTER_S):
        self.mcp_base, self.range_base = mcp_base.rstrip("/"), range_base.rstrip("/")
        self.mcp = f"{self.mcp_base}/mcp"
        self.allowed = allowed_hosts
        self.agents, self.cap, self.max_retry_after = agents, cap, max_retry_after
        self.limiter = Limiter(mcp_per_minute)
        self.lock = threading.Lock()
        self.requests = 0
        self.five_xx = 0
        self.answers = 0
        self.busy = 0
        self.cache_hits = 0
        self.full_run_calls = 0
        self.latencies: list[float] = []
        self.urls: list[str] = []
        self.stopped: str | None = None
        self.completed = 0
        self.failures: list[str] = []

    # --- the stop rules, checked before each request is sent --------------------------------------------------
    def _admit(self, url: str, body: Any) -> None:
        with self.lock:
            if self.stopped:
                raise Stop(self.stopped)
            text = url + (json.dumps(body) if body is not None else "")
            if any(f in text for f in FORBIDDEN):
                self.full_run_calls += 1
                self.stopped = f"refused a full-run call: {url}"
                raise Stop(self.stopped)
            if urlparse(url).hostname not in self.allowed:
                self.stopped = f"refused {url}: not one of the hosts in hosts.json {sorted(self.allowed)}"
                raise Stop(self.stopped)
            if self.requests >= self.cap:
                self.stopped = f"the request cap of {self.cap} was reached"
                raise Stop(self.stopped)
            self.requests += 1
            self.urls.append(url)

    def _record(self, status: int, latency: float, headers: dict[str, str]) -> None:
        with self.lock:
            self.answers += 1
            self.latencies.append(latency)
            if headers.get("x402-conformance-cache") == "hit":
                self.cache_hits += 1
            if status >= 500 and status != 503:
                self.five_xx += 1
            if self.answers >= MIN_FOR_5XX_RULE and self.five_xx / self.answers > MAX_5XX_SHARE and not self.stopped:
                self.stopped = f"more than {MAX_5XX_SHARE:.0%} 5xx ({self.five_xx} of {self.answers})"

    def request(self, url: str, method: str = "GET", body: Any = None) -> tuple[int, dict[str, str], bytes]:
        """One request, retried while the answer is 429 or 503 with Retry-After (waited out, counted busy)."""
        while True:
            if url.startswith(self.mcp):
                self.limiter.wait()
            self._admit(url, body)
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(url, data=data, method=method, headers={
                "accept": "application/json, text/event-stream", **({"content-type": "application/json"} if data else {})})
            t0 = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    status, headers, raw = r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
            except urllib.error.HTTPError as e:
                status, headers, raw = e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()
                e.close()
            self._record(status, (time.monotonic() - t0) * 1000.0, headers)
            retry = headers.get("retry-after")
            if status in (429, 503) and retry is not None:
                with self.lock:
                    self.busy += 1
                try:
                    wait = float(retry)
                except ValueError:
                    wait = self.max_retry_after
                time.sleep(min(max(wait, 0.0), self.max_retry_after))
                continue
            return status, headers, raw

    def rpc(self, method: str, params: Any, rid: int) -> dict[str, Any]:
        status, _, raw = self.request(self.mcp, "POST", {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if status != 200:
            raise AssertionError(f"{method}: HTTP {status}")
        return json.loads(raw)

    # --- one agent --------------------------------------------------------------------------------------------
    def agent(self, n: int) -> None:
        try:
            status, _, raw = self.request(f"{self.mcp_base}/llms.txt")
            if status != 200 or self.mcp.encode() not in raw:
                raise AssertionError(f"llms.txt: HTTP {status}")
            init = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": f"x402-conformance load agent {n}", "version": "1"}}, 1)
            if init.get("result", {}).get("serverInfo", {}).get("name") != "x402-conformance":
                raise AssertionError("initialize: not the x402-conformance server")
            tools = {t.get("name") for t in self.rpc("tools/list", {}, 2).get("result", {}).get("tools", [])}
            if not {"x402_check_payment_required", "x402_explain_check"} <= tools:
                raise AssertionError(f"tools/list: {sorted(tools)}")
            case = CASES[n % len(CASES)]
            ex = self.rpc("tools/call", {"name": "x402_explain_check", "arguments": {"id": case}}, 3)
            if ex.get("result", {}).get("isError"):
                raise AssertionError("explain answered an error")
            ck = self.rpc("tools/call", {"name": "x402_check_payment_required",
                                         "arguments": {"url": f"{self.range_base}/range/{case}"}}, 4)
            if case not in json.dumps(ck.get("result")):
                raise AssertionError(f"check of {case}: no result for it")
            with self.lock:
                self.completed += 1
        except Stop:
            pass
        except Exception as e:  # noqa: BLE001  an agent that fails is recorded, never hidden
            with self.lock:
                self.failures.append(f"agent {n}: {e}")

    def go(self) -> dict[str, Any]:
        started = time.time()
        with ThreadPoolExecutor(max_workers=self.agents) as pool:
            list(pool.map(self.agent, range(self.agents)))
        return self.record(time.time() - started)

    def record(self, seconds: float) -> dict[str, Any]:
        lat = sorted(self.latencies)

        def pct(p: float) -> float | None:
            return round(lat[min(len(lat) - 1, int(round(p / 100.0 * (len(lat) - 1))))], 1) if lat else None
        return {"schema": SCHEMA, "agents": self.agents, "completed": self.completed, "requests": self.requests,
                "answers": self.answers, "five_xx_share": round(self.five_xx / self.answers, 4) if self.answers else 0.0,
                "busy_share": round(self.busy / self.answers, 4) if self.answers else 0.0, "busy": self.busy,
                "cache_hits": self.cache_hits, "full_run_calls": self.full_run_calls, "stopped": self.stopped,
                "latency_ms": {"p50": pct(50), "p95": pct(95), "p99": pct(99)}, "seconds": round(seconds, 1),
                "failures": self.failures, "hosts": {"mcp": self.mcp_base, "range": self.range_base},
                "urls": list(self.urls)}


def hosts_from_file(path: Path = HOSTS_FILE) -> tuple[str, str, set[str]]:
    h = json.loads(path.read_text(encoding="utf-8"))
    return h["mcp_base"], h["range_base"], {urlparse(h[k]).hostname for k in ("mcp_base", "range_base")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true", help="run the agents against the hosts in hosts.json")
    ap.add_argument("--go", action="store_true", help="the owner's go for the one live run (required with --live)")
    ap.add_argument("--out", default=str(ROOT / "evidence" / "agent-load"))
    a = ap.parse_args(argv)
    if not (a.live and a.go):
        print("agent_load: the live run needs --live --go (the owner's go): it runs once")
        return 2
    mcp, rng, allowed = hosts_from_file()
    result = Run(mcp, rng, allowed).go()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"live-{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"{result['completed']}/{result['agents']} agents completed, {result['requests']} requests, "
          f"5xx {result['five_xx_share']:.1%}, busy {result['busy_share']:.1%}, stopped: {result['stopped']}; {path}")
    return 0 if result["completed"] == result["agents"] and not result["stopped"] else 1


if __name__ == "__main__":
    sys.exit(main())
