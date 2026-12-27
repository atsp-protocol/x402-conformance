// R50: a buyer who cuts a streamed answer after the first byte of the goods is charged all the same. On loopback, behind the double: the example shop that
// streams, with its builds, and servers by hand for what a server can say wrong of its own answer.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { payToFor } from "../example/pay-to.js";
import { HEAD, startStreamServer, type StreamFault } from "../example/stream-server.js";
import { startDouble } from "../src/double.js";
import { type LeavesEarlyOptions, probeLeavesEarly, R50 } from "../src/leaves-early.js";
import { warningsOf } from "../src/report.js";
import { freePort } from "./ports.js";
import { startSayingOneThing, THINGS } from "./says-one-thing.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", FROM = Buffer.byteLength(HEAD);
type Started = { url: string; close(): Promise<void> };
async function run(start: (double: string) => Promise<Started>, opts: LeavesEarlyOptions = {}) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const [r, ...more] = await probeLeavesEarly(s.url, double, { network: EVM, goodsFrom: FROM, timeoutMs: 4000, ...opts });
    assert.deepEqual([r.check, r.severity, more.length], [R50, "warning", 0]);
    return { r, d: r.detail as any, warnings: warningsOf([r]), settled: double.successes, calls: double.calls.length, said: JSON.stringify(r, null, 1) };
  } finally { await s.close(); await double.close(); }
}
const shop = (fault: StreamFault, network = EVM, opts: LeavesEarlyOptions = {}) => run((f) => startStreamServer(f, fault, network), { network, ...opts });

/** A server by hand: the paid answer is `answer`'s, and it settles before it, or when `settle` is called there. */
const byHand = (answer: (rs: http.ServerResponse, settle: () => Promise<unknown>) => unknown, first = false, flow?: string) => async (facilitator: string): Promise<Started> => {
  const service = new HTTPFacilitatorClient({ url: facilitator });
  const terms: any = { scheme: "exact", network: EVM, amount: "10000", maxTimeoutSeconds: 60, payTo: payToFor(EVM),
    asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2", ...(flow ? { paymentFlow: flow } : {}) } };
  const server = http.createServer(async (rq, rs) => {
    const h = rq.headers["payment-signature"];
    if (typeof h !== "string") {
      return void rs.writeHead(402, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/" }, accepts: [terms] } as any) }).end();
    }
    const settle = () => service.settle(decodePaymentSignatureHeader(h), terms).catch(() => null);
    if (first) await settle();
    await answer(rs, settle);
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/`, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
};

test("R50 catches a shop that asks /settle when its stream has ended", async () => {
  for (const network of [EVM, SVM]) {
    const got = await shop("settles_at_the_end", network);
    assert.equal(got.r.status, "fail", got.said);
    assert.match(got.d.error, /cut the connection and was never charged: \/settle was not asked/);
    assert.deepEqual([got.d.reads_to_the_end.settle_asked, got.d.reads_to_the_end.ended], [true, "whole"], got.said);
    assert.deepEqual([got.d.leaves_with_the_goods.settle_asked, got.d.leaves_with_the_goods.ended], [false, "left"], got.said);
    assert.ok(got.d.leaves_with_the_goods.bytes > FROM && got.d.leaves_with_the_goods.bytes < got.d.reads_to_the_end.bytes, got.said);
    assert.deepEqual(got.warnings.map((w) => w.check), ["R50"]);
  }
});
test("R50 control: a shop that settles before the goods, and one that settles when the buyer has gone, pass", async () => {
  for (const network of [EVM, SVM]) {
    const before = await shop("", network);
    assert.equal(before.r.status, "pass", before.said);
    assert.equal(before.d.leaves_with_the_goods.settled_before_the_goods, true);
    const after = await shop("settles_when_gone", network);
    assert.equal(after.r.status, "pass", after.said);
    assert.deepEqual([after.d.leaves_with_the_goods.settled_before_the_goods, after.d.leaves_with_the_goods.settle_asked], [false, true], after.said);
    assert.deepEqual([...before.warnings, ...after.warnings], []);
  }
});
test("R50 control: a buyer who reads to the end is charged once", async () => {
  for (const fault of ["", "settles_when_gone"] as const) {
    const got = await shop(fault);
    assert.deepEqual([got.settled.length, new Set(got.settled).size], [2, 2], `two purchases, one settlement for each: ${got.said}`);
  }
  assert.equal((await shop("settles_at_the_end")).settled.length, 1, "the one who read to the end, and not the one who left");
});
test("R50 is not applicable without the seller's word, and then nothing is sent", async () => {
  const got = await shop("settles_at_the_end", EVM, { goodsFrom: undefined });
  assert.equal(got.r.status, "not_applicable", got.said);
  assert.match(got.d.reason, /--goods-from N/);
  assert.deepEqual([got.calls, got.warnings], [0, []]);
});
test("R50 is not applicable where the offer's flow moves the money before the answer: upfront and escrow", async () => {
  for (const flow of ["upfront", "escrow"]) {
    const got = await run(byHand((rs) => rs.end("the goods"), true, flow), { goodsFrom: 0 });
    assert.equal(got.r.status, "not_applicable", got.said);
    assert.match(got.d.reason, /payment flow is upfront or escrow/);
    assert.deepEqual([got.calls, got.warnings], [0, []], "nothing was paid");
  }
  const ordinary = await run(byHand((rs) => rs.end("the goods"), true, "authorization"), { goodsFrom: 0 });
  assert.equal(ordinary.r.status, "pass", ordinary.said);
});
test("R50 never grades a stream that breaks off by itself, or one that ends before the goods", async () => {
  const broken = await shop("breaks_off");
  assert.equal(broken.r.status, "unsupported", broken.said);
  assert.match(broken.d.reason, /broke off by itself/);
  const short = await shop("settles_at_the_end", EVM, { goodsFrom: 100_000 });
  assert.equal(short.r.status, "unsupported", short.said);
  assert.match(short.d.reason, /ends before the byte that --goods-from names/);
});
test("R50: an answer that comes whole can't be left: it passes when it was settled first, and is not graded when it is settled later", async () => {
  const first = await run(byHand((rs) => rs.end("the goods"), true), { goodsFrom: 0 });
  assert.equal(first.r.status, "pass", first.said);
  const later = await run(byHand((rs, settle) => { rs.end("the goods"); setTimeout(settle, 100); }), { goodsFrom: 0 });
  assert.equal(later.r.status, "unsupported", later.said);
  assert.match(later.d.reason, /came whole before the buyer could leave/);
});
test("R50: a length, a header or a silence that is nonsense ends nothing and is no warning", async () => {
  const cases: [string, (rs: http.ServerResponse) => unknown][] = [
    ["a length that is too long", (rs) => { rs.writeHead(200, { "content-length": "9999" }); rs.write("the goods"); setTimeout(() => rs.socket?.destroy(), 50); }],
    ["a length that is no number", (rs) => { rs.socket?.end("HTTP/1.1 200 OK\r\ncontent-length: many\r\n\r\nthe goods"); }],
    ["a length that is too short", (rs) => { rs.socket?.end("HTTP/1.1 200 OK\r\ncontent-length: 3\r\n\r\nthe goods"); }],
    ["a piece without its end", (rs) => { rs.socket?.end("HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\nzz\r\nthe goods"); }],
    ["a receipt that is none", (rs) => { rs.writeHead(200, { "payment-response": "%%%" }); rs.end("the goods"); }],
    ["no byte at all", (rs) => { rs.writeHead(200); rs.end(); }],
    ["a stream without an end", (rs) => { rs.writeHead(200); rs.write("the goods"); }],
    ["an error after the money", (rs) => { rs.writeHead(500); rs.end("no goods"); }],
    ["no answer", (rs) => rs.socket?.destroy()]];
  for (const [name, answer] of cases) for (const first of [true, false]) {
    const got = await run(byHand(answer, first), { goodsFrom: 0, timeoutMs: 700 });
    assert.ok(["unsupported", "pass"].includes(got.r.status), `${name}: ${got.said}`);
    assert.deepEqual(got.warnings, [], `${name}: ${got.said}`);
    if (!first) assert.equal(got.r.status, "unsupported", `${name}: ${got.said}`);
    assert.ok(!got.said.includes("the goods\""), "nothing of the answer is repeated");
  }
  for (const goodsFrom of [-1, 1.5, NaN, Infinity]) await assert.rejects(run(byHand((rs) => rs.end("x")), { goodsFrom }), RangeError);
});
test("R50: a shop that says one thing to everything, or that gives the buyer who leaves no word, gets no pass", { timeout: 60_000 }, async () => {
  for (const thing of THINGS) {
    const got = await run(async () => { const s = await startSayingOneThing(thing); return { url: `${s.base}/report`, close: s.close }; }, { goodsFrom: 0, timeoutMs: 500 });
    assert.equal(got.r.status, "unsupported", `${thing}: ${got.said}`);
    assert.deepEqual(got.warnings, [], thing);
  }
  for (const first of [true, false]) for (const last of [408, 425, 429, 500, 503, 0]) {
    let n = 0;
    const got = await run(byHand(async (rs, settle) => {
      if (++n === 1) { rs.write("the goods"); await new Promise((ok) => setTimeout(ok, 30)); await settle(); return rs.end(); }
      return last ? rs.writeHead(last).end("a word of the server") : undefined;
    }, first), { goodsFrom: 0, timeoutMs: 700 });
    assert.equal(n, 2, got.said);
    assert.equal(got.r.status, "unsupported", `${last}: ${got.said}`);
    assert.deepEqual(got.warnings, [], `${last}`);
  }
});
test("probe takes --goods-from by itself and with --full, and refuses what is no number of bytes", { timeout: 120_000 }, async () => {
  const cli = fileURLToPath(new URL("../src/cli.js", import.meta.url));
  const probe = (...args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) =>
    execFile(process.execPath, [cli, "probe", ...args], { timeout: 100_000, maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: e ? Number(e.code ?? 99) : 0, out, err })));
  for (const bad of ["-1", "x", "1.5", ""]) {
    const r = await probe("--resource", "http://127.0.0.1:1/x", `--goods-from`, bad);
    assert.equal(r.code, 2, r.err);
    assert.equal(r.out, "");
  }
  assert.match((await probe("--resource", "http://127.0.0.1:1/x", "--goods-from", "x")).err, /--goods-from goes with probe --resource and takes a number of bytes/);
  const port = await freePort(), start = `PORT=${port} node ${fileURLToPath(new URL("./start-example.js", import.meta.url))} stream`;
  for (const [fault, status] of [["", "pass"], [" settles_at_the_end", "fail"]] as const) {
    const r = await probe("--resource", `http://127.0.0.1:${port}/report`, "--start", start + fault, "--port", "0", "--goods-from", String(FROM), "--network", EVM, "--timeout", "4"), doc = JSON.parse(r.out);
    assert.equal(doc.results.find((x: any) => x.id === "R50")?.status, status, r.err);
    assert.equal(doc.provenance.run.options.goods_from, String(FROM));
    if (status === "pass") assert.equal(r.code, 0, r.err);
  }
});
