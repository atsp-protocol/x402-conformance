// XC-372: x402_adoption_plan, on the real server: it hands out agent/adopt.json for one path and does nothing else.
import assert from "node:assert/strict";
import childProcess from "node:child_process";
import fs, { existsSync, readFileSync } from "node:fs";
import http from "node:http";
import https from "node:https";
import net from "node:net";
import path from "node:path";
import { mock, test } from "node:test";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { ElicitRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { HOSTED_TOOLS } from "../src/http.js";
import { createServer } from "../src/server.js";
import { AGENT_TOOLS, ALL_TOOLS, planTool, type ToolDef } from "../src/tools.js";

const ROOT = (() => {   // the repository, from dist/test or from test
  let d = path.dirname(fileURLToPath(import.meta.url));
  while (!existsSync(path.join(d, "tools/adopt_runner.py"))) d = path.dirname(d);
  return d;
})();
const adopt = JSON.parse(readFileSync(path.join(ROOT, "agent/adopt.json"), "utf8"));
const version = JSON.parse(readFileSync(path.join(ROOT, "ts/mcp/package.json"), "utf8")).version;
const NAME = "x402_adoption_plan";

async function connected(tools: ToolDef<any>[], capabilities: object = {}): Promise<Client> {
  const client = new Client({ name: "plan", version: "0" }, { capabilities });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([createServer(tools).connect(b), client.connect(a)]);
  await client.listTools();   // the client now holds each output schema and checks the answer against it
  return client;
}
const call = async (client: Client, args: object = {}): Promise<any> => client.callTool({ name: NAME, arguments: args as any });

test("x402_adoption_plan returns the steps of the path asked for with every placeholder and its rule", async () => {
  const client = await connected(HOSTED_TOOLS);
  const [none, ci, listing] = [await call(client), await call(client, { path: "ci" }), await call(client, { path: "listing" })];
  assert.deepEqual(none.structuredContent, ci.structuredContent, "no path is the path ci");
  assert.deepEqual(ci.structuredContent.steps, adopt.steps.filter((s: any) => s.path !== "listing"));
  assert.deepEqual(listing.structuredContent.steps, adopt.steps);
  for (const { structuredContent: plan } of [ci, listing]) {
    // whatever the steps and the files they write leave open is there, with how it is found and checked
    const written = plan.steps.flatMap((s: any) => s.writes.map((w: any) => w.template));
    assert.deepEqual(Object.keys(plan.templates).sort(), [...new Set(written)].sort());
    const open = JSON.stringify([plan.steps.map((s: any) => [s.commands, s.writes, s.verify]), plan.templates]);
    const names = [...new Set([...open.matchAll(/<([A-Z][A-Z0-9_]*)>/g)].map((m) => m[1]))].sort();
    assert.ok(names.length > 5);
    assert.deepEqual(Object.keys(plan.placeholders).sort(), names);
    for (const n of names) {
      assert.deepEqual(plan.placeholders[n], adopt.placeholders[n]);
      assert.ok(plan.placeholders[n].resolve.kind && plan.placeholders[n].check, n);
    }
  }
  assert.ok(!JSON.stringify(ci.structuredContent.steps).includes("--add-topic"), "the CI path lists nothing");
  await client.close();
});

test("the plan a call returns equals agent/adopt.json at the version of the package", async () => {
  const client = await connected(HOSTED_TOOLS);
  const r = await call(client, { path: "listing" }), plan = r.structuredContent;
  assert.equal(plan.suite_version, version);
  for (const member of ["schema", "steps", "autonomy", "consent", "user_actions", "stop_rules"])
    assert.deepEqual(plan[member], adopt[member], member);
  for (const member of ["placeholders", "templates"])
    for (const [k, v] of Object.entries(plan[member])) assert.deepEqual(v, adopt[member][k], k);
  // a client that shows the text alone gives its agent the same plan
  const text: string = r.content[0].text;
  assert.deepEqual(JSON.parse(text.slice(text.indexOf("{"))), plan);
  await client.close();
});

test("an unknown path is refused with the paths that exist", async () => {
  const client = await connected(HOSTED_TOOLS);
  for (const asked of ["merge", "", "constructor", "CI", 7]) {
    const r = await call(client, { path: asked }).catch((e) => ({ isError: true, content: [{ text: String(e.message) }] }));
    assert.equal(r.isError, true, String(asked));
    assert.match(r.content[0].text, /ci/);
    assert.match(r.content[0].text, /listing/);
    assert.equal(r.structuredContent, undefined);
  }
  await assert.rejects(planTool.run({ path: "constructor" } as any, "mcp"), /there are ci and listing/);
  await client.close();
});

test("the call makes no request and writes nothing and records no consent", async () => {
  const did: string[] = [];
  const watched: [any, string][] = [[globalThis, "fetch"], [http, "request"], [https, "request"], [net, "connect"],
    [net, "createConnection"], [childProcess, "spawn"], [childProcess, "exec"], [fs, "writeFile"], [fs, "writeFileSync"],
    [fs, "appendFileSync"], [fs, "createWriteStream"], [fs, "mkdirSync"], [fs, "openSync"]];
  const spies = watched.map(([on, name]) => mock.method(on, name as never, (() => { did.push(name); throw new Error("no"); }) as never));
  let asked = 0;
  const client = await connected(ALL_TOOLS, { elicitation: {} });
  client.setRequestHandler(ElicitRequestSchema, async () => { asked++; return { action: "decline" as const }; });
  try {
    const [first, second] = [await call(client, { path: "listing" }), await call(client, { path: "listing" })];
    assert.notEqual(first.isError, true, JSON.stringify(first.content).slice(0, 300));
    assert.deepEqual(second, first, "the same answer for every call");
    assert.deepEqual([did, asked], [[], 0]);
    // no consent came of it: x402_adopt still has to ask
    const r: any = await client.callTool({ name: "x402_adopt", arguments: {} });
    assert.deepEqual([asked, r.structuredContent.requested, r.structuredContent.steps], [1, false, []]);
  } finally {
    for (const s of spies) (s as any).mock.restore();
    await client.close();
  }
});

test("the hosted configuration lists x402_adoption_plan", async () => {
  assert.ok(HOSTED_TOOLS.some((t) => t.name === NAME));
  // the AI SDK and LangChain adapters give AGENT_TOOLS: the four read-only tools and no more (XC-12)
  assert.deepEqual(AGENT_TOOLS.map((t) => t.name).sort(),
    ["x402_check_payment_required", "x402_demo", "x402_explain_check", "x402_share_case"]);
  const client = await connected(HOSTED_TOOLS);
  const t = (await client.listTools()).tools.find((x) => x.name === NAME);
  assert.ok(t);
  assert.deepEqual(t.annotations, { readOnlyHint: true, destructiveHint: false, openWorldHint: false });
  assert.deepEqual((t.inputSchema as any).properties.path.enum, ["ci", "listing"]);
  assert.equal((t.inputSchema as any).required, undefined, "the path may be left out");
  await client.close();
});

test("the description of x402_adoption_plan says it returns the plan and does nothing else", () => {
  assert.match(planTool.description, /^Returns the plan and does nothing else: /);
  assert.match(planTool.description, /sends no request, writes nothing and records no consent/);
  assert.match(planTool.description, /ask the user before you follow it/);
});

test("the stdio server lists x402_adoption_plan too and x402_adopt answers as before", async () => {
  const bin = fileURLToPath(new URL("../src/bin.js", import.meta.url));
  const client = new Client({ name: "plan", version: "0" });
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [bin] }));
  try {
    const { tools } = await client.listTools();
    const names = tools.map((t) => t.name);
    assert.ok(names.includes(NAME) && names.includes("x402_adopt"));
    assert.deepEqual((await call(client)).structuredContent.steps, adopt.steps.filter((s: any) => s.path !== "listing"));
    // reading the plan was no request: without a client that can ask, x402_adopt gives the request text and no steps
    const r: any = await client.callTool({ name: "x402_adopt", arguments: {} });
    assert.equal(r.structuredContent.requested, false);
    assert.match(r.structuredContent.request, /^Adopt x402-conformance in this project\?/);
    assert.deepEqual(r.structuredContent.steps, []);
  } finally { await client.close(); }
});
