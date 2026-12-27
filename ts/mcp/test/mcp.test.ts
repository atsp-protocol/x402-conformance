// The MCP server over real stdio, the Vercel AI SDK tools through generateText with a mock model, and the LangChain
// tools through invoke(). Everything runs on loopback against the facilitator double and the built-in demo server.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, describe, test } from "node:test";
import { readFileSync } from "node:fs";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { generateText } from "ai";
import { MockLanguageModelV3 } from "ai/test";
import { startDouble } from "x402-conformance-svm";
import { x402ConformanceTools as aiTools } from "../src/ai-sdk.js";
import { x402ConformanceTools as lcTools } from "../src/langchain.js";
import { startDemoServer } from "../src/demo.js";
import { AGENT_TOOLS, ALL_TOOLS } from "../src/tools.js";

const BIN = new URL("../src/bin.js", import.meta.url).pathname;
const text = (r: any) => r.content.map((c: any) => c.text).join("\n");
const explainCheck = (id: string) => ALL_TOOLS.find((t) => t.name === "x402_explain_check")!.run({ id }, "mcp");

// A loopback route that answers like the demo server and records the User-Agent.
let route = "", lastUA = "";
let demo: Awaited<ReturnType<typeof startDemoServer>>, d0: Awaited<ReturnType<typeof startDouble>>;
const proxy = http.createServer(async (rq, rs) => {
  lastUA = String(rq.headers["user-agent"] ?? "");
  const r = await fetch(demo.url);
  rs.writeHead(r.status, Object.fromEntries(r.headers));
  rs.end(await r.text());
});
before(async () => {
  d0 = await startDouble(0);
  demo = await startDemoServer(d0.url);
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  route = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}/paid`;
});
after(async () => { proxy.closeAllConnections(); await new Promise((ok) => proxy.close(ok)); await demo.close(); await d0.close(); });

describe("MCP server over stdio", () => {
  let client: Client;
  before(async () => {
    client = new Client({ name: "test", version: "0" });
    await client.connect(new StdioClientTransport({ command: process.execPath, args: [BIN] }));
  });
  after(async () => { await client.close(); });

  test("lists every tool with annotations", async () => {
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map((t) => t.name).sort(), [...ALL_TOOLS.map((t) => t.name), "x402_adopt"].sort());
    const check = tools.find((t) => t.name === "x402_check_payment_required")!;
    assert.equal(check.annotations?.readOnlyHint, true);
    assert.ok((check.inputSchema as any).properties.url);
  });
  test("every tool advertises an output schema, and a call returns matching structured content", async () => {
    const { tools } = await client.listTools();
    for (const t of tools) assert.ok(t.outputSchema, `${t.name} has an outputSchema`);
    const r: any = await client.callTool({ name: "x402_demo", arguments: {} });
    assert.equal(r.structuredContent.schema, "x402-conformance.report/1");
    assert.equal(typeof r.structuredContent.summary.checks, "number");
    assert.equal(r.structuredContent.summary.failed, 0);
  });
  test("serves the agent surface as resources, and the catalogue", async () => {
    const { resources } = await client.listResources();
    const uris = resources.map((r) => r.uri);
    for (const u of ["x402://agent/index", "x402://agent/adopt", "x402://agent/adopt-2", "x402://agent/catalog"])
      assert.ok(uris.includes(u), u);
    const idx = JSON.parse(String(((await client.readResource({ uri: "x402://agent/index" })).contents[0] as any).text));
    assert.equal(idx.schema, "x402-conformance.agent-index/1");
    const cat = JSON.parse(String(((await client.readResource({ uri: "x402://agent/catalog" })).contents[0] as any).text));
    assert.ok(cat.counts.total > 0);
  });
  test("serves one check and one fix by id through the resource templates", async () => {
    const { resourceTemplates } = await client.listResourceTemplates();
    const names = resourceTemplates.map((t) => t.name);
    assert.ok(names.includes("check") && names.includes("fix"), names.join(","));
    const c = JSON.parse(String(((await client.readResource({ uri: "x402://checks/R3" })).contents[0] as any).text));
    assert.equal(c.id, "R3");
    const f = String(((await client.readResource({ uri: "x402://fixes/R3" })).contents[0] as any).text);
    assert.match(f, /^## R3/);
    await assert.rejects(client.readResource({ uri: "x402://checks/Z9" }));
  });
  test("x402_demo passes on the reference demo server, and funnels to the badge", async () => {
    const r = await client.callTool({ name: "x402_demo", arguments: {} });
    const t = text(r);
    assert.match(t, /20 checks, 0 failed/);
    assert.match(t, /Add the badge/);
    assert.match(t, /"via": "mcp"/);
  });
  test("x402_demo with a faulty server fails R2-R9 and points to the fix, the corpus and sharing", async () => {
    const t = text(await client.callTool({ name: "x402_demo", arguments: { fault: "serve_on_any_settle" } }));
    for (const id of ["R2", "R3", "R5", "R9"]) assert.match(t, new RegExp(`"${id}"`));
    assert.match(t, /(FIXES\.md|\/fixes\/[\d.]+\/)#r3/);
    assert.match(t, /tree\/main\/corpus\b/);
    assert.match(t, /corpus-case\.yml/);
  });
  test("x402_check_payment_required: one unpaid GET, tagged via=mcp", async () => {
    const t = text(await client.callTool({ name: "x402_check_payment_required", arguments: { url: route } }));
    assert.match(t, /9 checks, 0 failed/);
    assert.match(lastUA, /via=mcp\)$/);
  });
  test("x402_check_payment_required refuses non-http URLs", async () => {
    const r: any = await client.callTool({ name: "x402_check_payment_required", arguments: { url: "file:///etc/passwd" } });
    assert.equal(r.isError, true);
  });
  test("start the double, run your server against it, probe it, stop it", async () => {
    const s = text(await client.callTool({ name: "x402_start_facilitator_double", arguments: {} }));
    const url = s.match(/http:\/\/127\.0\.0\.1:\d+/)![0];
    const mine = await startDemoServer(url);
    try {
      const p = text(await client.callTool({ name: "x402_probe_resource_server", arguments: { resource_url: mine.url } }));
      assert.match(p, /11 checks, 0 failed/);
    } finally { await mine.close(); }
    assert.match(text(await client.callTool({ name: "x402_stop_facilitator_double", arguments: {} })), /stopped/);
  });
  test("the probe refuses a non-loopback URL and a missing double", async () => {
    const a: any = await client.callTool({ name: "x402_probe_resource_server", arguments: { resource_url: "https://example.com/paid" } });
    assert.equal(a.isError, true);
    assert.match(text(a), /loopback/);
    const b: any = await client.callTool({ name: "x402_probe_resource_server", arguments: { resource_url: "http://127.0.0.1:1/paid" } });
    assert.equal(b.isError, true);
  });
  test("explain returns the fix text for a check", async () => {
    const r: any = await explainCheck("R14");
    assert.match(r.text, /^## R14/);
    assert.match(String(r.data.fix), /^## R14/);
  });

  test("explain returns the corpus cases for a check", async () => {
    const r: any = await explainCheck("R14");
    assert.ok(r.data.corpus_cases.some((c: any) => c.file === "2026-10-22-R14-x402-core.json"), JSON.stringify(r.data));
    assert.match(r.text, /Corpus cases/);
    assert.deepEqual((await explainCheck("S1") as any).data.corpus_cases, []);
  });

  test("explain returns the spec anchor for a check", async () => {
    const r: any = await explainCheck("S0");
    assert.equal(r.data.anchor?.spec_file, "specs/x402-specification-v2.md");
    assert.equal(r.data.anchor?.line_start, 439);
    assert.match(r.text, /Spec anchor: specs\/x402-specification-v2\.md lines 439-441/);
    assert.equal((await explainCheck("R14") as any).data.anchor, null);
  });

  test("x402_explain_check returns the FIXES.md section", async () => {
    const t = text(await client.callTool({ name: "x402_explain_check", arguments: { id: "R3" } }));
    assert.match(t, /^## R3/);
    assert.match(t, /(FIXES\.md|\/fixes\/[\d.]+\/)#r3/);
    const low = text(await client.callTool({ name: "x402_explain_check", arguments: { id: "R11a" } }));
    assert.match(low, /^## R11a/);
    assert.match(low, /(FIXES\.md|\/fixes\/[\d.]+\/)#r11a/);
    const bad: any = await client.callTool({ name: "x402_explain_check", arguments: { id: "Z9" } });
    assert.equal(bad.isError, true);
  });
  test("x402_share_case anonymises a failing report and sends nothing", async () => {
    const failing = text(await client.callTool({ name: "x402_demo", arguments: { fault: "serve_on_any_settle" } }));
    const report = JSON.parse(failing.slice(failing.indexOf("\n{") + 1));
    const t = text(await client.callTool({ name: "x402_share_case", arguments: { report, framework: "demo" } }));
    assert.match(t, /nothing was sent/);
    assert.match(t, /issues\/new\?template=corpus-case\.yml/);
    assert.ok(!t.includes("127.0.0.1"));
    // XC-445: the very case that both ports make
    const root = new URL("../../../../corpus/fixtures/", import.meta.url), file = (n: string) => readFileSync(new URL(n, root), "utf8");
    const { report: planted, stack: { language: _, ...stack } } = JSON.parse(file("shared-input.json"));
    const same = text(await client.callTool({ name: "x402_share_case", arguments: { report: planted, ...stack } }));
    const { stack: { language: __, ...said }, ...rest } = JSON.parse(file("shared-expected.json"));
    assert.deepEqual(JSON.parse(same.slice(same.indexOf("\n{") + 1)), { ...rest, stack: said });
    assert.ok(!same.includes("zebrafish"));
  });
});

describe("Vercel AI SDK", () => {
  test("exposes only the agent-safe tools", () => {
    assert.deepEqual(Object.keys(aiTools()).sort(), AGENT_TOOLS.map((t) => t.name).sort());
  });
  test("a model's tool call runs the check through generateText, tagged via=ai-sdk", async () => {
    const model = new MockLanguageModelV3({
      doGenerate: async () => ({
        content: [{ type: "tool-call", toolCallId: "c1", toolName: "x402_check_payment_required", input: JSON.stringify({ url: route }) }],
        finishReason: { unified: "tool-calls", raw: "tool_calls" },
        usage: { inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 }, outputTokens: { total: 1, text: 1, reasoning: 0 } },
        warnings: [],
      }) as any,
    });
    const r = await generateText({ model, tools: aiTools(), prompt: "check it" });
    assert.equal(r.toolResults.length, 1);
    assert.match(String(r.toolResults[0].output), /9 checks, 0 failed/);
    assert.match(lastUA, /via=ai-sdk\)$/);
  });
});

describe("LangChain", () => {
  test("tools invoke the same checks, tagged via=langchain", async () => {
    const tools = lcTools();
    assert.deepEqual(tools.map((t) => t.name).sort(), AGENT_TOOLS.map((t) => t.name).sort());
    const check = tools.find((t) => t.name === "x402_check_payment_required")!;
    assert.match(String(await check.invoke({ url: route })), /9 checks, 0 failed/);
    assert.match(lastUA, /via=langchain\)$/);
    const explain = tools.find((t) => t.name === "x402_explain_check")!;
    assert.match(String(await explain.invoke({ id: "P5" })), /^## P5/);
  });
});
