"""XC-315: the hosted usage counters. They hold numbers only, their totals are exact, and counting never touches an answer.
The Workers run in node with an in-memory stand-in for the Durable Object's storage (get, put, delete, list, transaction)."""

from __future__ import annotations

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tests.test_edge_cache import inline_table, report_text, run_node, stub_durable_object  # noqa: E402

METRICS = ["checks_run", "mcp_sessions", "tool_calls", "range_hits", "cache_hits"]
STORAGE = """
class Storage {
  constructor() { this.m = new Map(); this.log = []; }
  async get(k) {
    return Array.isArray(k) ? new Map(k.filter((x) => this.m.has(x)).map((x) => [x, this.m.get(x)])) : this.m.get(k);
  }
  async put(o) { this.log.push(JSON.stringify(o)); for (const [k, v] of Object.entries(o)) this.m.set(k, v); }
  async delete(k) { return this.m.delete(k); }
  async list({ prefix, end }) {
    return new Map([...this.m].filter(([k]) => k.startsWith(prefix) && (!end || k < end)).sort());
  }
  async transaction(f) { return f(this); }
}
"""
# Both Workers on one counter object, as deployed; every request carries things that must not be kept.
WORKERS = STORAGE + """
const { default: front, UsageStats } = await import("./mcp-container/src/index.js");
const { default: range } = await import("./range-worker/src/index.js");
const storage = new Storage(), object = new UsageStats({ storage }, {});
const STATS = { getByName: () => object };
const answers = ANSWERS;
const env = { SUITE_VERSION: "2.0.0", STATS, MCP: { getByName: () => ({ fetch: async (req) => {
  const body = await req.text();
  if (!body) return new Response(CHECKED, { headers: { "content-type": "application/json" } });   // GET /check, /full-run
  const msg = JSON.parse(body), a = answers[msg.params?.name ?? msg.method] ?? { content: [] };
  return new Response(JSON.stringify({ jsonrpc: "2.0", id: msg.id, result: a }),
    { headers: { "content-type": "application/json" } });
} }) } };
const pending = [], ctx = { waitUntil: (p) => pending.push(p) };
const settle = async () => { while (pending.length) await pending.shift(); };
const secret = { "cf-connecting-ip": "203.0.113.77", "user-agent": "AgentName/9", authorization: "Bearer tok3n",
  "mcp-session-id": "sess-abc", "content-type": "application/json" };
const mcp = async (method, params) => {
  const r = await front.fetch(new Request("https://mcp.invalid/mcp", { method: "POST", headers: secret,
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) }), env, ctx);
  await r.text(); await settle(); return r.status;
};
const get = async (w, p) => {
  const r = await w.fetch(new Request("https://host.invalid" + p, { headers: secret }), env, ctx);
  const body = await r.text(); await settle();
  return { status: r.status, body, cors: r.headers.get("access-control-allow-origin") };
};
"""
SAMPLE = {"x402_check_payment_required": {"content": [{"type": "text", "text": report_text(402)}]},
          "x402_explain_check": {"content": [{"type": "text", "text": "P1 means"}]},
          "x402_share_case": {"isError": True, "content": []}, "initialize": {"serverInfo": {}}}
TRAFFIC = """
await mcp("initialize", { clientInfo: { name: "AgentName", version: "9" } });
await mcp("tools/list", {});
const target = { url: "https://shop.example.net/paid?key=s3cret" };
for (let i = 0; i < 3; i++) await mcp("tools/call", { name: "x402_check_payment_required", arguments: target });
await mcp("tools/call", { name: "x402_explain_check", arguments: { id: "P1" } });
await mcp("tools/call", { name: "x402_share_case", arguments: { report: {} } });
await mcp("tools/call", { name: "https://shop.example.net/paid", arguments: {} });
await get(range, "/range/P1"); await get(range, "/range/P1"); await get(range, "/");
"""


def both(kit: str) -> None:
    stub_durable_object(kit)
    inline_table(kit)


def workers(script: str) -> dict:
    p1 = {"check": "P1 the route answers 402", "pass": True, "detail": {"http": 402}}
    checked = json.dumps(json.dumps({"results": [p1]}))
    return run_node(WORKERS.replace("ANSWERS", json.dumps(SAMPLE)).replace("CHECKED", checked) + script, both)


SITE = "https://atsp-protocol.github.io/x402-conformance"


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def config(worker: str) -> dict:
    return json.loads(re.sub(r"^\s*//.*$", "", read(f"deploy/cloudflare/{worker}/wrangler.jsonc"), flags=re.M))


class Stats(unittest.TestCase):
    def test_the_counters_never_record_a_url_an_address_or_an_identity(self) -> None:
        r = workers(TRAFFIC + """
const s = await import("./stats.js"); let refused = 0;
const bad = [["checks_run", "https://a.example"], ["tool_calls", "203.0.113.7"], ["tool_calls", ""], ["https://a.example", ""],
  ["mcp_sessions", "AgentName"], ["tool_calls", "x402_adopt"]];
for (const [m, t] of bad) { try { s.event(m, t); } catch { refused++; }
  try { await new s.Counters(storage).add([[m, t]]); } catch { refused++; } }
console.log(JSON.stringify({ rows: [...storage.m], log: storage.log, refused, bad: bad.length }));
""")
        self.assertEqual(r["refused"], 2 * r["bad"])
        everything = json.dumps([r["rows"], r["log"]])
        for private in ("shop.example", "s3cret", "203.0.113", "AgentName", "tok3n", "sess-abc", "http"):
            self.assertNotIn(private, everything)
        tools = re.search(r"export const TOOLS = (\[.*?\]);", read("deploy/cloudflare/stats.js"))
        self.assertIsNotNone(tools)
        names = "|".join(json.loads(tools.group(1)))
        row = r"^h:\d{4}-\d\d-\d\dT\d\d:(" + "|".join(METRICS) + "):(" + names + ")?$"
        for key, value in r["rows"]:
            if key not in ("since", "folded"):
                self.assertRegex(key, row)
                self.assertIsInstance(value, int)

    def test_stats_and_the_badge_json_follow_their_schema(self) -> None:
        r = workers(TRAFFIC + """
await get(front, "/full-run?url=https://shop.example.net/paid");
await get(front, "/check?url=https://shop.example.net/paid"); await get(front, "/check?url=https://shop.example.net/paid");
const out = { stats: await get(front, "/stats"), none: await get(front, "/stats/badge/urls.json"), badges: {} };
for (const m of METRICS) out.badges[m] = await get(front, `/stats/badge/${m}.json`);
console.log(JSON.stringify(out));
""".replace("METRICS", json.dumps(METRICS)))
        self.assertEqual((r["stats"]["status"], r["stats"]["cors"]), (200, "*"))
        d = json.loads(r["stats"]["body"])
        self.assertEqual(set(d), {"schema", "since", "read_at", "note", "windows"})
        self.assertEqual((d["schema"], set(d["windows"])), ("x402-conformance.usage/1", {"24h", "7d", "all"}))
        self.assertRegex(d["since"], r"^\d{4}-\d\d-\d\d$")
        for w in d["windows"].values():
            self.assertEqual(set(w), {*METRICS, "tools"})
            # over MCP one check ran and two came from the edge; over HTTP the paid run and one GET /check ran, its
            # repeat came from the edge; one Range answer did too
            self.assertEqual({m: w[m] for m in METRICS}, {"checks_run": 3, "mcp_sessions": 1, "tool_calls": 5,
                                                          "range_hits": 2, "cache_hits": 4})
            self.assertEqual(w["tools"], {"x402_check_payment_required": 3, "x402_explain_check": 1, "x402_share_case": 1,
                                          "x402_adoption_plan": 0, "x402_full_run": 0})
        for m, b in r["badges"].items():
            badge = json.loads(b["body"])
            self.assertEqual((b["status"], set(badge)), (200, {"schemaVersion", "label", "message", "color"}), m)
            self.assertEqual(badge["schemaVersion"], 1)
            self.assertRegex(badge["message"], r"^[\d,]+$")
        self.assertEqual(json.loads(r["badges"]["mcp_sessions"]["body"])["label"], "MCP sessions in 7 days")
        self.assertEqual(r["none"]["status"], 404)
        # the tool list is the hosted one, read from the code that registers it
        names = set(re.findall(r'name: "(x402_[a-z_]+)"', read("ts/mcp/src/tools.ts").split("export const AGENT_TOOLS")[0]))
        lists = re.findall(r"export const (?:AGENT_TOOLS|ALSO_HOSTED)\b[^=]*= \[(.*?)\]", read("ts/mcp/src/tools.ts"), re.S)
        self.assertEqual(len(lists), 2)
        consts = dict(re.findall(r'export const (\w+Tool)\b[^=]*= \{\s*name: "(x402_[a-z_]+)"', read("ts/mcp/src/tools.ts")))
        hosted = {consts[c] for c in re.findall(r"\w+Tool\b", " ".join(lists))} - {"x402_demo"} | {"x402_full_run"}
        self.assertLessEqual(hosted - {"x402_full_run"}, names)
        self.assertEqual(set(d["windows"]["all"]["tools"]), hosted)

    def test_the_readme_badges_point_at_the_hosts_json_mcp_host(self) -> None:
        base = json.loads(read("deploy/cloudflare/hosts.json"))["mcp_base"]
        found = re.findall(r"\[!\[([^\]]+)\]\(https://img\.shields\.io/endpoint\?url=([^)&]+)\)", read("README.md"))
        self.assertEqual(found, [("checks in 24 hours", f"{base}/stats/badge/checks_run.json"),
                                 ("MCP sessions in 7 days", f"{base}/stats/badge/mcp_sessions.json"),
                                 ("Range hits in 7 days", f"{base}/stats/badge/range_hits.json"),
                                 # XC-355: the two count badges read the project site, not the hosted server
                                 ("projects on the matrix", f"{SITE}/badge/matrix-count.json"),
                                 ("rows on the adoption page", f"{SITE}/badge/adoption-count.json")])
        page = read("docs/site/stats.html")
        self.assertIn(f'const STATS = "{base}/stats";', page)
        # the page reaches one address off the site, ours; the site-wide guard sees only a literal in fetch("...")
        off_site = [u for u in re.findall(r"""(?:https?:)?//[\w.-]+\.[a-z]{2,}[^\s"'`<>;]*""", page)
                    if not u.startswith("https://atsp-protocol.github.io/x402-conformance/")]
        self.assertEqual(off_site, [f"{base}/stats"])
        self.assertEqual(re.findall(r"fetch\(([^)]*)\)", page), ["STATS"])
        self.assertIn('href="stats.html"', read("docs/site/index.html"))

    def test_the_privacy_page_names_the_hosted_counters(self) -> None:
        text = " ".join(read("docs/legal/privacy.md").split())
        self.assertIn("We count checks run, MCP sessions, tool calls by tool name, Range hits and cache hits.", text)
        self.assertIn("A count holds no URL, no address and no identity.", text)

    def test_no_local_run_calls_our_hosts(self) -> None:
        hosts = json.loads(read("deploy/cloudflare/hosts.json"))
        names = [hosts[k].split("//", 1)[1] for k in ("mcp_base", "range_base")] + ["ledgerguard-global.workers.dev"]
        seen = 0
        for top in ("src/x402conf", "ts/src", "ts/mcp/src", "action-dist", "ts/bin"):
            for folder, dirs, files in os.walk(os.path.join(ROOT, top)):
                dirs[:] = [d for d in dirs if d not in ("node_modules", "__pycache__")]
                for f in files:
                    if f.endswith((".py", ".ts", ".js", ".mjs", ".cjs")):
                        seen += 1
                        with open(os.path.join(folder, f), encoding="utf-8", errors="replace") as h:
                            text = "\n".join(re.split(r"(?:^|\s)(?://|#|/?\*)\s", ln)[0] for ln in h)   # code, not comments
                        for n in names:
                            self.assertNotIn(n, text, os.path.join(folder, f))
        self.assertGreater(seen, 40)
        for n in names:
            self.assertNotIn(n, read("action.yml"))

    def test_the_totals_are_exact_across_the_hour_and_day_folds(self) -> None:
        # one event of each kind every hour for 30 days; after every day the totals must equal a plain recount
        r = run_node(STORAGE + """
const { Counters } = await import("./stats.js");
const H = 3600000, start = Date.UTC(2026, 11, 21, 22, 59, 59, 999); let t = start;
const s = new Storage(), c = new Counters(s, () => t), all = []; const wrong = []; let most = 0;
for (let h = 0; h < 30 * 24; h++) {
  t = start + h * H;
  const n = 1 + (h * 7) % 5;
  await c.add([...Array(n).fill(["range_hits", ""]), ["tool_calls", h % 2 ? "x402_explain_check" : "x402_share_case"]]);
  all.push([Math.floor(t / H), n, h % 2]);
  const got = (await c.totals()).windows, hour = Math.floor(t / H);
  for (const [w, size] of [["24h", 24], ["7d", 168], ["all", 1e9]]) {
    const in_ = all.filter(([at]) => at > hour - size);
    const want = [in_.reduce((a, x) => a + x[1], 0), in_.length, in_.filter((x) => x[2]).length];
    const have = [got[w].range_hits, got[w].tool_calls, got[w].tools.x402_explain_check];
    if (String(want) !== String(have)) wrong.push([h, w, want, have]);
  }
  most = Math.max(most, [...s.m.keys()].filter((k) => k.startsWith("h:")).length);
}
t += 60 * 24 * H; await c.add([["range_hits", ""]]);   // two silent months, then one hit
const late = (await c.totals()).windows;
console.log(JSON.stringify({ wrong: wrong.slice(0, 3), most, since: await s.get("since"),
  late: [late["24h"].range_hits, late["7d"].range_hits, late.all.range_hits],
  sum: all.reduce((a, x) => a + x[1], 0), hoursLeft: [...s.m.keys()].filter((k) => k.startsWith("h:")).length }));
""", lambda kit: None)
        self.assertEqual(r["wrong"], [])
        self.assertEqual(r["since"], "2026-12-21")
        self.assertEqual(r["late"], [1, 1, r["sum"] + 1])
        self.assertEqual(r["hoursLeft"], 1, "the old hours were added to their days")
        self.assertLessEqual(r["most"], 2 * (8 * 24 + 1), "hours are kept for 8 days")

    def test_a_counter_that_cannot_be_written_never_delays_or_fails_an_answer(self) -> None:
        r = workers("""
const never = new Promise(() => {});
const kinds = { missing: undefined, throws: { getByName() { throw new Error("no store"); } },
  rejects: { getByName: () => ({ fetch: async () => { throw new Error("down"); } }) },
  hangs: { getByName: () => ({ fetch: () => never }) } };
const hello = JSON.stringify({ jsonrpc: "2.0", id: 7, method: "initialize", params: {} });
const out = {};
for (const [name, STATS] of Object.entries(kinds)) for (const c of [{}, { waitUntil: () => {} }]) {
  const e = { ...env, STATS };
  const a = await front.fetch(new Request("https://mcp.invalid/mcp", { method: "POST", body: hello }), e, c);
  const b = await range.fetch(new Request("https://range.invalid/range/P1"), e, c);
  (out[name] ??= []).push([a.status, (await a.json()).id, b.status, (await b.text()).length > 0]);
}
const bad = await front.fetch(new Request("https://mcp.invalid/stats"), { ...env, STATS: kinds.rejects }, {});
console.log(JSON.stringify({ out, stats: [bad.status, bad.headers.get("retry-after")] }));
""")
        self.assertEqual(set(r["out"]), {"missing", "throws", "rejects", "hangs"})
        for name, answers in r["out"].items():
            self.assertEqual(answers, [[200, 7, 200, True]] * 2, name)   # case P1 answers 200: that is its fault
        self.assertEqual(r["stats"], [503, "60"], "the totals say they cannot be read; they are never made up")

    def test_no_account_token_is_read_or_needed(self) -> None:
        for rel in ("deploy/cloudflare/stats.js", "deploy/cloudflare/mcp-container/src/index.js",
                    "deploy/cloudflare/range-worker/src/index.js"):
            self.assertNotRegex(read(rel), r"api\.cloudflare\.com|API_TOKEN|ACCOUNT_ID|analytics_engine|writeDataPoint", rel)
        used = set(re.findall(r"\benv\.([A-Z_]+)", read("deploy/cloudflare/stats.js")))
        self.assertEqual(used, {"STATS"}, "the counters read one binding and no setting")
        mcp, rng = config("mcp-container"), config("range-worker")
        self.assertIn({"name": "STATS", "class_name": "UsageStats"}, mcp["durable_objects"]["bindings"])
        self.assertEqual(mcp["exports"]["UsageStats"], {"type": "durable-object", "storage": "sqlite"})
        self.assertEqual(rng["durable_objects"]["bindings"], [
            {"name": "STATS", "class_name": "UsageStats", "script_name": mcp["name"]}])


if __name__ == "__main__":
    unittest.main()
