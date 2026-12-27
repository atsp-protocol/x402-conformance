// XC-281: the hosted paid tier. Testnets only, no key in the repository, the free tier unchanged, and the paid tool's
// own x402 answers pass the suite's X1 and X2, through the real hosted path (the handler, with the outbound guard on).
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { spawn } from "node:child_process";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { after, test } from "node:test";
import { checkMcpPaymentRequired, checkPaymentRequired, probe, probeMcpOwnTerms, probeMcpTransport, startDouble } from "x402-conformance-svm";
import { HOSTED_TOOLS, handler, installGuard, loadPaidTier, nodeSend, setPaidTier, setResolveForTests, setSendForTests } from "../src/http.js";
import { ASSESSES, ASSESSMENT, BASE_SEPOLIA, PAID_NETWORKS, PAID_TOOL, SOLANA_DEVNET, clearFreeRunCache, createPaidTier,
  freeRunProject, fullRun, paidConfigFromEnv, spelled } from "../src/paid.js";
import { PERMISSION_PATH } from "../src/permission.js";

// Test inputs only: well-formed addresses that receive nothing; the operator sets the real ones at deploy.
const EVM_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const SVM_TO = "11111111111111111111111111111112";
// The free-run record the tests serve on loopback; set per test. Unreachable by default, so nothing is free.
let recordUrl = "http://127.0.0.1:9/rows.json";
const env = (o: Record<string, string>) => ({ X402_FREE_RUN_RECORD: recordUrl, X402_PAID_FACILITATOR: "https://x402.org/facilitator",
  X402_PAID_PAY_TO_EVM: EVM_TO, X402_PAID_PAY_TO_SVM: SVM_TO, X402_PAID_AMOUNT: "10000",
  X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid", ...o });

// The client side of these tests, captured before the hosted guard replaces the process's fetch.
const clientFetch = globalThis.fetch;
const servers: Server[] = [];
after(async () => { setPaidTier(null); for (const s of servers) await new Promise((ok) => s.close(() => ok(null))); });
async function hosted(): Promise<string> {
  const s = createServer(handler);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}/mcp`;
}
const baseOf = (mcpUrl: string) => mcpUrl.replace(/\/mcp$/, "");
async function rpc(url: string, method: string, params: unknown = {}): Promise<any> {
  const r = await clientFetch(url, { method: "POST", headers: { "content-type": "application/json",
    accept: "application/json, text/event-stream" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
  return JSON.parse(await r.text());
}

// The address the paid self-checks buy a run for. It answers: a run for an address without an answer is not charged (XC-432).
// The guard refuses loopback, so the name has a public address and the one function that sends is answered here instead.
const SHOP = "http://shop.example/paid";
const answers = (sendReal: typeof nodeSend): typeof nodeSend => async (url, init) =>
  url.hostname === "shop.example" ? new Response("free", { status: url.pathname === "/paid" ? 200 : 404 }) : sendReal(url, init);
const resolves = async (host: string) => [host === "shop.example" ? "93.184.216.34" : "127.0.0.1"];
/** The same two lines for the hosted process: loaded before its entry, which is started by this import as by its own. */
const preload = "data:text/javascript," + encodeURIComponent(`import { nodeSend, setResolveForTests, setSendForTests } from ${JSON.stringify(new URL("../src/http.js", import.meta.url).href)};
setResolveForTests(${resolves}); setSendForTests((${answers})(nodeSend));`);

test("the paid tier accepts only base sepolia or solana devnet", async () => {
  assert.deepEqual([...PAID_NETWORKS].sort(), [BASE_SEPOLIA, SOLANA_DEVNET].sort());
  assert.deepEqual(paidConfigFromEnv(env({}))?.networks, [BASE_SEPOLIA, SOLANA_DEVNET]);
  assert.deepEqual(paidConfigFromEnv(env({ X402_PAID_NETWORKS: SOLANA_DEVNET }))?.networks, [SOLANA_DEVNET]);
  for (const n of ["eip155:999999", "solana:devnet", "base-sepolia", "eip155:84532 ", "eip155:*", "foo"]) {
    if (n.trim() === BASE_SEPOLIA) continue;
    assert.throws(() => paidConfigFromEnv(env({ X402_PAID_NETWORKS: n })), /refused network/, n);
  }
  // the offer the tier builds names only allowlisted networks
  const d = await startDouble(0);
  try {
    const tier = await createPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url }))!);
    assert.ok(tier.requirements.length >= 1);
    for (const r of tier.requirements) assert.ok(PAID_NETWORKS.includes(r.network), r.network);
  } finally { await d.close(); }
});

test("the paid tier refuses every mainnet network", () => {
  // Base, Ethereum, Polygon, Arbitrum, Optimism, Avalanche mainnets and Solana mainnet, in CAIP-2 and in V1 names
  for (const n of ["eip155:8453", "eip155:1", "eip155:137", "eip155:42161", "eip155:10", "eip155:43114",
    "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "base", "solana", "ethereum"]) {
    assert.throws(() => paidConfigFromEnv(env({ X402_PAID_NETWORKS: n })), /refused network/, n);
    assert.throws(() => paidConfigFromEnv(env({ X402_PAID_NETWORKS: `${SOLANA_DEVNET},${n}` })), /refused network/, n);
  }
});

test("the paid tier holds no key in the repository", () => {
  // no default: unset, there is no tier; set, every address and the price come from the operator's environment
  assert.equal(paidConfigFromEnv({}), null);
  assert.throws(() => paidConfigFromEnv({ X402_PAID_FACILITATOR: "https://x402.org/facilitator", X402_PAID_AMOUNT: "1",
    X402_PAID_PUBLIC_BASE: "https://mcp.x402-conformance.invalid" }),
    /PAY_TO/);
  assert.throws(() => paidConfigFromEnv(env({ X402_PAID_FACILITATOR: "http://x402.org/facilitator" })), /https/);
  // no private key, mnemonic or secret in the package's source or manifest: 32-byte hex, 64-byte base58, seed words
  const root = new URL("../../", import.meta.url).pathname;
  const files: string[] = [join(root, "package.json")];
  const walk = (d: string) => { for (const f of readdirSync(d)) { const p = join(d, f);
    if (statSync(p).isDirectory()) walk(p); else if (/\.(ts|mjs|js|json)$/.test(f)) files.push(p); } };
  walk(join(root, "src"));
  for (const f of files) {
    const s = readFileSync(f, "utf8");
    assert.doesNotMatch(s, /0x[0-9a-fA-F]{64}\b/, `${f}: a 32-byte hex value`);
    assert.doesNotMatch(s, /\b[1-9A-HJ-NP-Za-km-z]{86,90}\b/, `${f}: a base58 secret key`);
    assert.doesNotMatch(s, /(PRIVATE_KEY|SECRET_KEY|MNEMONIC|SEED_PHRASE)\s*[:=]/i, `${f}: a key setting`);
  }
  const paid = readFileSync(join(root, "src", "paid.ts"), "utf8");
  assert.doesNotMatch(paid, /payTo:\s*"/, "no pay-to address is written in the code");
});

test("the free tier answers as before", async () => {
  setPaidTier(null);
  const url = await hosted();
  const free = await rpc(url, "tools/list");
  assert.deepEqual(free.result.tools.map((t: any) => t.name).sort(), HOSTED_TOOLS.map((t) => t.name).sort());
  const freeCall = await rpc(url, "tools/call", { name: "x402_explain_check", arguments: { id: "P1" } });
  const d = await startDouble(0);
  try {
    setPaidTier(await createPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url }))!));
    const both = await rpc(url, "tools/list");
    assert.deepEqual(both.result.tools.map((t: any) => t.name).sort(), [...HOSTED_TOOLS.map((t) => t.name), PAID_TOOL].sort());
    // a free tool's definition and answer are the same with the paid tier on
    for (const t of free.result.tools) assert.deepEqual(both.result.tools.find((x: any) => x.name === t.name), t);
    const call = await rpc(url, "tools/call", { name: "x402_explain_check", arguments: { id: "P1" } });
    assert.notEqual(call.result.isError, true);
    // the same answer as with the paid tier off, structured content included (XC-272 types every tool's output)
    assert.deepEqual(call.result, freeCall.result);
  } finally { setPaidTier(null); await d.close(); }
});

test("XC-281 self-check: the paid tool's own answers pass X1 and X2 through the hosted path, guard on", async () => {
  installGuard();
  setResolveForTests(resolves); setSendForTests(answers(nodeSend));
  const url = await hosted();
  for (const network of [SOLANA_DEVNET, BASE_SEPOLIA]) {
    const d = await startDouble(0);
    try {
      await loadPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: network })));
      const target = { url, tool: PAID_TOOL, arguments: { url: SHOP } };
      const [x1] = await checkMcpPaymentRequired(target, { initialize: true, fetch: clientFetch });
      assert.equal(x1.pass, true, `${network} X1: ${JSON.stringify(x1)}`);
      const [x2] = await probeMcpTransport(target, d, { network, fetch: clientFetch });
      assert.equal(x2.pass, true, `${network} X2: ${JSON.stringify(x2, null, 1)}`);
      const [x4] = await probeMcpOwnTerms(target, d, { network, fetch: clientFetch });
      assert.equal(x4.status, "pass", `${network} X4: ${JSON.stringify(x4, null, 1)}`);
    } finally { setPaidTier(null); await d.close(); }
  }
});

// The hosted entry as deployed: its own process (node dist/src/http.js), guard installed by start(), the paid tier
// loaded from its environment before it listens. The suite probes it from this process.
async function freePort(): Promise<number> {
  const s = createServer();
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const port = (s.address() as AddressInfo).port;
  await new Promise((ok) => s.close(() => ok(null)));
  return port;
}
async function hostedProcess(extra: Record<string, string>): Promise<{ base: string; stop(): Promise<void> }> {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const child = spawn(process.execPath, ["--import", preload, new URL("../src/http.js", import.meta.url).pathname],
    { env: { ...process.env, PORT: String(port), ...env({ X402_PAID_PUBLIC_BASE: base, ...extra }) }, stdio: "ignore" });
  for (let i = 0; i < 100; i++) {
    try { if ((await clientFetch(`${base}/healthz`)).ok) break; } catch { /* not listening yet */ }
    await new Promise((ok) => setTimeout(ok, 100));
  }
  return { base, stop: () => new Promise((ok) => { child.once("exit", () => ok()); child.kill(); }) };
}

test("XC-281 self-check: GET /full-run passes P1-P7 and the paid-route checks against the hosted process", async () => {
  globalThis.fetch = clientFetch;  // this process is only the client here
  for (const network of [SOLANA_DEVNET, BASE_SEPOLIA]) {
    const d = await startDouble(0);
    const h = await hostedProcess({ X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: network });
    try {
      const route = `${h.base}/full-run?url=${encodeURIComponent(SHOP)}`;
      const p = await checkPaymentRequired(route);
      const pFailed = p.results.filter((r: any) => !r.pass && r.status !== "unsupported" && r.status !== "not_applicable");
      assert.deepEqual(pFailed.map((r: any) => r.check), [], `${network} P1-P7: ${JSON.stringify(p.results, null, 1)}`);
      const unpaid = await clientFetch(route);
      assert.equal(unpaid.status, 402);
      const pr = JSON.parse(Buffer.from(unpaid.headers.get("payment-required") ?? "", "base64").toString("utf8"));
      assert.equal(pr.resource.url, `${h.base}/full-run`, "the resource URL comes from the fixed public base");
      assert.ok(pr.extensions?.bazaar?.info && pr.extensions?.bazaar?.schema, "the 402 carries extensions.bazaar");
      assert.ok(pr.accepts.every((a: any) => PAID_NETWORKS.includes(a.network)), "only allowlisted networks offered");
      const rs = await probe(route, d, { deadlineMs: 15_000 });
      const rFailed = rs.filter((r: any) => !r.pass && r.status !== "unsupported" && r.status !== "not_applicable");
      assert.deepEqual(rFailed.map((r: any) => r.check), [], `${network} probe: ${JSON.stringify(rFailed, null, 1)}`);
      assert.ok(rs.some((r: any) => r.pass && r.status === "pass"), `${network}: the probe graded nothing`);
    } finally { await h.stop(); await d.close(); }
  }
});

// --- what the assessment says it grades is what its run grades (XC-365) ---
/** Every check id a text names, its ranges written out. */
function idsIn(text: string): string[] {
  const ids = new Set(text.match(/\b[PRD]\d+[a-z]?\b/g) ?? []);
  for (const [, f, lo, hi] of text.matchAll(/\b([A-Z])(\d+)-\1(\d+)\b/g)) for (let n = Number(lo); n <= Number(hi); n++) ids.add(`${f}${n}`);
  return [...ids].sort();
}
/** The checks that stand on one side only: graded and not described, described and not graded. */
const apart = (graded: string[], text: string) => ({ undescribed: graded.filter((i) => !idsIn(text).includes(i)),
  ungraded: idsIn(text).filter((i) => !graded.includes(i)) });
/** The ids a real run grades on a target that lets every check of the run be graded: the paid route's own 402 (EVM USDC,
 * a bazaar declaration), a permission record for all three gated checks, and a facilitator on the same origin. */
async function gradedByARun(): Promise<string[]> {
  globalThis.fetch = clientFetch;
  const d = await startDouble(0);
  setPaidTier(await createPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: BASE_SEPOLIA }))!));
  const s = createServer((q, r) => {
    if (q.url !== PERMISSION_PATH) { handler(q, r); return; }
    r.writeHead(200, { "content-type": "application/json" });
    r.end(JSON.stringify({ origin, checks: { R16a: ["HEAD"], R24: ["GET"], D1: ["GET"] }, purpose: "XC-365",
      authorised_by: "this test", expires: new Date(Date.now() + 3_600_000).toISOString() }));
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const origin = `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
  try {
    const { data } = await fullRun({ url: `${origin}/full-run`, facilitator: origin }, "mcp");
    const rows = data.results as { check: string; detail: any }[];
    assert.deepEqual(rows.filter((r) => r.detail?.not_run).map((r) => r.check), [], "nothing was left out for want of a record");
    return [...new Set(rows.map((r) => r.check.split(" ")[0]))].sort();
  } finally {
    setPaidTier(null);
    s.closeAllConnections();
    await new Promise((ok) => s.close(() => ok(null)));
    await d.close();
  }
}

test("the assessment's description names exactly the checks its run can grade", async () => {
  const graded = await gradedByARun();
  assert.deepEqual(apart(graded, ASSESSMENT), { undescribed: [], ungraded: [] });
  assert.deepEqual(Object.values(ASSESSES).flatMap((v) => v.split(" ")).sort(), graded, "the list the sentence is built from");
  assert.equal(spelled("P1 P2 P3 P5 P6 R16a"), "P1-P3, P5, P6 and R16a");
  assert.equal(spelled("D1"), "D1");
});

test("a check the run grades and the description does not name fails", async () => {
  const graded = await gradedByARun();
  assert.deepEqual(apart([...graded, "P16"], ASSESSMENT), { undescribed: ["P16"], ungraded: [] }, "a check added to the run alone");
  for (const id of graded) {
    const without = `x: ${graded.filter((i) => i !== id).join(" ")}`;
    assert.deepEqual(apart(graded, without), { undescribed: [id], ungraded: [] }, `${id} taken out of the description`);
  }
  assert.deepEqual(apart(graded, `${ASSESSMENT} P14`), { undescribed: [], ungraded: ["P14"] }, "a check the run cannot grade");
  // the sentence that stood here until 2.0.0
  const old = "P1-P7; R16a and R24 with a permission record from its origin; D1 with a facilitator that serves one";
  assert.deepEqual(apart(graded, old).undescribed, ["P11", "P12", "P13", "P15"]);
});

// --- the six-month free-run window (XC-97 terms; the owner, 19 Dec 2026) ---
const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
async function serveJson(body: () => unknown): Promise<{ url: string; close(): Promise<void> }> {
  const s = createServer((_q, r) => { r.writeHead(200, { "content-type": "application/json" }); r.end(JSON.stringify(body())); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/rows.json`,
    close: () => new Promise((ok) => s.close(() => ok())) };
}
/** A paid route that answers 402: a real target for a real full run. */
async function target402(): Promise<{ url: string; origin: string; close(): Promise<void> }> {
  const s = createServer((_q, r) => { r.writeHead(402, { "content-type": "application/json" }); r.end("{}"); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const origin = `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
  return { url: `${origin}/paid`, origin, close: () => new Promise((ok) => s.close(() => ok())) };
}
async function freeSetup(rows: (origin: string) => unknown[]) {
  globalThis.fetch = clientFetch;  // these tests run the handler in-process with no guard, so the run reaches the target
  clearFreeRunCache();
  const tg = await target402();
  const rec = await serveJson(() => ({ rows: rows(tg.origin) }));
  recordUrl = rec.url;
  const d = await startDouble(0);
  await loadPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: SOLANA_DEVNET })));
  const mcp = await hosted();
  return { tg, rec, d, mcp, base: baseOf(mcp), close: async () => {
    setPaidTier(null); clearFreeRunCache(); recordUrl = "http://127.0.0.1:9/rows.json";
    await tg.close(); await rec.close(); await d.close(); } };
}
const callTool = (mcp: string, args: unknown, meta?: unknown) =>
  rpc(mcp, "tools/call", { name: PAID_TOOL, arguments: args, ...(meta ? { _meta: meta } : {}) });

test("a project inside its free-run window runs free", async () => {
  const f = await freeSetup((o) => [{ slug: "inside", site: o, program_start: day(-30), program_end: day(150) }]);
  try {
    const http = await clientFetch(`${f.base}/full-run?url=${encodeURIComponent(f.tg.url)}`);
    assert.equal(http.status, 200, "no payment asked inside the window");
    assert.equal(http.headers.get("x402-conformance-free-run"), "inside");
    const report: any = await http.json();
    assert.equal(report.target, f.tg.url);
    assert.ok(report.results.some((r: any) => /^P1 /.test(r.check)), "a real run: P1 was graded on the target");
    const mcp = await callTool(f.mcp, { url: f.tg.url });
    assert.notEqual(mcp.result.isError, true, JSON.stringify(mcp));
    assert.equal(mcp.result._meta["x402-conformance/free-run"], "inside");
    assert.match(mcp.result.content[0].text, /"target":/);
    assert.deepEqual(f.d.calls.filter((c: any) => c.path === "/verify" || c.path === "/settle"), [],
      "nothing was verified or settled");
    // the window's last day is still inside; a row with no start but an end today is inside
    assert.equal(await freeRunProject(f.tg.url, f.rec.url), "inside");
  } finally { await f.close(); }
});

test("outside the free-run window the x402 gate applies", async () => {
  const f = await freeSetup((o) => [
    { slug: "ended", site: o, program_start: day(-200), program_end: day(-1) },
    { slug: "not-yet", testnet_endpoint: `${o}/paid`, program_start: day(1), program_end: day(180) },
    { slug: "other", site: "https://another-project.invalid", program_start: day(-1), program_end: day(100) },
  ]);
  try {
    const http = await clientFetch(`${f.base}/full-run?url=${encodeURIComponent(f.tg.url)}`);
    assert.equal(http.status, 402);
    assert.ok(http.headers.get("payment-required"));
    const mcp = await callTool(f.mcp, { url: f.tg.url });
    assert.equal(mcp.result.isError, true);
    assert.ok(mcp.result.structuredContent?.accepts?.length, "the payment-required result, as X1 expects");
    const [x1] = await checkMcpPaymentRequired({ url: f.mcp, tool: PAID_TOOL, arguments: { url: f.tg.url } },
      { initialize: true, fetch: clientFetch });
    assert.equal(x1.pass, true, JSON.stringify(x1));
  } finally { await f.close(); }
});

test("the http full run reports via http and the mcp tool via mcp", async () => {
  const f = await freeSetup((o) => [{ slug: "inside", site: o, program_start: day(-30), program_end: day(150) }]);
  try {
    const http = await clientFetch(`${f.base}/full-run?url=${encodeURIComponent(f.tg.url)}`);
    assert.equal(http.status, 200);
    assert.equal(((await http.json()) as any).via, "http", "GET /full-run is the HTTP transport");
    const mcp = await callTool(f.mcp, { url: f.tg.url });
    const text: string = mcp.result.content[0].text;
    const report = JSON.parse(text.slice(text.indexOf('{\n "schema"')));
    assert.equal(report.via, "mcp", "the MCP tool is the MCP transport");
  } finally { await f.close(); }
});

test("the free-run window comes only from the published record", async () => {
  const f = await freeSetup(() => []);
  try {
    // nothing the caller sends makes a run free
    const claims = await clientFetch(`${f.base}/full-run?url=${encodeURIComponent(f.tg.url)}&free=1&program_end=2099-01-01`,
      { headers: { "x402-conformance-free-run": "inside", "x-free-run": "1" } });
    assert.equal(claims.status, 402);
    const mcp = await callTool(f.mcp, { url: f.tg.url, program_end: "2099-01-01" }, { "x402-conformance/free-run": "inside" });
    assert.equal(mcp.result.isError, true);
    // the record decides, and only for the target's own origin; malformed dates free nothing; no record frees nothing
    const rows = [{ slug: "a", site: f.tg.origin, program_end: "2099-13-45" }, { slug: "b", site: f.tg.origin, program_end: day(10), program_start: "soon" }];
    const rec = await serveJson(() => rows);
    try {
      clearFreeRunCache();
      assert.equal(await freeRunProject(f.tg.url, rec.url), null);
      clearFreeRunCache();
      assert.equal(await freeRunProject("https://another-project.invalid/paid", rec.url), null);
    } finally { await rec.close(); }
    clearFreeRunCache();
    assert.equal(await freeRunProject(f.tg.url, "http://127.0.0.1:9/rows.json"), null);
  } finally { await f.close(); }
});
