// The MCP seller mode: one unpaid tools/call of a paid tool on a server you may test, X1 on the tool result and P3, P4,
// P5 and P7 on the PaymentRequired in it, paced and logged, nothing paid. Against the paid-tool example on loopback.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { startDouble } from "../src/double.js";
import { checkMcpOffer, checkMcpSeller } from "../src/mcp-seller.js";
import { X2_WAIT_MS } from "../src/mcp-transport.js";
import { createPacedFetch } from "../src/pace.js";
import { BASE_SEPOLIA, DEVNET, PAID_TOOL, startMcpServer, type McpFault } from "../example/mcp-server.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;
const ids = (rs: { check: string }[]) => rs.map((r) => r.check.split(" ")[0]);

async function seller(fault: McpFault, network: string, sessionless = false, initialize = true) {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, fault, network, 0, { sessionless });
  const f = createPacedFetch({ minIntervalMs: 0, log: () => {} });
  try {
    const rs = await checkMcpSeller({ url: s.url, tool: PAID_TOOL }, { fetch: f as typeof fetch, initialize });
    return { rs, sent: f.requests.length, settles: double.calls.filter((c) => c.path === "/settle").length,
      executed: s.executed };
  } finally { await s.close(); await double.close(); }
}

for (const [name, net] of NETS) {
  test(`MCP seller control: X1 and the offer checks pass after initialize, in 3 requests, nothing paid, ${name}`, async () => {
    const { rs, sent, settles, executed } = await seller("", net);
    assert.deepEqual(ids(rs), ["X1", "P3", "P4", "P5", "P7"]);
    assert.ok(rs.every((r) => r.pass), JSON.stringify(rs));
    assert.equal(sent, 3);
    assert.equal(settles, 0);
    assert.equal(executed, 0);
  });

  test(`MCP seller --no-initialize: a server that needs no session is graded in 1 request, ${name}`, async () => {
    const { rs, sent } = await seller("", net, true, false);
    assert.ok(rs.every((r) => r.pass), JSON.stringify(rs));
    assert.equal(sent, 1);
    assert.equal((rs[0].detail as any).initialized, false);
  });

  test(`MCP seller catches text_only: X1 fails and the offer in content[0].text is still graded, ${name}`, async () => {
    const { rs } = await seller("text_only", net);
    assert.equal(rs[0].pass, false);
    assert.match(String((rs[0].detail as any).error), /structuredContent is missing/);
    assert.deepEqual(ids(rs).slice(1), ["P3", "P4", "P5", "P7"]);
  });

  test(`MCP seller catches rpc_error: X1 fails and there is no offer to grade, ${name}`, async () => {
    const { rs } = await seller("rpc_error", net);
    assert.deepEqual(ids(rs), ["X1"]);
    assert.equal(rs[0].pass, false);
  });
}

test("MCP seller offer checks: a missing payTo fails P4 and an EVM offer without name and version fails P5", () => {
  const ok = { x402Version: 2, resource: { url: "mcp://tool/forecast" }, accepts: [{ scheme: "exact",
    network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "1000",
    payTo: "0x0000000000000000000000000000000000000001", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };
  assert.ok(checkMcpOffer(ok).every((r) => r.pass));
  const bad = structuredClone(ok) as any;
  delete bad.accepts[0].payTo;
  delete bad.accepts[0].extra;
  const rs = checkMcpOffer(bad);
  assert.equal(rs.find((r) => r.check.startsWith("P4"))!.pass, false);
  assert.equal(rs.find((r) => r.check.startsWith("P5"))!.pass, false);
  assert.equal((rs[0].detail as any).transport, "mcp");
});

const cli = new URL("../src/cli.js", import.meta.url).pathname;
const run = (...args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => {
  const p = spawn(process.execPath, [cli, ...args]);
  let out = "", err = "";
  p.stdout.on("data", (d) => { out += d; });
  p.stderr.on("data", (d) => { err += d; });
  p.on("exit", (code) => ok({ code: code ?? 2, out, err }));
});

test("MCP seller CLI: a run with --paid says mode mcp-paid, and an unpaid run of the same tool says mcp-unpaid", async () => {
  // The tool asks its payment service when it starts, so a double is up for that; the command's own double then takes the port.
  const first = await startDouble(0);
  const port = new URL(first.url).port;
  const s = await startMcpServer(first.url, "", BASE_SEPOLIA);
  await first.close();
  try {
    const paid = await run("mcp", "--url", s.url, "--tool", PAID_TOOL, "--arguments", "{}", "--paid", "--port", port);
    const doc = JSON.parse(paid.out);
    assert.equal(doc.mode, "mcp-paid", paid.out.slice(0, 600) + paid.err.slice(-600));
    const x2 = doc.checks.find((c: any) => c.check.startsWith("X2"));
    assert.equal(x2?.status, "pass", JSON.stringify(x2).slice(0, 600));   // payments were made: the mode says what the run did
    const unpaid = await run("mcp", "--url", s.url, "--tool", PAID_TOOL, "--arguments", "{}");
    const plain = JSON.parse(unpaid.out);
    assert.equal(plain.mode, "mcp-unpaid", unpaid.out.slice(0, 400) + unpaid.err.slice(-400));
    assert.equal(plain.checks.some((c: any) => c.check.startsWith("X2")), false);
    // what the report says it did not test is a paid tool's own: no page checks, and "nothing was paid" where nothing was
    assert.equal(doc.not_tested.some((t: string) => /nothing was paid|\bP\d/.test(t)), false, JSON.stringify(doc.not_tested));
    assert.match(doc.not_tested.join(" "), /paid with test payments through the suite's stand-in alone/);
    assert.match(plain.not_tested.join(" "), /X2.*nothing was paid\. On your own machine --paid tries it/);
    assert.equal(doc.kind, "mcp-tool", "a paid tool's run has a kind of its own (XC-470)");
  } finally { await s.close(); }
});

test("MCP seller CLI: with no --timeout a paid run grades a tool that waits fifteen seconds for its payment service", async () => {
  // Our own paid tool waits 15 s for its payment service (ts/mcp/src/charge.ts): the example is given that wait here. X2's own
  // wait is five seconds longer, so the tool's error for a settlement that never answers is SEEN: graded, not "unsupported".
  const charge = readFileSync(new URL("../../mcp/src/charge.ts", import.meta.url), "utf8");
  const own = Number(/export const FACILITATOR_TIMEOUT_MS = ([\d_]+);/.exec(charge)?.[1].replaceAll("_", ""));
  assert.equal(own, 15_000, "our paid tool's wait for its payment service is no longer the one this test plays");
  const first = await startDouble(0);
  const port = new URL(first.url).port;
  const s = await startMcpServer(first.url, "", BASE_SEPOLIA, 0, { facilitatorTimeoutMs: own });
  await first.close();
  try {
    const paid = await run("mcp", "--url", s.url, "--tool", PAID_TOOL, "--arguments", "{}", "--paid", "--port", port);
    const x2 = JSON.parse(paid.out).checks.find((c: any) => c.check.startsWith("X2"));
    assert.equal(x2?.status, "pass", JSON.stringify(x2).slice(0, 900) + paid.err.slice(-400));
    assert.deepEqual([x2.detail.cases.settle_timeout.served, x2.detail.cases.settle_timeout.timed_out], [false, false]);
  } finally { await s.close(); }
  assert.equal(X2_WAIT_MS, own + 5_000, "the margin that the comment in mcp-transport.ts names");
});

test("MCP seller CLI: x402conf-svm mcp logs each request, honours --no-initialize and --max-requests", async () => {
  const double = await startDouble(0);
  const s = await startMcpServer(double.url, "", BASE_SEPOLIA, 0, { sessionless: true });
  try {
    const one = await run("mcp", "--url", s.url, "--tool", PAID_TOOL, "--no-initialize", "--arguments", "{}",
      "--max-requests", "1");
    assert.equal(one.code, 0, one.out + one.err);
    const doc = JSON.parse(one.out);
    assert.equal(doc.pacing.sent, 1);
    assert.equal(doc.mode, "mcp-unpaid");
    assert.deepEqual(doc.checks.map((c: any) => c.check.split(" ")[0]), ["X1", "P3", "P4", "P5", "P7"]);
    assert.match(one.err, /x402conf-svm: request 1 of at most 1 .*POST /);
    const capped = await run("mcp", "--url", s.url, "--tool", PAID_TOOL, "--max-requests", "1");
    const d2 = JSON.parse(capped.out);
    assert.equal(d2.pacing.sent, 1);
    assert.match(d2.skipped[0], /--max-requests 1 reached/);
  } finally { await s.close(); await double.close(); }
});

test("MCP seller CLI: usage errors exit 2", async () => {
  assert.equal((await run("mcp", "--url", "http://127.0.0.1:9/mcp")).code, 2);
  assert.equal((await run("mcp", "--url", "http://127.0.0.1:9/mcp", "--tool", "t", "--arguments", "[1]")).code, 2);
  assert.equal((await run("live", "--url", "http://127.0.0.1:9/x", "--tool", "t")).code, 2);
  assert.equal((await run("mcp", "--url", "http://127.0.0.1:9/mcp", "--tool", "t", "--share")).code, 2);
});
