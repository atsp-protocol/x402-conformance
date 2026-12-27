// X4: a paid tool's own amount, payTo, asset and network hold, whatever the buyer writes into `accepted`. On loopback, behind the double.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { MCP_FAULTS, PAID_TOOL, startMcpServer, type McpFault } from "../example/mcp-server.js";
import { startDouble } from "../src/double.js";
import { probeAfterSale } from "../src/after-sale.js";
import { startAfterSaleServer } from "../example/after-sale-server.js";
import { probeMcpOwnTerms, probeOwnTerms, X4 } from "../src/own-terms.js";
import "./test-pay-to.js";
import { behind } from "../src/upstream.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", NETS = [EVM, SVM] as const;
const read = (rs: any[]) => { assert.equal(rs.length, 1); return { ...rs[0], said: JSON.stringify(rs[0], null, 1) }; };
async function tool(fault: McpFault, network: string, more: Record<string, unknown> = {}, name = PAID_TOOL) {
  const d = await startDouble(0), s = await startMcpServer(d.url, fault, network);
  try { return read(await probeMcpOwnTerms({ url: s.url, tool: name }, d, { network, timeoutMs: 5_000, ...more })); } finally { await s.close(); await d.close(); }
}

test("X4 control: a paid tool that holds a payment against its own offer passes", async () => {
  for (const network of NETS) {
    const r = await tool("", network);
    assert.deepEqual([r.check, r.status, r.severity], [X4, "pass", "warning"], r.said);
    assert.deepEqual(Object.keys(r.detail.cases), ["amount", "one_unit_less", "payTo", "asset", "network", "no_accepted"], r.said);
    for (const c of Object.values(r.detail.cases) as any[]) assert.deepEqual([c.served, c.settled, c.calls.includes("/settle")], [false, 0, false], r.said);
  }
});
test("X4 catches a paid tool that holds the payment against the amount it claims itself", async () => {
  for (const network of NETS) {
    const r = await tool("buyers_price", network);
    assert.deepEqual([r.status, r.severity], ["fail", "warning"], r.said);
    assert.match(r.detail.error, /buyer's word for: amount\./);
    assert.deepEqual([r.detail.cases.amount.served, r.detail.cases.amount.asked_with.amount], [true, "1"], r.said);
    assert.equal(r.detail.cases.one_unit_less.asked_with.amount, "9999", r.said);
    assert.equal(r.detail.cases.payTo.served, false, r.said);
  }
});
test("X4 catches a paid tool that asks with the buyer's terms, and one that serves without asking", async () => {
  for (const network of NETS) for (const fault of ["buyers_terms", "serves_unasked"] as const) {
    const r = await tool(fault, network);
    assert.equal(r.status, "fail", r.said);
    // a tool on the SDK has no scheme registered for a network that isn't its own, so it asks nobody with that one
    assert.match(r.detail.error, fault === "buyers_terms" ? /buyer's word for: amount, payTo, asset\./ : /buyer's word for: amount, payTo, asset, network\./, fault);
  }
});
test("X4 says nothing of a tool with another fault", async () => {
  const mine = ["buyers_price", "buyers_terms", "serves_unasked"];
  for (const fault of MCP_FAULTS.filter((f) => !mine.includes(f))) {
    const r = await tool(fault, EVM);
    assert.notEqual(r.status, "fail", `${fault}: ${r.said}`);
  }
});
test("X4 is not graded on a tool that is free, unknown, or takes its proof in its arguments", async () => {
  for (const name of ["echo", "nobody"]) {
    const r = await tool("", EVM, {}, name);
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /did not answer a payment-required tool result/);
  }
  const d = await startDouble(0), seen: string[] = [];
  const s = http.createServer(async (rq, rs) => {   // its own proof, as an argument: {"_payment": {"signature", "amount"}}
    let raw = ""; try { for await (const c of rq) raw += c; } catch { return; }
    const m = JSON.parse(raw); seen.push(m.method);
    if (m.id === undefined) { rs.writeHead(202); return void rs.end(); }
    rs.writeHead(200, { "content-type": "application/json" });
    rs.end(JSON.stringify({ jsonrpc: "2.0", id: m.id, result: m.method === "initialize" ? { protocolVersion: "2025-06-18", capabilities: {}, serverInfo: { name: "x", version: "1" } }
      : { isError: true, content: [{ type: "text", text: "pay 0.01 USDC and pass _payment" }] } }));
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  try {
    const r = read(await probeMcpOwnTerms({ url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/mcp`, tool: "x" }, d, { timeoutMs: 3_000 }));
    assert.equal(r.status, "unsupported", r.said);
    assert.equal(seen.filter((x) => x === "tools/call").length, 1, "it was asked once, and nothing was paid");
  } finally { s.closeAllConnections(); s.close(); await d.close(); }
});
test("X4 sends nothing to a tool off loopback without the operator's permission", async () => {
  const d = await startDouble(0); let sent = 0;
  try {
    const r = read(await probeMcpOwnTerms({ url: "https://tool.example/mcp", tool: "x" }, d, { fetch: (async () => { sent++; throw new Error("sent"); }) as any }));
    assert.deepEqual([r.status, sent], ["unsupported", 0], r.said);
  } finally { await d.close(); }
});

/** A front that lets the first `pass` payments through to `to` and gives a later one no answer: it stays silent, cuts the connection, or dies. */
async function mute(to: string, pass: number, paid: (h: http.IncomingHttpHeaders, body: string) => boolean, how: "silent" | "cuts" | "dies" = "silent") {
  let n = 0;
  const s = http.createServer(async (rq, rs) => {
    let raw = ""; try { for await (const c of rq) raw += c; } catch { return; }
    if (paid(rq.headers, raw) && ++n > pass) {
      if (how === "dies") { s.close(); s.closeAllConnections(); }
      if (how !== "silent") rq.socket.destroy();
      return;
    }
    const { host: _h, connection: _c, "content-length": _l, ...headers } = rq.headers;
    const r = await fetch(behind(rq.url, to), { method: rq.method, headers: headers as any, ...(raw ? { body: raw } : {}) });
    const body = Buffer.from(await r.arrayBuffer()), h = Object.fromEntries([...r.headers].filter(([k]) => !["content-length", "content-encoding", "transfer-encoding", "connection"].includes(k)));
    rs.writeHead(r.status, h); rs.end(body);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(s.address() as AddressInfo).port}`, close: () => { s.closeAllConnections(); s.close(); } };
}
test("X4 and R37: a payment on foreign terms that gets no answer is no refusal, so nothing is passed", async () => {
  const d = await startDouble(0), s = await startMcpServer(d.url, "", EVM), f = await mute(s.url, 1, (_h, b) => b.includes("x402/payment"));
  try {
    const r = read(await probeMcpOwnTerms({ url: `${f.base}/mcp`, tool: PAID_TOOL }, d, { network: EVM, timeoutMs: 400 }));
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /no answer came to: amount, one_unit_less, payTo, asset, network, no_accepted/);
  } finally { f.close(); await s.close(); await d.close(); }
  const { startOwnTermsServer } = await import("../example/own-terms-server.js");
  const d2 = await startDouble(0), s2 = await startOwnTermsServer(d2.url, "control", EVM), f2 = await mute(s2.url, 1, (h) => !!h["payment-signature"]);
  try {
    const r = read(await probeOwnTerms(f2.base + new URL(s2.url).pathname, d2, { network: EVM, timeoutMs: 400 }));
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /no answer came to:/);
  } finally { f2.close(); await s2.close(); await d2.close(); }
});
test("X4, R37, R44 and R45: a server that cuts the connection or dies on such a payment has refused nothing", async () => {
  const { startOwnTermsServer } = await import("../example/own-terms-server.js");
  for (const how of ["cuts", "dies"] as const) {
    const d = await startDouble(0), http402 = (h: http.IncomingHttpHeaders) => !!h["payment-signature"];
    const tool = await startMcpServer(d.url, "", EVM), own = await startOwnTermsServer(d.url, "control", EVM), sale = await startAfterSaleServer(d.url);
    const fronts = [await mute(tool.url, 1, (_h, b) => b.includes("x402/payment"), how), await mute(own.url, 1, http402, how), await mute(sale.url, 1, http402, how)];
    const opts = { network: EVM, timeoutMs: 3_000 };
    try {
      const rs = [...await probeMcpOwnTerms({ url: `${fronts[0].base}/mcp`, tool: PAID_TOOL }, d, opts), ...await probeOwnTerms(fronts[1].base + new URL(own.url).pathname, d, opts),
        ...await probeAfterSale(fronts[2].base + new URL(sale.url).pathname, d, opts)];
      assert.deepEqual(rs.map((r) => [r.check.split(" ")[0], r.status]), ["X4", "R37", "R44", "R45"].map((i) => [i, "unsupported"]), `${how}: ${JSON.stringify(rs, null, 1)}`);
    } finally { for (const f of fronts) f.close(); await tool.close(); await own.close(); await sale.close(); await d.close(); }
  }
});
