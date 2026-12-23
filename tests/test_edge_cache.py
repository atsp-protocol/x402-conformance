"""XC-290: edge caching. Answers that are the same for every caller come from the edge after the first request; nothing
failing, caller-specific or paid is ever cached. The two Workers run in node with an in-memory stand-in for
caches.default and, for the MCP front Worker, a stand-in container that counts what reaches it."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(ROOT, "deploy", "cloudflare")
sys.path.insert(0, os.path.join(ROOT, "tools"))

import range_worker as W  # noqa: E402

# An in-memory caches.default: what was stored, and how often a lookup hit.
CACHES = """
const store = new Map(); globalThis.__cache = { hits: 0, puts: 0, keys: () => [...store.keys()] };
globalThis.caches = { default: {
  async match(req) {
    const e = store.get(req.url); if (!e) return undefined;
    globalThis.__cache.hits++; return new Response(e.body, e.init);
  },
  async put(req, res) {
    globalThis.__cache.puts++;
    store.set(req.url, { body: await res.text(), init: { status: res.status, headers: [...res.headers] } });
  },
} };
"""


def run_node(script: str, setup) -> dict:
    """Copy the kit to a scratch folder, apply `setup` to it, run `script` (an ES module) there; its stdout is JSON."""
    if not shutil.which("node"):
        raise AssertionError("node is needed to run the Workers: a missing node fails, never skips")
    with tempfile.TemporaryDirectory() as d:
        kit = os.path.join(d, "cloudflare")
        shutil.copytree(KIT, kit)
        setup(kit)
        main = os.path.join(kit, "t.mjs")
        with open(main, "w", encoding="utf-8") as f:
            f.write(CACHES + script)
        out = subprocess.run(["node", main], capture_output=True, text=True, timeout=120, cwd=kit)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)


def inline_table(kit: str, mutate=None) -> None:
    p = os.path.join(kit, "range-worker", "src", "index.js")
    table = json.load(open(os.path.join(kit, "range-worker", "answers.json"), encoding="utf-8"))
    if mutate:
        mutate(table)
    src = open(p, encoding="utf-8").read().replace('import table from "../answers.json";',
                                                   "const table = " + json.dumps(table) + ";", 1)
    open(p, "w", encoding="utf-8").write(src)


def stub_durable_object(kit: str) -> None:
    p = os.path.join(kit, "mcp-container", "src", "index.js")
    src = open(p, encoding="utf-8").read().replace(
        'import { DurableObject } from "cloudflare:workers";',
        "class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }", 1)
    open(p, "w", encoding="utf-8").write(src)


RANGE_TWICE = """
const w = (await import("./range-worker/src/index.js")).default;
const paths = JSON.parse(process.argv[2] ?? "[]");
const out = { first: {}, second: {} };
for (const round of ["first", "second"]) for (const p of PATHS) {
  const r = await w.fetch(new Request("https://range.invalid" + p), {}, {});
  out[round][p] = { status: r.status, headers: [...r.headers], body: await r.text() };
}
out.cache = { hits: __cache.hits, puts: __cache.puts };
console.log(JSON.stringify(out));
"""

# A stand-in container: answers each tools/call from a fixed table and counts the calls that reach it.
MCP = """
const { default: front } = await import("./mcp-container/src/index.js");
const reached = [];
const answers = ANSWERS;
const env = { SUITE_VERSION: "SV", MCP: { getByName: () => ({ fetch: async (req) => {
  const msg = JSON.parse(await req.text()); reached.push(msg.params?.name ?? msg.method);
  const a = answers[msg.params?.name ?? msg.method] ?? { status: 200, result: { content: [] } };
  return new Response(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: a.result }),
    { status: a.status, headers: { "content-type": "application/json" } });
} }) } };
const call = async (id, params, method = "tools/call") => {
  const r = await front.fetch(new Request("https://mcp.invalid/mcp", { method: "POST",
    headers: { "content-type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id, method, params }) }), env, {});
  return { status: r.status, cache: r.headers.get("x402-conformance-cache"), body: await r.json() };
};
const out = [];
for (const [id, params, method] of CALLS) out.push(await call(id, params, method));
console.log(JSON.stringify({ out, reached, cache: { hits: __cache.hits, puts: __cache.puts } }));
"""


def report_text(http: int) -> str:
    report = {"schema": "x402-conformance.report/1", "results": [{"check": "P1 the route answers 402", "pass": http == 402,
                                                                   "detail": {"http": http}}]}
    return "explanation\n\nfooter\n\n" + json.dumps(report, indent=1)


def mcp(answers: dict, calls: list) -> dict:
    script = MCP.replace("ANSWERS", json.dumps(answers)).replace("CALLS", json.dumps(calls))
    return run_node(script, stub_durable_object)


TS_DIST = os.path.join(ROOT, "ts", "dist", "src", "index.js")
PAID_JS = os.path.join(ROOT, "ts", "mcp", "dist", "src", "paid.js")
# The owner's paid-tier settings as DEPLOY.md gives them (Base Sepolia only, no Solana address); the pay-to is a
# well-formed test address that receives nothing.
OWNER_PAID = {"X402_PAID_FACILITATOR": "https://x402.org/facilitator",
              "X402_PAID_PUBLIC_BASE": "https://mcp.x402conformance.dev",
              "X402_PAID_NETWORKS": "eip155:84532",
              "X402_PAID_PAY_TO_EVM": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
              "X402_PAID_AMOUNT": "100000"}

# The front Worker's container class with a stand-in ctx.container that records what start() is given; then the
# paid tier's own config reader (the built ts/mcp package) is run on exactly that environment.
START = """
const { McpContainer } = await import("./mcp-container/src/index.js");
const { paidConfigFromEnv } = await import(PAID_JS);
let started = null;
const ctx = { container: { running: false, start(o) { started = o; this.running = true; },
  getTcpPort: () => ({ fetch: async () => new Response("ok") }) } };
await new McpContainer(ctx, WORKER_ENV).fetch(new Request("https://mcp.invalid/healthz"));
let config = null, refused = null;
try { const c = paidConfigFromEnv(started.env); config = c && { networks: c.networks, amount: c.amount }; }
catch (e) { refused = String(e.message); }
console.log(JSON.stringify({ forwarded: Object.keys(started.env).sort(), config, refused }));
"""


def build_mcp() -> None:
    """The paid tier is TypeScript: build the suite and the MCP package when their output is missing."""
    npm = shutil.which("npm")
    if not npm:
        raise AssertionError("npm is needed to build the MCP package: a missing tool fails, never skips")
    for d, out in (("ts", TS_DIST), (os.path.join("ts", "mcp"), PAID_JS)):
        if not os.path.exists(out):
            for args in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
                subprocess.run([npm, *args], cwd=os.path.join(ROOT, d), check=True, capture_output=True, timeout=900)


def container_start(worker_env: dict) -> dict:
    build_mcp()
    script = START.replace("PAID_JS", json.dumps("file://" + PAID_JS)).replace("WORKER_ENV", json.dumps(worker_env))
    return run_node(script, stub_durable_object)


class EdgeCache(unittest.TestCase):
    def test_range_answers_come_from_the_edge_after_the_first_request_byte_equal(self) -> None:
        live = W.record(W.base())["answers"]
        paths = list(live) + ["/range/Z9"]
        out = run_node(RANGE_TWICE.replace("PATHS", json.dumps(paths)), inline_table)
        self.assertEqual(out["cache"], {"hits": len(paths), "puts": len(paths)}, "every second request is an edge hit")
        for p in paths:
            self.assertEqual(out["first"][p], out["second"][p], p)
        for p, a in live.items():   # the 402s included: static and the same for every caller
            got = out["second"][p]
            self.assertEqual((got["status"], got["body"]), (a["status"], a["body"]), p)
            want = {k.lower(): v for k, v in a["headers"]}
            self.assertEqual({k: v for k, v in got["headers"] if k in want}, want, p)
        self.assertTrue(any(a["status"] == 402 for a in live.values()), "the Range's 402s are among those cached")

    def test_a_new_answer_table_is_never_served_an_old_answer(self) -> None:
        script = """
const before = (await import("./range-worker/src/index.js?v=1")).default;
await before.fetch(new Request("https://range.invalid/range/P1"), {}, {});
const keysBefore = __cache.keys();
const fs = await import("node:fs");
fs.writeFileSync("./range-worker/src/index.js", fs.readFileSync("./range-worker/src/next.js", "utf8"));
const after = (await import("./range-worker/src/index.js?v=2")).default;
const r = await after.fetch(new Request("https://range.invalid/range/P1"), {}, {});
console.log(JSON.stringify({ body: await r.text(), keysBefore, keysAfter: __cache.keys(), hits: __cache.hits }));
"""

        def setup(kit: str) -> None:
            src = os.path.join(kit, "range-worker", "src")
            shutil.copy(os.path.join(src, "index.js"), os.path.join(src, "next.js"))
            inline_table(kit)
            nxt = open(os.path.join(src, "next.js"), encoding="utf-8").read()
            table = json.load(open(os.path.join(kit, "range-worker", "answers.json"), encoding="utf-8"))
            table["answers"]["/range/P1"]["body"] = '{"changed": true}'
            open(os.path.join(src, "next.js"), "w", encoding="utf-8").write(
                nxt.replace('import table from "../answers.json";', "const table = " + json.dumps(table) + ";", 1))

        out = run_node(script, setup)
        self.assertEqual(out["body"], '{"changed": true}', "the new table's answer, not the cached old one")
        self.assertEqual(out["hits"], 0)
        self.assertEqual(len(out["keysAfter"]), 2, "a new table digest is a new key")

    def test_read_only_mcp_results_are_cached_and_restamped_with_each_callers_id(self) -> None:
        answers = {"x402_explain_check": {"status": 200, "result": {"content": [{"type": "text", "text": "P1 means"}]}},
                   "x402_check_payment_required": {"status": 200, "result": {
                       "content": [{"type": "text", "text": report_text(402)}]}}}
        calls = [[1, {"name": "x402_explain_check", "arguments": {"id": "P1"}}, "tools/call"],
                 [2, {"name": "x402_explain_check", "arguments": {"id": "P1"}}, "tools/call"],
                 [3, {"name": "x402_check_payment_required", "arguments": {"url": "https://a.example.net/paid"}}, "tools/call"],
                 [4, {"name": "x402_check_payment_required", "arguments": {"url": "https://a.example.net/paid"}}, "tools/call"],
                 [5, {"name": "x402_check_payment_required", "arguments": {"url": "https://b.example.net/paid"}}, "tools/call"]]
        r = mcp(answers, calls)
        self.assertEqual(r["reached"], ["x402_explain_check", "x402_check_payment_required", "x402_check_payment_required"])
        self.assertEqual([o["cache"] for o in r["out"]], [None, "hit", None, "hit", None])
        self.assertEqual([o["body"]["id"] for o in r["out"]], [1, 2, 3, 4, 5], "each answer carries its own caller's id")
        self.assertEqual(r["out"][1]["body"]["result"], r["out"][0]["body"]["result"])

    def test_the_adoption_plan_is_kept_by_its_path_and_no_path_is_the_path_ci(self) -> None:
        """XC-372: the plan is a file of the package, the same for every caller."""
        name = "x402_adoption_plan"
        plan = {name: {"status": 200, "result": {"content": [{"type": "text", "text": "the plan"}]}}}
        asked = [{}, {"arguments": {}}, {"arguments": {"path": "ci"}}, {"arguments": {"path": "listing"}},
                 {"arguments": {"path": 7}}]
        r = mcp(plan, [[i, {"name": name, **a}, "tools/call"] for i, a in enumerate(asked, 1)])
        self.assertEqual([o["cache"] for o in r["out"]], [None, "hit", "hit", None, None])
        self.assertEqual(r["cache"], {"hits": 2, "puts": 2}, "ci and listing; a path that is no text is never kept")
        refused = {name: {"status": 200, "result": {"isError": True, "content": [{"type": "text", "text": "no path"}]}}}
        r = mcp(refused, [[i, {"name": name, "arguments": {"path": "merge"}}, "tools/call"] for i in (1, 2)])
        self.assertEqual(r["cache"], {"hits": 0, "puts": 0}, "a refusal is not kept")

    def test_nothing_failing_caller_specific_or_paid_is_cached(self) -> None:
        answers = {"x402_explain_check": {"status": 200, "result": {
                       "isError": True, "content": [{"type": "text", "text": "no such check"}]}},
                   "x402_check_payment_required": {"status": 200, "result": {
                       "content": [{"type": "text", "text": report_text(429)}]}},
                   "x402_full_run": {"status": 200, "result": {"content": [{"type": "text", "text": report_text(402)}]}},
                   "tools/list": {"status": 200, "result": {"tools": []}}}
        twice = lambda i, p, m="tools/call": [[i, p, m], [i + 1, p, m]]  # noqa: E731
        calls = (twice(1, {"name": "x402_explain_check", "arguments": {"id": "Z9"}})
                 + twice(3, {"name": "x402_check_payment_required", "arguments": {"url": "https://busy.example.net/"}})
                 + twice(5, {"name": "x402_full_run", "arguments": {"url": "https://a.example.net/paid"}})
                 + twice(7, {}, "tools/list")
                 + twice(9, {"name": "x402_explain_check", "arguments": {"id": "P1"}, "_meta": {"x402/payment": {"x": 1}}}))
        r = mcp(answers, calls)
        self.assertEqual(r["cache"], {"hits": 0, "puts": 0}, "an isError, a 429 target, the paid run, tools/list and a "
                                                              "call carrying _meta are never cached")
        self.assertEqual(len(r["reached"]), 10, "every one reached the container")
        r = mcp({"x402_explain_check": {"status": 500, "result": {"content": []}}},
                twice(1, {"name": "x402_explain_check", "arguments": {"id": "P1"}}))
        self.assertEqual(r["cache"]["puts"], 0, "a non-200 answer from the container is never cached")

    def test_an_answer_held_for_a_cold_start_is_stored_without_the_start_header(self) -> None:
        """XC-356: the whole front, a container whose server refuses its port once, and the same question twice."""
        r = run_node("""
const { default: front, McpContainer } = await import("./mcp-container/src/index.js");
let refuse = 1; const container = { running: false, start: async () => { container.running = true; },
  getTcpPort: () => ({ fetch: async (req) => {
    if (new URL(req.url).pathname === "/healthz") { if (refuse-- > 0) throw new Error("refused"); return new Response("ok"); }
    const msg = JSON.parse(await req.text());
    return new Response(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: { content: [{ type: "text", text: "P1" }] } }),
      { status: 200, headers: { "content-type": "application/json" } });
  } }) };
const one = new McpContainer({ container }, {});
const env = { SUITE_VERSION: "SV", MCP: { getByName: () => one } };
const ask = async (id) => { const r = await front.fetch(new Request("https://mcp.invalid/mcp", { method: "POST",
  headers: { "content-type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id, method: "tools/call",
    params: { name: "x402_explain_check", arguments: { id: "P1" } } }) }), env, {});
  return { status: r.status, start: r.headers.get("x-container-start-ms"), cache: r.headers.get("x402-conformance-cache") }; };
console.log(JSON.stringify({ first: await ask(1), second: await ask(2), puts: __cache.puts }));
""", stub_durable_object)
        self.assertEqual((r["first"]["status"], r["first"]["cache"], r["puts"]), (200, None, 1), r)
        self.assertRegex(r["first"]["start"] or "", r"^[1-9]\d*$")
        self.assertEqual(r["second"], {"status": 200, "start": None, "cache": "hit"})

    def test_the_cache_keys_carry_the_suite_version_of_the_package(self) -> None:
        raw = open(os.path.join(KIT, "mcp-container", "wrangler.jsonc"), encoding="utf-8").read()
        cfg = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
        pkg = json.load(open(os.path.join(ROOT, "ts", "mcp", "package.json"), encoding="utf-8"))
        self.assertEqual(cfg["vars"]["SUITE_VERSION"], pkg["version"])

    def test_the_front_answers_the_discovery_files_itself_from_hosts_json(self) -> None:
        raw = open(os.path.join(KIT, "mcp-container", "wrangler.jsonc"), encoding="utf-8").read()
        cfg = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
        hosts = json.load(open(os.path.join(KIT, "hosts.json"), encoding="utf-8"))
        self.assertEqual((cfg["vars"]["MCP_BASE"], cfg["vars"]["RANGE_BASE"]), (hosts["mcp_base"], hosts["range_base"]))
        script = """
const { default: front } = await import("./mcp-container/src/index.js");
const reached = [];
const env = { ...VARS, MCP: { getByName: () => ({ fetch: async (req) => { reached.push(new URL(req.url).pathname);
  return new Response("container"); } }) } };
const get = async (p) => { const r = await front.fetch(new Request("https://mcp.invalid" + p), env, {});
  return { status: r.status, type: r.headers.get("content-type"), body: await r.text() }; };
const out = {};
for (const p of ["/.well-known/agent.json", "/.well-known/x402", "/llms.txt", "/healthz"]) out[p] = await get(p);
console.log(JSON.stringify({ out, reached }));
""".replace("VARS", json.dumps(cfg["vars"]))
        r = run_node(script, stub_durable_object)
        card = json.loads(r["out"]["/.well-known/agent.json"]["body"])
        self.assertEqual(card["url"], hosts["mcp_base"] + "/mcp")
        self.assertNotIn("x402_full_run", [s["id"] for s in card["skills"]], "no paid setting: free mode")
        self.assertEqual(r["out"]["/.well-known/x402"]["status"], 404, "free mode: no x402 manifest")
        self.assertIn(hosts["range_base"] + "/range", r["out"]["/llms.txt"]["body"])
        self.assertEqual(r["out"]["/healthz"]["status"], 200, "the front answers /healthz itself (front.mjs)")
        self.assertEqual(r["reached"], [], "none of the discovery files or /healthz reaches the container")


    def test_every_way_to_a_container_asks_for_the_service_limit_first(self) -> None:
        # XC-359, through the Worker's own entry: a caller past the limit reaches no container on any path
        script = """
const { default: front } = await import("./mcp-container/src/index.js");
const reached = [], asked = [];
const env = { SUITE_VERSION: "SV", COORDINATOR_SECRET: "s", LIMITED: true,
  COORDINATOR: { getByName: () => ({ fetch: async (req) => { asked.push((await req.json()).op);
    return Response.json(env.LIMITED ? { limited: "client", retry_after_s: 7 } : { limited: null }); } }) },
  MCP: { getByName: () => ({ fetch: async (req) => {
    reached.push(new URL(req.url).pathname); return new Response("{}"); } }) } };
const ways = [["GET", "/check?url=https%3A%2F%2Fexample.com"],
  ["GET", "/full-run?url=https%3A%2F%2Fexample.com"], ["GET", "/mcp"],
  ["DELETE", "/mcp"], ["POST", "/mcp"], ["POST", "/register"]];
const out = {};
for (const limited of [true, false]) { env.LIMITED = limited; for (const [method, path] of ways) {
  const r = await front.fetch(new Request("https://mcp.invalid" + path, { method, body: method === "POST" ? "{}" : undefined,
    headers: { "cf-connecting-ip": "203.0.113.7" } }), env, {});
  out[`${limited} ${method} ${path.split("?")[0]}`] = [r.status, r.headers.get("retry-after")]; } }
const health = await front.fetch(new Request("https://mcp.invalid/healthz"), env, {});
console.log(JSON.stringify({ out, reached, asked, health: health.status }));
"""
        r = run_node(script, stub_durable_object)
        ways = ["GET /check", "GET /full-run", "GET /mcp", "DELETE /mcp", "POST /mcp", "POST /register"]
        self.assertEqual({w: r["out"][f"true {w}"] for w in ways}, {w: [429, "7"] for w in ways})
        self.assertEqual({w: r["out"][f"false {w}"][0] for w in ways}, {w: 200 for w in ways})
        self.assertEqual(r["reached"], [w.split()[1] for w in ways], "only the calls that were not limited")
        self.assertEqual((r["asked"], r["health"]), (["count"] * 12, 200), "one count for each, none for /healthz")

    def test_the_container_starts_with_the_owners_paid_settings_and_refuses_without_the_public_base(self) -> None:
        r = container_start(OWNER_PAID)
        self.assertEqual(r["refused"], None, r)
        self.assertEqual(r["config"], {"networks": ["eip155:84532"], "amount": "100000"}, r)
        self.assertTrue(set(OWNER_PAID) <= set(r["forwarded"]), r["forwarded"])
        no_base = {k: v for k, v in OWNER_PAID.items() if k != "X402_PAID_PUBLIC_BASE"}
        r = container_start(no_base)
        self.assertIn("X402_PAID_PUBLIC_BASE", r["refused"] or "", r)
        r = container_start({})
        self.assertEqual((r["config"], r["refused"]), (None, None), "no paid setting: the paid tier stays off")


def http_cors() -> dict[str, str]:
    """The CORS headers the container sets on every answer, read from its source."""
    with open(os.path.join(ROOT, "ts", "mcp", "src", "http.ts"), encoding="utf-8") as f:
        return dict(re.findall(r'res\.setHeader\("(access-control-[a-z-]+)", "([^"]+)"\)', f.read()))


CORS_TWICE = """
const { default: front } = await import("./mcp-container/src/index.js");
const env = { SUITE_VERSION: "SV", MCP: { getByName: () => ({ fetch: async (req) => new Response(
  JSON.stringify({ jsonrpc: "2.0", id: JSON.parse(await req.text()).id,
    result: { content: [{ type: "text", text: "P1 means" }] } }),
  { status: 200, headers: { "content-type": "application/json", ...FRESH } }) }) } };
const out = [];
for (const id of [1, 2]) {
  const r = await front.fetch(new Request("https://mcp.invalid/mcp", { method: "POST", body: JSON.stringify({ jsonrpc: "2.0",
    id, method: "tools/call", params: { name: "x402_explain_check", arguments: { id: "P1" } } }) }), env, {});
  out.push({ cache: r.headers.get("x402-conformance-cache"),
    cors: Object.fromEntries([...r.headers].filter(([k]) => k.startsWith("access-control-"))) });
}
console.log(JSON.stringify(out));
"""


class CachedCors(unittest.TestCase):
    """XC-343: a browser can read a cached MCP answer as it can a fresh one."""

    def twice(self, setup=stub_durable_object) -> list[dict]:
        return run_node(CORS_TWICE.replace("FRESH", json.dumps(http_cors())), setup)

    def test_a_cached_answer_carries_the_cors_headers_of_a_fresh_one(self) -> None:
        want = http_cors()
        self.assertEqual(want["access-control-allow-origin"], "*")
        self.assertEqual(self.twice(), [{"cache": None, "cors": want}, {"cache": "hit", "cors": want}])

    def test_a_front_without_them_fails(self) -> None:
        def planted(kit: str) -> None:
            stub_durable_object(kit)
            p = os.path.join(kit, "mcp-container", "src", "index.js")
            with open(p, encoding="utf-8") as f:
                src = f.read()
            self.assertEqual(src.count("...CORS, "), 1)
            with open(p, "w", encoding="utf-8") as f:
                f.write(src.replace("...CORS, ", ""))
        fresh, cached = self.twice(planted)
        self.assertEqual((cached["cache"], cached["cors"]), ("hit", {}))
        self.assertNotEqual(fresh["cors"], cached["cors"])


if __name__ == "__main__":
    unittest.main()
