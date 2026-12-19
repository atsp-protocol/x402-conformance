// XC-281: the hosted paid tier. Testnets only, no key in the repository, the free tier unchanged, and the paid tool's
// own x402 answers pass the suite's X1 and X2, through the real hosted path (the handler, with the outbound guard on).
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { spawn } from "node:child_process";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { after, test } from "node:test";
import { checkMcpPaymentRequired, checkPaymentRequired, probe, probeMcpTransport, startDouble } from "x402-conformance-svm";
import { HOSTED_TOOLS, handler, installGuard, loadPaidTier, setPaidTier } from "../src/http.js";
import { BASE_SEPOLIA, PAID_NETWORKS, PAID_TOOL, SOLANA_DEVNET, createPaidTier, paidConfigFromEnv } from "../src/paid.js";

// Test inputs only: well-formed addresses that receive nothing; the operator sets the real ones at deploy.
const EVM_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C";
const SVM_TO = "11111111111111111111111111111112";
const env = (o: Record<string, string>) => ({ X402_PAID_FACILITATOR: "https://x402.org/facilitator",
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
  const d = await startDouble(0);
  try {
    setPaidTier(await createPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url }))!));
    const both = await rpc(url, "tools/list");
    assert.deepEqual(both.result.tools.map((t: any) => t.name).sort(), [...HOSTED_TOOLS.map((t) => t.name), PAID_TOOL].sort());
    // a free tool's definition and answer are the same with the paid tier on
    for (const t of free.result.tools) assert.deepEqual(both.result.tools.find((x: any) => x.name === t.name), t);
    const call = await rpc(url, "tools/call", { name: "x402_explain_check", arguments: { id: "P1" } });
    assert.notEqual(call.result.isError, true);
    assert.equal(call.result.structuredContent, undefined);
  } finally { setPaidTier(null); await d.close(); }
});

test("XC-281 self-check: the paid tool's own answers pass X1 and X2 through the hosted path, guard on", async () => {
  installGuard();
  const url = await hosted();
  for (const network of [SOLANA_DEVNET, BASE_SEPOLIA]) {
    const d = await startDouble(0);
    try {
      await loadPaidTier(paidConfigFromEnv(env({ X402_PAID_FACILITATOR: d.url, X402_PAID_NETWORKS: network })));
      // the run's target is refused by the guard (loopback): the run still answers, with the refusal in its report
      const target = { url, tool: PAID_TOOL, arguments: { url: "http://127.0.0.1:9/paid" } };
      const [x1] = await checkMcpPaymentRequired(target, { initialize: true, fetch: clientFetch });
      assert.equal(x1.pass, true, `${network} X1: ${JSON.stringify(x1)}`);
      const [x2] = await probeMcpTransport(target, d, { network, fetch: clientFetch });
      assert.equal(x2.pass, true, `${network} X2: ${JSON.stringify(x2, null, 1)}`);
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
  const child = spawn(process.execPath, [new URL("../src/http.js", import.meta.url).pathname],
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
      const route = `${h.base}/full-run?url=${encodeURIComponent("http://127.0.0.1:9/paid")}`;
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
