// R9's second question: several sound payments of one payer that arrive together, with money enough for one. On the small example server, sound and with
// the fault, and on the other sellers of this repository.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startAfterSaleServer } from "../example/after-sale-server.js";
import { startStockExpress } from "../example/express-server.js";
import { startFlowServer } from "../example/flow-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startStockHono } from "../example/hono-server.js";
import { startExample } from "../example/server.js";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import { probe } from "../src/probe.js";
import { NO_WORD, SHUT, shutShop, speechless } from "./shut-shop.js";
import "./test-pay-to.js";
import { behind as relayed } from "../src/upstream.js";

const NETS: Network[] = [BASE_SEPOLIA, DEVNET];
type Shop = { url: string; close(): unknown };
async function grade(start: (facilitator: string) => Promise<Shop>, network: Network) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const rs = await probe(s.url, double, { network, deadlineMs: 5_000 }), r9 = rs.find((r) => r.check.startsWith("R9 "))!;
    assert.deepEqual([double.balanceFor, double.verifyHold, double.mode], [undefined, undefined, "reference"], "the stand-in is as it was");
    return { r9, said: (r9.detail as any).one_balance, red: rs.filter((r) => r.status === "fail").map((r) => r.check.split(" ")[0]) };
  } finally { await s.close(); await double.close(); }
}
const good = (rows: any[]) => rows.filter((r) => r.status === 200).length;

test("R9 catches a server that serves a refused payment because another one of the same payer was settled", async () => {
  for (const network of NETS) {
    const { r9, said, red } = await grade((f) => startGapServer(f, "shares_a_yes", network), network);
    assert.deepEqual(red, ["R9"], `nothing else sees it: ${JSON.stringify(r9)}`);
    assert.deepEqual([good(said.one_after_the_other), good(said.together)], [3, 3]);
    assert.match((r9.detail as any).error, /3 payments of one payer came together and the money was enough for one: 2 got the content although their own \/settle was refused/);
  }
});

test("R9 control: with one balance for three payments the settled one alone is served, and one after the other all are", async () => {
  for (const network of NETS) for (const [name, start] of Object.entries({ gap: (f: string) => startGapServer(f, "", network), example: (f: string) => startExample(f, "", 0, network),
    express: (f: string) => startStockExpress(f, network), hono: (f: string) => startStockHono(f, network), hardened: (f: string) => startHardenedServer(f, network),
    kept: (f: string) => startAfterSaleServer(f, "", network) })) {
    const { r9, said } = await grade(start, network);
    assert.equal(r9.status, "pass", `${name} on ${network}: ${JSON.stringify(r9)}`);
    assert.deepEqual([said.one_after_the_other.filter((r: any) => r.settled).length, good(said.one_after_the_other)], [3, 3], name);
    assert.deepEqual([said.together.filter((r: any) => r.settled).length, said.together.filter((r: any) => r.settlement_refused).length, good(said.together)], [1, 2, 1], `${name}: ${JSON.stringify(said)}`);
    assert.equal(said.told, undefined);
  }
});

/** A front that refuses the one paid request that comes next after a sale, as a shop with a limit does. */
async function limited(behind: Shop): Promise<Shop> {
  let rest = false;
  const front = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined;
    if (h && rest) { rest = false; return void rs.writeHead(429, { "content-type": "application/json" }).end('{"error":"one at a time"}'); }
    const r = await fetch(relayed(rq.url, behind.url), { headers: h ? { "payment-signature": h } : {} }).catch(() => null);   // it was closed meanwhile
    if (!r) return void rq.socket.destroy();
    const headers = Object.fromEntries(r.headers);
    for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
    if (h && r.status === 200) rest = true;
    rs.writeHead(r.status, headers).end(await r.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, close: async () => { front.closeAllConnections(); front.close(); await behind.close(); } };
}
test("R9: a server that fails the first question is not asked the second, and one that refuses more payments of one payer is told so", async () => {
  const bad = await grade((f) => startExample(f, "serve_on_any_settle", 0, BASE_SEPOLIA), BASE_SEPOLIA);
  assert.deepEqual([bad.r9.status, bad.said], ["fail", undefined]);
  const once = await grade(async (f) => limited(await startGapServer(f, "", BASE_SEPOLIA)), BASE_SEPOLIA);
  assert.equal(once.r9.status, "pass", JSON.stringify(once.r9));
  assert.match(once.said.told, /were not all served and settled, so nothing was asked/);
});

/** A front that writes another flow into the offer, and takes it out of the payment again: a shop whose offer names that flow. */
async function naming(flow: string, behind: Shop): Promise<Shop> {
  const b64 = (x: unknown) => Buffer.from(JSON.stringify(x)).toString("base64"), read = (h: string) => JSON.parse(Buffer.from(h, "base64").toString());
  const front = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"] as string | undefined, payment = h ? read(h) : null;
    if (payment) delete payment.accepted.extra.paymentFlow;
    const r = await fetch(relayed(rq.url, behind.url), { headers: payment ? { "payment-signature": b64(payment) } : {} }).catch(() => null);   // it was closed meanwhile
    if (!r) return void rq.socket.destroy();
    const headers = Object.fromEntries(r.headers);
    for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
    if (headers["payment-required"]) {
      const required = read(headers["payment-required"]);
      for (const a of required.accepts) a.extra = { ...a.extra, paymentFlow: flow };
      headers["payment-required"] = b64(required);
    }
    rs.writeHead(r.status, headers).end(await r.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, close: async () => { front.closeAllConnections(); front.close(); await behind.close(); } };
}
test("R9: an offer that names the upfront or the escrow flow is not asked about payments that come together, and it is told why", async () => {
  for (const [flow, start] of [["upfront", async (f: string) => { const s = await startFlowServer(f, "", BASE_SEPOLIA); return { url: `${s.base}/upfront`, close: s.close }; }],
    ["escrow", async (f: string) => naming("escrow", await startGapServer(f, "", BASE_SEPOLIA))]] as [string, (f: string) => Promise<Shop>][]) {
    const { r9, said } = await grade(start, BASE_SEPOLIA);
    assert.equal(r9.status, "pass", `${flow}: ${JSON.stringify(r9)}`);
    assert.deepEqual(Object.keys(said), ["told"]);
    assert.match(said.told, new RegExp(`the offer names the flow ${flow}, .*nothing was asked`));
  }
});

test("R9: a shop that says nothing of itself passes nothing, and answers that are no word to the payments that come together are told", async () => {
  for (const status of SHUT) {
    const double = await startDouble(0), s = await shutShop(status);
    try {
      const rs = await probe(s.url, double, { network: BASE_SEPOLIA, deadlineMs: 300 }).catch(() => []);   // a shop that never answers ends the run
      assert.deepEqual(rs.filter((r) => r.pass), [], String(status));
    } finally { await s.close(); await double.close(); }
  }
  for (const status of NO_WORD) {
    const double = await startDouble(0), s = await speechless(await startGapServer(double.url, "", BASE_SEPOLIA), ({ payment }) => (payment && double.balanceFor !== undefined ? status : null));
    try {
      const r9 = (await probe(s.url, double, { network: BASE_SEPOLIA, deadlineMs: 1_500 })).find((r) => r.check.startsWith("R9 "))!, said = (r9.detail as any).one_balance;
      assert.deepEqual(said.together.map((r: any) => r.status), [status, status, status]);
      assert.match(said.told, /nothing is known of what the server does with one/);
    } finally { await s.close(); await double.close(); }
  }
});
