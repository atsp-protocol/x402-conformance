"""XC-312: GET /check, the free check over plain HTTP, and the OpenAPI document of the hosted HTTP routes. The node
tests in ts/mcp/test/check-endpoint.test.ts run the real handler over loopback; the front Worker runs here with the
in-memory edge cache of tests/test_edge_cache.py. Node and npm are needed: a missing one fails, never skips."""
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
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import openapi as O  # noqa: E402
import test_edge_cache as EC  # noqa: E402

SAME = "GET /check answers the report the MCP check tool gives, from one unpaid GET"
QUEUE = "GET /check waits in the queue and is told to retry when no slot comes free"
GUARD = "GET /check reaches nothing private: the outbound guard holds it"

EDGE = """
const { default: front } = await import("./mcp-container/src/index.js");
const reached = [];
const env = { SUITE_VERSION: "SV", MCP: { getByName: () => ({ fetch: async (req) => {
  const u = new URL(req.url).searchParams.get("url") ?? ""; reached.push(u);
  const http = Number(new URL(u).pathname.slice(1)) || 402;
  if (http === 503) return new Response('{"error":"busy"}', { status: 503, headers: { "retry-after": "5" } });
  return new Response(JSON.stringify({ schema: "x402-conformance.report/1", n: reached.length,
    results: [{ check: "P1 the route answers 402", pass: http === 402, detail: { http } }] }),
    { status: 200, headers: { "content-type": "application/json" } });
} }) } };
const out = [];
for (const u of URLS) {
  const r = await front.fetch(new Request("https://mcp.invalid/check?url=" + encodeURIComponent(u)), env, {});
  out.push({ status: r.status, cache: r.headers.get("x402-conformance-cache"), retry: r.headers.get("retry-after"),
    cors: r.headers.get("access-control-allow-origin"), body: await r.text() });
}
console.log(JSON.stringify({ out, reached, keys: __cache.keys() }));
"""


def node_test(name: str) -> str:
    """One named test of check-endpoint.test.ts, built and run; its output when it is the one that ran and it passed."""
    EC.build_mcp()
    built = os.path.join(ROOT, "ts", "mcp", "dist", "test", "check-endpoint.test.js")
    if not os.path.exists(built):
        subprocess.run([shutil.which("npm") or "npm", "run", "build"], cwd=os.path.join(ROOT, "ts", "mcp"), check=True,
                       capture_output=True, timeout=900)
    p = subprocess.run(["node", "--test", "--test-reporter=tap", f"--test-name-pattern=^{re.escape(name)}$", built],
                       capture_output=True, text=True, timeout=300)
    if p.returncode or not re.search(rf"^\s*ok \d+ - {re.escape(name)}$", p.stdout, re.M):
        raise AssertionError(p.stdout[-3000:] + p.stderr[-1000:])
    return p.stdout


class CheckEndpoint(unittest.TestCase):
    def test_get_check_answers_the_same_report_as_the_mcp_check_tool(self) -> None:
        node_test(SAME)

    def test_get_check_goes_through_the_queue_the_edge_cache_and_the_outbound_guard(self) -> None:
        node_test(QUEUE)
        node_test(GUARD)
        a, b, slow, busy = (f"https://t.example.net/{p}" for p in ("402", "402?x=1", "429", "503"))
        r = EC.run_node(EDGE.replace("URLS", json.dumps([a, a, b, slow, slow, busy, busy])), EC.stub_durable_object)
        self.assertEqual(r["reached"], [a, b, slow, slow, busy, busy], "only a repeat of a 402 comes from the edge")
        self.assertEqual([o["cache"] for o in r["out"]], [None, "hit", None, None, None, None, None])
        self.assertEqual(r["out"][1]["body"], r["out"][0]["body"], "the same bytes")
        self.assertEqual(r["out"][1]["cors"], "*", "a page can read a cached answer too")
        self.assertEqual((r["out"][5]["status"], r["out"][5]["retry"]), (503, "5"))
        self.assertEqual(len(r["keys"]), 2)
        self.assertTrue(all("/check/SV/" in k for k in r["keys"]), "keyed by suite version, never shared with a tool call")

    def test_the_openapi_document_describes_every_hosted_http_route(self) -> None:
        doc = O.document()

        def read(rel: str) -> str:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                return f.read()
        code = "".join(read(p) for p in ("ts/mcp/src/http.ts", "deploy/cloudflare/well-known/well-known.js",
                                         "deploy/cloudflare/mcp-container/src/index.js",
                                         "deploy/cloudflare/mcp-container/src/front.mjs", "deploy/cloudflare/stats.js"))
        routes = set(re.findall(r'=== "(/[a-z][^"]*|/\.well-known/[^"]*)"', code))
        monitor = re.findall(r'^export const PATH = "(/[a-z]+)";$', read("deploy/cloudflare/mcp-container/src/monitor.mjs"),
          re.M)
        self.assertEqual(monitor, ["/monitor"])
        routes |= set(monitor)
        for must in ("/check", "/stats", "/healthz", "/full-run", "/openapi.json", "/llms.txt", "/.well-known/agent.json"):
            self.assertIn(must, routes, "the scan of the code finds the routes")
        # XC-338 lists the sign-in routes too; EveryRoute below holds them against oauth.ts
        doc["paths"] = {p: ops for p, ops in doc["paths"].items() if not any(op.get("x-optional") for op in ops.values())}
        self.assertEqual(set(doc["paths"]), routes | {"/mcp", "/stats/badge/{metric}.json"})
        self.assertEqual(doc["openapi"], "3.1.0")
        with open(os.path.join(ROOT, "deploy", "cloudflare", "hosts.json"), encoding="utf-8") as f:
            self.assertEqual(doc["servers"], [{"url": json.load(f)["mcp_base"]}])
        ids = [op["operationId"] for p in doc["paths"].values() for op in p.values()]
        self.assertEqual(len(ids), len(set(ids)))
        for path, ops in doc["paths"].items():
            for op in ops.values():
                # the monitor's report and its deletion have nothing to say (XC-401); every other request answers something
                good = "204" if op["operationId"] in ("monitorReport", "monitorDelete") else "200"
                self.assertIn(good, op["responses"], path)
        text = json.dumps(doc)
        for ref in re.findall(r'"\$ref": "#/components/schemas/(\w+)"', text):
            self.assertIn(ref, doc["components"]["schemas"])
        served = EC.run_node('const { wellKnown } = await import("./well-known/well-known.js");'
                             'console.log(JSON.stringify({ body: await wellKnown("/openapi.json", {}).text() }));',
                             lambda kit: None)
        self.assertEqual(served["body"], read(O.SITE), "the Worker serves the site's bytes")

    def test_check_fails_on_a_stale_openapi_document(self) -> None:
        self.assertEqual(O.main(["--check"]), 0)
        with tempfile.TemporaryDirectory() as d:
            for rel in (O.SITE, O.MODULE, "corpus/report.schema.json", "ts/mcp/package.json", "deploy/cloudflare/hosts.json"):
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                shutil.copy(os.path.join(ROOT, rel), os.path.join(d, rel))
            self.assertEqual(O.main(["--check", "--root", d]), 0)
            hosts = os.path.join(d, "deploy/cloudflare/hosts.json")
            with open(hosts, encoding="utf-8") as f:
                h = json.load(f)
            h["mcp_base"] = "https://moved.example"
            with open(hosts, "w", encoding="utf-8") as f:
                json.dump(h, f)
            self.assertEqual(O.main(["--check", "--root", d]), 1, "the address moved and the document did not")
            self.assertEqual(O.main(["--root", d]), 0)
            self.assertEqual(O.main(["--check", "--root", d]), 0)
            os.remove(os.path.join(d, O.MODULE))
            self.assertEqual(O.main(["--check", "--root", d]), 1, "a missing file is stale")


class EveryRoute(unittest.TestCase):
    def test_every_served_route_sign_in_included_is_described(self) -> None:
        with open(os.path.join(ROOT, "ts", "mcp", "src", "oauth.ts"), encoding="utf-8") as f:
            code = f.read()
        block = re.search(r"export const OAUTH_PATHS = \[([^\]]*)\]", code)
        assert block is not None
        served = set(re.findall(r'"(/[^"]+)"', block.group(1)))
        self.assertEqual(len(served), 7)
        doc = O.document()
        optional = {p: ops for p, ops in doc["paths"].items() if any(op.get("x-optional") for op in ops.values())}
        self.assertEqual(set(optional), served, "each sign-in route is described, and only those are optional")
        for path, ops in optional.items():
            for method, op in ops.items():
                self.assertIn("only when sign-in is on", op["description"], path)
                self.assertIn("404", op["responses"], path)
                near = [m for m in re.findall(r'req\.method === "(\w+)" && path(?: === |\.startsWith\()"([^"]+)"', code)
                        if path == m[1] or path.startswith(m[1] + "/")]
                self.assertEqual({m[0].lower() for m in near}, {method}, f"{path}: the method the code answers")
        ids = [op["operationId"] for ops in doc["paths"].values() for op in ops.values()]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
