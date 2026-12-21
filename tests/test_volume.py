"""XC-313: volume without blocking. A hundred agents behind one address are all answered, only clear abuse is limited and
each limit is logged, every fixed answer comes from the edge after the first, and a surge is spread over ten containers.
The node tests in ts/mcp/test/http.test.ts run the real handler with the official MCP client; the front Worker runs here
with the in-memory edge cache of tests/test_edge_cache.py. Node and npm are needed: a missing one fails, never skips."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_edge_cache as EC  # noqa: E402

AGENTS = "one hundred agents behind one address are all answered with no 429"
LIMIT = "a client over 600 requests a minute is limited and the limit is logged once without its address"

# A hundred requests at once through the front Worker, each held a moment by a stand-in for the containers.
SURGE = """
const { default: front } = await import("./mcp-container/src/index.js");
const at = {}, most = {};
const env = { SUITE_VERSION: "SV", MCP: { getByName: (name) => ({ fetch: async () => {
  at[name] = (at[name] ?? 0) + 1; most[name] = Math.max(most[name] ?? 0, at[name]);
  await new Promise((ok) => setTimeout(ok, 50)); at[name]--;
  return new Response("{}", { headers: { "content-type": "application/json" } });
} }) } };
const ask = (i) => front.fetch(new Request("https://mcp.invalid/mcp", { method: "POST",
  body: JSON.stringify({ jsonrpc: "2.0", id: i, method: "tools/list" }) }), env, {});
const surge = (await Promise.all(Array.from({ length: 100 }, (_x, i) => ask(i)))).map((r) => r.status);
const spread = { ...most };
for (const k of Object.keys(most)) delete most[k];
for (let i = 0; i < 5; i++) await ask(i);
console.log(JSON.stringify({ surge, spread, quiet: Object.keys(most) }));
"""


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def node_test(name: str) -> None:
    """One named test of http.test.ts, built and run; it must be the one that ran, and pass."""
    EC.build_mcp()
    built = os.path.join(ROOT, "ts", "mcp", "dist", "test", "http.test.js")
    if not os.path.exists(built):
        subprocess.run([shutil.which("npm") or "npm", "run", "build"], cwd=os.path.join(ROOT, "ts", "mcp"), check=True,
                       capture_output=True, timeout=900)
    p = subprocess.run(["node", "--test", "--test-reporter=tap", f"--test-name-pattern=^{re.escape(name)}$", built],
                       capture_output=True, text=True, timeout=300)
    if p.returncode or not re.search(rf"^\s*ok \d+ - {re.escape(name)}$", p.stdout, re.M):
        raise AssertionError(p.stdout[-3000:] + p.stderr[-1000:])


class Volume(unittest.TestCase):
    def test_one_hundred_concurrent_agents_from_one_address_are_all_answered_with_no_429(self) -> None:
        node_test(AGENTS)
        r = EC.run_node(SURGE, EC.stub_durable_object)
        self.assertEqual(r["surge"], [200] * 100)
        self.assertEqual(set(r["spread"]), {f"pool-{i}" for i in range(10)}, "the surge reaches every container")
        self.assertLessEqual(max(r["spread"].values()), 16, "and none holds much more than its share")
        self.assertEqual(r["quiet"], ["pool-0"], "one request at a time keeps one container")

    def test_a_client_over_600_requests_a_minute_is_limited_and_the_limit_is_logged(self) -> None:
        node_test(LIMIT)

    def test_every_deterministic_answer_comes_from_the_edge_after_the_first(self) -> None:
        ok = {"status": 200, "result": {"contents": [{"uri": "x402://x", "text": "{}"}]}}
        answers = {"x402_explain_check": {"status": 200, "result": {"content": [{"type": "text", "text": "P1 means"}]}},
                   "resources/read": ok, "resources/list": ok, "resources/templates/list": ok}
        asks = [({"name": "x402_explain_check", "arguments": {"id": "P1"}}, "tools/call"),
                ({"uri": "x402://agent/catalog"}, "resources/read"), ({"uri": "x402://agent/index"}, "resources/read"),
                ({"uri": "x402://checks/R3"}, "resources/read"), ({"uri": "x402://fixes/R3"}, "resources/read"),
                ({}, "resources/list"), ({}, "resources/templates/list")]
        r = EC.mcp(answers, [[i, p, m] for i, (p, m) in enumerate(asks + asks)])
        self.assertEqual(len(r["reached"]), len(asks), "each reached the container once")
        self.assertEqual([o["cache"] for o in r["out"]], [None] * len(asks) + ["hit"] * len(asks))
        for i in range(len(asks)):
            self.assertEqual(r["out"][i]["body"]["result"], r["out"][i + len(asks)]["body"]["result"])
        # never kept, though the container answers each: another scheme, a page of a list, a message with _meta
        odd = [({"uri": "file:///etc/passwd"}, "resources/read"), ({"cursor": "2"}, "resources/list"),
               ({"uri": "x402://agent/index", "_meta": {"k": 1}}, "resources/read")]
        r = EC.mcp(answers, [[i, p, m] for i, (p, m) in enumerate(odd + odd)])
        self.assertEqual((r["cache"], len(r["reached"])), ({"hits": 0, "puts": 0}, 6))
        # nor an error, which is a JSON-RPC answer with no result
        twice = [[i, {"uri": "x402://checks/ZZ"}, "resources/read"] for i in (1, 2)]
        self.assertEqual(EC.mcp({"resources/read": {"status": 200}}, twice)["cache"], {"hits": 0, "puts": 0})
        # the Range and the files the Worker holds never reach a container
        self.assertIn("caches.default.match(key)", read("deploy/cloudflare/range-worker/src/index.js"))
        held = EC.run_node("""
const { default: front } = await import("./mcp-container/src/index.js");
let reached = 0; const env = { SUITE_VERSION: "SV", MCP_BASE: "https://m.example", RANGE_BASE: "https://r.example",
  MCP: { getByName: () => { reached++; throw new Error("reached"); } } };
const out = {}; for (const p of ["/llms.txt", "/openapi.json", "/agent/catalog.json", "/.well-known/agent.json", "/healthz"])
  out[p] = (await front.fetch(new Request("https://mcp.invalid" + p), env, {})).status;
console.log(JSON.stringify({ out, reached }));
""", EC.stub_durable_object)
        self.assertEqual((set(held["out"].values()), held["reached"]), ({200}, 0))

    def test_the_container_config_allows_at_least_ten_instances(self) -> None:
        cfg = json.loads(re.sub(r"^\s*//.*$", "", read("deploy/cloudflare/mcp-container/wrangler.jsonc"), flags=re.M))
        [container] = cfg["containers"]
        self.assertGreaterEqual(container["max_instances"], 10)
        front = read("deploy/cloudflare/mcp-container/src/front.mjs")

        def number(name: str) -> int:
            m = re.search(rf"^export const {name} = ([\d_]+);", front, re.M)
            self.assertIsNotNone(m, name)
            assert m
            return int(m.group(1))
        self.assertEqual(number("POOL"), container["max_instances"], "instances the front never uses would change nothing")
        wait = re.search(r"X402_FULL_RUN_MAX_WAIT_MS, ([\d_]+)\)", read("ts/mcp/src/queue.ts"))
        self.assertIsNotNone(wait)
        assert wait
        self.assertGreater(number("ANSWER_TIMEOUT_MS"), int(wait.group(1)), "the front outwaits the queue")


if __name__ == "__main__":
    unittest.main()
