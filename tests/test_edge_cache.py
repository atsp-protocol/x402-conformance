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

    def test_the_cache_keys_carry_the_suite_version_of_the_package(self) -> None:
        raw = open(os.path.join(KIT, "mcp-container", "wrangler.jsonc"), encoding="utf-8").read()
        cfg = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
        pkg = json.load(open(os.path.join(ROOT, "ts", "mcp", "package.json"), encoding="utf-8"))
        self.assertEqual(cfg["vars"]["SUITE_VERSION"], pkg["version"])


if __name__ == "__main__":
    unittest.main()
