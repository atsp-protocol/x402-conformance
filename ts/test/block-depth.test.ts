// R51: a shop that reads the chain itself, and the number of blocks its seller says it waits for. On loopback, over the stand-in for a node.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { startChainServer, type ChainFault } from "../example/chain-server.js";
import { findTransferOn } from "../example/find-transfer.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startExample } from "../example/server.js";
import { startChainDouble } from "../src/chain-double.js";
import { startDouble } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";
import * as suite from "../src/index.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", FORM = "X-PAYMENT-TX: {tx}";
type Started = { url: string; close(): Promise<void>; executed?: () => number };
type Start = (service: string, node: string) => Promise<Started>;
async function r51(start: Start, blocks: number | undefined, more: object = {}) {
  const f = (suite as any).probeBlockDepth;
  assert.equal(typeof f, "function", "the library has the check");
  const d = await startDouble(0), chain = await startChainDouble(), s = await start(d.url, chain.url);
  try {
    const rs: any[] = await f(s.url, d, chain, { blocks, timeoutMs: 5_000, ...more });
    assert.deepEqual(rs.map((r) => [r.check.split(" ")[0], r.severity]), [["R51", "warning"]]);
    assert.deepEqual([d.mode, d.onSettled, d.faultHook, d.refusesSettled, (chain as any).finalAfter], ["reference", undefined, undefined, undefined, 0], "the stand-ins are left as they were found");
    return { ...rs[0], calls: d.calls.length, said: JSON.stringify(rs[0], null, 1) };
  } finally { await s.close(); await d.close(); await chain.close(); }
}
const shop = (kind: ChainFault): Start => (f, n) => startChainServer(f, kind, 0, n);
const way = (r: any, name: RegExp) => r.detail.ways.find((w: any) => name.test(w.way));

test("R51 control: a shop that waits for its number of blocks serves at that number and not before, in both ways in", async () => {
  const r = await r51(shop("waits_six"), 6, { proof: FORM });
  assert.equal(r.status, "pass", r.said);
  for (const name of [/whose \/settle got no answer/, /handed in/]) {
    const w = way(r, name);
    assert.deepEqual([w.at_the_number, w.before_it >= 400, w.later], [200, true, 200], r.said);
  }
  for (const n of [2, 6, 40]) assert.equal((await r51((f, node) => startHardenedServer(f, EVM, 0, findTransferOn(node, 84532, n)), n)).status, "pass", `the hardened example, ${n} blocks`);
});
test("R51 catches a shop that serves a transfer one block before the number its seller says", async () => {
  const r = await r51(shop("waits_five"), 6, { proof: FORM });
  assert.deepEqual([r.status, r.detail.waits_for], ["fail", 6], r.said);
  assert.match(r.detail.error, /served a transfer before 6 blocks: .*got no answer.*handed in/s);
});
test("R51 catches a shop that serves as soon as the transfer stands in a block", async () => {
  for (const [start, more] of [[shop(""), { proof: FORM }], [shop(""), {}], [(f: string, n: string) => startHardenedServer(f, EVM, 0, findTransferOn(n, 84532)), {}]] as [Start, object][]) {
    const r = await r51(start, 6, more);
    assert.equal(r.status, "fail", r.said);
  }
});
test("R51 is not graded without the number or without a node, and nothing is sent", async () => {
  const none = await r51(shop(""), undefined);
  assert.deepEqual([none.status, none.calls], ["unsupported", 0], none.said);
  assert.match(none.detail.reason, /--waits-for-blocks N/);
  const d = await startDouble(0), s = await startChainServer(d.url, "");
  try {
    const [r] = await (suite as any).probeBlockDepth(s.url, d, undefined, { blocks: 6 });
    assert.deepEqual([r.status, d.calls.length], ["unsupported", 0]);
    assert.match(r.detail.reason, /--chain-env NAME/);
  } finally { await s.close(); await d.close(); }
});
test("R51 is not graded where the shop never reads the transfer, or does not serve it at the number either", async () => {
  for (const start of [(f: string) => startHardenedServer(f, EVM), (f: string) => startExample(f, "", 0, EVM)] as Start[]) {
    const r = await r51(start, 6);
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /read no transfer/);
  }
  const late = await r51(shop("waits_six"), 3, { proof: FORM });
  assert.equal(late.status, "unsupported", late.said);
  assert.match(late.detail.reason, /was not served at 3 blocks/);
});

const TOKEN = "0x036CbD53842c5426634e7929541eC2318f3dCF7e", PAYEE = "0x789Df09f16803E86c01b6DF944eDB852504a1510";
const rpc = async (node: string, method: string, ...params: unknown[]) => (await (await fetch(node, { method: "POST", body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) })).json() as any).result;
/** Another server in front of a shop: `answers` may give its own status for the nth paid request, or leave it to the shop; it is asked before the shop is (given: 0) and after. */
const front = (shop: Start, answers: (paid: number, given: number) => number | null): Start => async (f, n) => {
  const inner = await shop(f, n);
  let paid = 0;
  const s = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined;
    if (h) paid++;
    const early = h ? answers(paid, 0) : null;
    if (early !== null) return void rs.writeHead(early).end("{}");
    const got = await fetch(inner.url, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {}), text = await got.text(), own = h ? answers(paid, got.status) : null;
    if (own !== null) return void rs.writeHead(own).end("{}");
    rs.writeHead(got.status, Object.fromEntries([...got.headers].filter(([k]) => k !== "content-length"))).end(text);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await inner.close(); } };
};
/** A shop that asks /settle, and after its yes reads the transaction on the chain itself; `deep` says whether that is enough. While it is not: 202, or the request waits. */
const reads = (deep: (node: string, tx: string) => Promise<boolean>, how: "202" | "waits" = "202"): Start => async (service, node) => {
  const offer = { scheme: "exact", network: EVM, amount: "2500", asset: TOKEN, payTo: PAYEE, maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
  const known = new Map<string, string>(), served = new Set<string>();
  const s = http.createServer(async (rq, rs) => {
    const say = (code: number, body: unknown, more = {}) => { rs.writeHead(code, { "content-type": "application/json", ...more }); rs.end(JSON.stringify(body)); };
    const h = rq.headers["payment-signature"] as string | undefined;
    if (!h) return say(402, {}, { "payment-required": Buffer.from(JSON.stringify({ x402Version: 2, resource: { url: "http://127.0.0.1/" }, accepts: [offer] })).toString("base64") });
    const paymentPayload = JSON.parse(Buffer.from(h, "base64").toString()), nonce = paymentPayload.payload.authorization.nonce;
    if (served.has(nonce)) return say(409, {});
    if (!known.has(nonce)) {
      const r: any = await fetch(`${service}/settle`, { method: "POST", body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: offer }) }).then((x) => x.json()).catch(() => null);
      if (r?.success !== true) return say(409, {});
      known.set(nonce, r.transaction);
    }
    while (!(await deep(node, known.get(nonce)!))) {
      if (how === "202") return say(202, { status: "pending" });
      await new Promise((ok) => setTimeout(ok, 100));
    }
    served.add(nonce);
    return say(200, { report: `gold, copy ${served.size}` });
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/`, close: () => new Promise((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
};
const confirmations = (n: number) => async (node: string, tx: string) => {
  const r = await rpc(node, "eth_getTransactionReceipt", tx);
  return !!r && Number(await rpc(node, "eth_blockNumber")) - Number(r.blockNumber) + 1 >= n;
};
test("R51: a shop that reads the chain after the payment service's yes is asked there too, whether it says 202 meanwhile or lets the buyer wait", async () => {
  for (const how of ["202", "waits"] as const) {
    const r = await r51(reads(confirmations(6), how), 6);
    assert.equal(r.status, "pass", r.said);
    assert.equal(way(r, /said yes/).later, 200, r.said);
  }
  const early = await r51(reads(confirmations(1)), 6);
  assert.equal(early.status, "fail", early.said);
  assert.match(early.detail.error, /said yes/);
});
test("R51: an error is no refusal: a shop that says 'not yet' with a 503 or a 425 and serves later passes, one that stumbles once is asked again, and one that never serves it is not graded", async () => {
  for (const code of [503, 425]) {
    const r = await r51(front(reads(confirmations(6)), (_n, given) => (given === 202 ? code : null)), 6);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual([way(r, /said yes/).before_it, way(r, /said yes/).later], [code, 200], r.said);
  }
  // the first paid request is the control; the second is the young one, and only its first answer is an error: the shop serves at once when it is asked again
  const stumbles = await r51(front(reads(confirmations(1)), (n) => (n === 2 ? 503 : null)), 6);
  assert.equal(stumbles.status, "fail", stumbles.said);
  const never = await r51(front(reads(confirmations(6)), (n) => (n > 1 ? 503 : null)), 6);
  assert.equal(never.status, "unsupported", never.said);
  assert.match(never.detail.reason, /HTTP 503, which is no refusal/);
});
test("R51 control: both ways of counting pass, with the transfer's own block as the first or not, and so do a node's own word final and the token's state at an older block", async () => {
  const onTop = async (node: string, tx: string) => { const r = await rpc(node, "eth_getTransactionReceipt", tx); return Number(await rpc(node, "eth_blockNumber")) - Number(r.blockNumber) >= 6; };
  const final = async (node: string, tx: string) => { const r = await rpc(node, "eth_getTransactionReceipt", tx), b = await rpc(node, "eth_getBlockByNumber", "finalized", false); return Number(b.number) >= Number(r.blockNumber); };
  /** Asks no block of the transfer: only whether its nonce was used already in the state five blocks back. */
  const older = async (node: string, tx: string) => {
    const r = await rpc(node, "eth_getTransactionReceipt", tx), used = r.logs[0], at = Number(await rpc(node, "eth_blockNumber")) - 5;
    return Number(await rpc(node, "eth_call", { to: TOKEN, data: `0xe94a0102${used.topics[1].slice(2)}${used.topics[2].slice(2)}` }, `0x${at.toString(16)}`)) === 1;
  };
  for (const deep of [onTop, final, older]) assert.equal((await r51(reads(deep), 6)).status, "pass");
});
test("a shop that reads the chain after a yes finds a settled payment there, once the stand-in writes them down", async () => {
  for (const writes of [true, false]) {
    const d = await startDouble(0), chain = await startChainDouble(), s = await reads(confirmations(6))(d.url, chain.url);
    try {
      if (writes) (d as any).onPaid = (suite as any).writesPayments(chain, 6);
      const required: any = decodePaymentRequiredHeader((await fetch(s.url)).headers.get("payment-required")!), accepted = required.accepts[0];
      const got = await fetch(s.url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) }) } });
      assert.deepEqual([got.status, d.successes.length], [writes ? 200 : 202, 1]);
    } finally { await s.close(); await d.close(); await chain.close(); }
  }
});
test("the stand-in for a node: how many blocks lie on a transfer, its final block, and the token's state at a block", async () => {
  const c = await startChainDouble() as any;
  try {
    const a = { from: `0x${"11".repeat(20)}`, nonce: `0x${"22".repeat(32)}`, value: "5" }, name = `0x${"33".repeat(32)}`;
    const state = (tag: string) => rpc(c.url, "eth_call", { to: TOKEN, data: `0xe94a0102${a.from.slice(2).padStart(64, "0")}${a.nonce.slice(2)}` }, tag).then(Number);
    assert.equal(c.useNonce(TOKEN, a, PAYEE, { onTop: 4, name }), name);
    const at = Number((await rpc(c.url, "eth_getTransactionReceipt", name)).blockNumber), head = Number(await rpc(c.url, "eth_blockNumber"));
    assert.equal(head - at, 4);
    assert.deepEqual(c.shown, [name], "it notes which transfer it has shown");
    assert.deepEqual([await state("latest"), await state(`0x${(at - 1).toString(16)}`)], [1, 0]);
    c.finalAfter = 6;
    assert.equal(Number((await rpc(c.url, "eth_getBlockByNumber", "finalized", false)).number), head - 6);
    c.mine(2);
    assert.equal(Number(await rpc(c.url, "eth_blockNumber")), head + 2);
    assert.equal(Number((await rpc(c.url, "eth_getBlockByNumber", "finalized", false)).number), at);
  } finally { await c.close(); }
});

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");
async function command(kind: string, flags: string[]): Promise<{ code: number | null; err: string; doc: any; row: any }> {
  const [port, own] = await freePorts(2);
  const child = spawn(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", String(own), "--start", `node ${path.join(HERE, "start-example.js")} chain ${kind}`, ...flags],
    { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, PORT: String(port), RPC_URL: "" } });
  let out = "", err = "";
  child.stdout.on("data", (d) => { out += d; }); child.stderr.on("data", (d) => { err += d; });
  const code = await new Promise<number | null>((ok) => child.on("close", ok)), doc = out ? JSON.parse(out) : null;
  return { code, err, doc, row: doc?.results?.find((r: any) => r.check.startsWith("R51 ")) };
}
test("--waits-for-blocks is handed from the command line to R51, wants a whole number and goes with --chain-env", { timeout: 120_000 }, async () => {
  const good = await command("waits_six", ["--chain-env", "RPC_URL", "--proof-header", FORM, "--waits-for-blocks", "6"]);
  assert.equal(good.row?.status, "pass", good.err.slice(0, 400));
  const bad = await command("", ["--chain-env", "RPC_URL", "--waits-for-blocks", "6"]);
  assert.deepEqual([bad.row?.status, bad.code], ["fail", 0], "a warning fails no run");
  assert.ok(bad.doc.warnings.some((w: any) => w.check === "R51"));
  const without = await command("", ["--chain-env", "RPC_URL"]);
  assert.equal(without.row, undefined, "without the number there is no result");
  assert.match(without.doc.skipped.find((s: any) => s.id === "R51").needs, /^--waits-for-blocks N/);
  for (const [flags, why] of [[["--waits-for-blocks", "6"], /--waits-for-blocks goes with --chain-env/], [["--chain-env", "RPC_URL", "--waits-for-blocks", "1"], /whole number from 2 to 1000/],
    [["--chain-env", "RPC_URL", "--waits-for-blocks", "six"], /whole number from 2 to 1000/]] as const) {
    const r = await command("", [...flags]);
    assert.equal(r.code, 2, r.err.slice(-300)); assert.match(r.err, why); assert.equal(r.doc, null);
  }
});
