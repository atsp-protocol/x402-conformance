// What 2.1.0 said wrongly of sound shops with one bad moment, a test for each entry of docs/known-faults.json. The rows are the standing test's (no-word-everywhere.test.ts).
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import { probeDuplicateHeaders } from "../src/duplicate-headers.js";
import { probeMalformedHeader } from "../src/header.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { probeVerifyFaults } from "../src/verify-faults.js";
import { idOf, look, type Turn } from "./no-word-frame.js";
import { ROWS } from "./no-word-run.js";

/** What each check of a row said when these requests were turned, one at a time. */
async function said(name: string, requests: number[], statuses: number[], behind = false): Promise<[string, string, string][]> {
  const out: [string, string, string][] = [];
  for (const n of requests) for (const status of statuses) {
    const turn: Turn = { status, n, alone: true, ...(behind ? { behind: true as const } : {}) }, { results, threw } = await look(ROWS[name], turn);
    assert.equal(threw, undefined, `${name}, ${status} at ${n}`);
    for (const r of results) out.push([idOf(r), r.status, `${name}, ${status}${behind ? " behind the shop" : ""} at request ${n}: ${JSON.stringify(r.detail).slice(0, 500)}`]);
  }
  return out;
}
async function open(ids: string[], name: string, requests: number[], statuses = [503, 429, 0], behind = false) {
  const all = await said(name, requests, statuses, behind);
  for (const id of ids) {
    const mine = all.filter(([i]) => i === id);
    assert.equal(mine.length > 0, true, `${name}: ${id} said nothing`);
    for (const [, status, text] of mine) assert.equal(status, "unsupported", text);
  }
}

/** A shop that names its price, takes each payment it is sent to these addresses of its payment service (the first `times` of them alone), and says `status` to every one. */
async function answersAll(status: number, service: string, asks: readonly string[], times = Infinity, patience = 300) {
  const offer = { scheme: "exact", network: BASE_SEPOLIA, amount: "1000", maxTimeoutSeconds: 60, payTo: "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", extra: { name: "USDC", version: "2" } };
  const b64 = (x: unknown) => Buffer.from(JSON.stringify(x)).toString("base64");
  let taken = 0;
  const shop = http.createServer(async (q, r) => {
    try { for await (const _ of q); } catch { return; }
    const sent = q.headersDistinct["payment-signature"];
    if (!sent) return void r.writeHead(402, { "content-type": "application/json", "payment-required": b64({ x402Version: 2, error: "pay", resource: { url: "http://127.0.0.1/paid" }, accepts: [offer] }) }).end("{}");
    let paymentPayload: unknown = { accepted: offer, payload: {} };
    try { paymentPayload = JSON.parse(Buffer.from(sent[0], "base64").toString()); } catch { /* it asks about it all the same */ }
    if (taken++ < times) for (const at of asks) {   // it hears whatever it hears, and goes on
      await fetch(service + at, { method: "POST", headers: { "content-type": "application/json" }, signal: AbortSignal.timeout(patience), body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: offer }) }).catch(() => null);
    }
    r.writeHead(status, { "content-type": "application/json" }).end('{"error":"no"}');
  });
  await new Promise<void>((ok) => shop.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(shop.address() as AddressInfo).port}/paid`, close: async () => { shop.closeAllConnections(); await new Promise<void>((ok) => shop.close(() => ok())); } };
}

test("an error, a limit or silence to the unpaid request fails no shop: R0, R11, R11c, R11d, R11f, R12, R13, R16a, R20 and R25", async () => {
  await open(["R0"], "the double's faults", [1], [503, 429]);   // silence to the very first request ends the run: the address gave no answer
  await open(["R11"], "two prices", [1, 2]);
  await open(["R11"], "two bodies", [1, 2]);
  await open(["R11d"], "a sign-in at a dearer query", [1, 2]);
  await open(["R11c"], "two prices", [9, 10]);
  await open(["R11f"], "a sign-in at a dearer path", [1, 2]);
  await open(["R12"], "parallel requests", [1]);
  await open(["R13"], "two replicas", [1, 2]);
  await open(["R16a"], "an unpaid HEAD", [2]);
  await open(["R20"], "a client that tries again", [1]);
  await open(["R25"], "a failure after the settlement", [1]);
});

test("an error, a limit or silence to the purchase or the sign-in that had to succeed fails no shop: R11, R11f, R19, R20d, R21, R30, U2, W1, W2 and W3", async () => {
  for (const behind of [false, true]) {
    const statuses = behind ? [503] : [503, 429, 0];
    await open(["R11"], "two prices", [3, 4], statuses, behind);
    await open(["R11"], "two bodies", [3, 4], statuses, behind);
    await open(["R11f"], "a sign-in at a dearer path", behind ? [3] : [4], statuses, behind);
    await open(["R20d"], "a client that tries again", [7], statuses, behind);
    await open(["R21"], "a payment that somebody else sent first", [4], statuses, behind);
    await open(["R30"], "the receipt", [2], statuses, behind);
    await open(["U2"], "a metered charge", [2], statuses, behind);
    await open(["W1", "W2", "W3"], "sign-in", [2, 4], statuses, behind);
  }
  await open(["R19"], "settled before the handler", [2, 4, 5]);
  await open(["R19"], "settled before the handler", [3], [503], true);
  await open(["R21"], "a payment that somebody else sent first", [2]);
});

test("R23 gives no pass where the server cut the connection before /settle, and R21 none where a payment that has to be refused got no word", async () => {
  await open(["R23"], "a lost connection", [2], [0]);
  await open(["R21"], "a payment that somebody else sent first", [3, 5]);
});

test("an error, a limit or silence fails no shop where the one good purchase lost its answer, or R24 got no 402 to begin with: R10, R24 and R35", async () => {
  await open(["R10"], "the double's faults", [2], [503], true);
  await open(["R35"], "one payment at once", [2], [503], true);
  await open(["R24"], "malformed headers", [1]);
});

test("a limit in the place of a refusal is no word for R24, R27 and R31, and a payment that went to /settle fails behind it", async () => {
  for (const status of [408, 425, 429]) {
    await open(["R24"], "malformed headers", [2, 7], [status]);
    await open(["R27"], "a broken /verify", [3], [status]);
    await open(["R31"], "two payment headers", [2, 4], [status]);
  }
  // a shop that takes each payment header it gets to /settle, and then says "too often": what it asked for is judged first. R27 grades a server that asks /verify alone.
  // A limit that comes after the broken /verify is its refusal: it failed closed, and that is what R27 asks for.
  const asks = { R24: [], R27: ["/verify"], R31: [] } as const;
  for (const takes of [false, true]) for (const id of ["R24", "R27", "R31"] as const) {
    const double = await startDouble(0), shop = await answersAll(429, double.url, [...asks[id], ...(takes ? ["/settle"] : [])]), net = { network: BASE_SEPOLIA } as const;
    try {
      const [r] = id === "R24" ? await probeMalformedHeader(shop.url, double) : id === "R27" ? await probeVerifyFaults(shop.url, double, { ...net, timeoutMs: 800 }) : await probeDuplicateHeaders(shop.url, double, net);
      assert.equal(r.status, takes ? "fail" : id === "R27" ? "pass" : "unsupported", `${id}, takes ${takes}: ${JSON.stringify(r.detail).slice(0, 700)}`);
    } finally { await shop.close(); await double.close(); }
  }
});

test("R35: a shop that charged once and answered every copy with an error is not graded, and one that charged twice fails", async () => {
  for (const times of [1, 2]) {
    const double = await startDouble(0), shop = await answersAll(500, double.url, ["/verify", "/settle"], times, 5000);
    double.yesAgain = times > 1;
    try {
      const r = (await probeIdenticalPayment(shop.url, double, { network: BASE_SEPOLIA })).find((x) => x.check.startsWith("R35 "))!, d = r.detail as any;
      assert.deepEqual(d.statuses, Array(8).fill(500));
      assert.equal(d.settle_calls, times);
      assert.equal(r.status, times === 1 ? "unsupported" : "fail", JSON.stringify(d).slice(0, 700));
    } finally { await shop.close(); await double.close(); }
  }
});
