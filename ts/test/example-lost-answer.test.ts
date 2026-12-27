// The one-point examples under ts/example and a settlement whose answer is lost: the money has moved, the shop heard nothing. The same
// payment comes again, and a payment service calls a payment that went through invalid by then. Until 2.2.0 each of these files
// answered that with a NEW OFFER, and a buyer who follows one can pay twice. One test for each file: no answer to that payment carries an offer.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble, type Double } from "../src/double.js";
import { probeMcpTransport } from "../src/mcp-transport.js";
import { freshPayload, newPaymentId, withPaymentId } from "../src/retry.js";
import { startCrashServer } from "../example/crash-server.js";
import { PAID_TOOL, startMcpServer } from "../example/mcp-server.js";
import { McpSession } from "../src/mcp-transport.js";
import { startRecordServer } from "../example/record-server.js";
import { newReplicaStore, startReplicaServer } from "../example/replica-server.js";
import { startRetryServer } from "../example/retry-server.js";

const BASE_SEPOLIA = "eip155:84532";
type Seen = { status: number; offer: boolean; body: string };

/** One signed payment for the shop's own offer, sent when the settlement's answer is lost and once more when /verify refuses it. */
async function lostThenRefused(url: string, double: Double): Promise<{ first: Seen; second: Seen; moved: number; settles: number }> {
  const unpaid = await fetch(url);
  assert.equal(unpaid.status, 402, "the example asks for payment");
  const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
  const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
  const ask = async (): Promise<Seen> => {
    const r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": header } });
    return { status: r.status, offer: r.headers.has("payment-required"), body: (await r.text()).slice(0, 300) };
  };
  double.mode = "reference";
  double.onSettled = async () => {};   // the settlement is made, and the connection is dropped before its answer
  const first = await ask();
  const moved = double.successes.length;
  double.mode = "verify_refused";      // what a payment service says of a payment that went through
  const second = await ask();
  return { first, second, moved, settles: double.calls.filter((c) => c.path === "/settle").length };
}

/** The same with a settlement that is answered "pending", with its transaction: the money may still move. */
async function pendingThenRefused(url: string, double: Double): Promise<{ first: Seen; second: Seen }> {
  const unpaid = await fetch(url);
  const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
  const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
  const ask = async (): Promise<Seen> => {
    const r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": header } });
    return { status: r.status, offer: r.headers.has("payment-required"), body: (await r.text()).slice(0, 300) };
  };
  double.mode = "settle_pending";
  const first = await ask();
  double.mode = "verify_refused";
  const second = await ask();
  return { first, second };
}

const EXAMPLES: Record<string, (d: Double, dir: string) => Promise<{ url: string; close(): Promise<void> }>> = {
  "record-server.ts": (d) => startRecordServer(d.url),
  "retry-server.ts": (d) => startRetryServer(d.url, "", BASE_SEPOLIA),
  "replica-server.ts": (d) => startReplicaServer(d.url, { network: BASE_SEPOLIA }),
  "crash-server.ts": (d, dir) => startCrashServer(d.url, { store: path.join(dir, "crash-store.json"), network: BASE_SEPOLIA }),
};

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: after a lost answer of /settle no new offer goes out for that payment, also when /verify refuses it`, async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-lost-"));
    const double = await startDouble(0);
    const shop = await start(double, dir);
    try {
      const { first, second, moved } = await lostThenRefused(shop.url, double);
      assert.equal(moved, 1, "the settlement was made: the money moved once");
      assert.equal(first.offer, false, `the answer to the try whose settlement got no answer carries a new offer: ${JSON.stringify(first)}`);
      assert.equal(second.offer, false, `the same payment again, refused by /verify: a new offer: ${JSON.stringify(second)}`);
    } finally { await shop.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });

  test(`${file}: after a pending answer of /settle no new offer goes out for that payment, also when /verify refuses it`, async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-pending-"));
    const double = await startDouble(0);
    const shop = await start(double, dir);
    try {
      const { first, second } = await pendingThenRefused(shop.url, double);
      assert.equal(first.offer, false, `the answer to the try whose settlement is pending carries a new offer: ${JSON.stringify(first)}`);
      assert.equal(second.offer, false, `the same payment again, refused by /verify: a new offer: ${JSON.stringify(second)}`);
    } finally { await shop.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}

/** A payment service whose every /settle says that the payer has no money, in the word of the stock packages; all else is the double's.
 * With a script, its calls of /settle are answered in that order, the last entry for every later call: "pending" (not final, with a
 * transaction), "lost" (the connection is dropped and nothing is answered), "late" (the word, but only once release() is called), "hang" (nothing until release() is called, then the connection is dropped), "real" (the double settles it), or the word. */
async function poor(double: Double, word = "invalid_exact_evm_insufficient_balance", script: string[] = [word]) {
  let settles = 0, release!: () => void;
  const released = new Promise<void>((ok) => { release = ok; });
  const front = http.createServer(async (q, r) => {
    const chunks: Buffer[] = [];
    try { for await (const c of q) chunks.push(c as Buffer); } catch { return; }
    const body = Buffer.concat(chunks);
    const now = script[Math.min(settles, script.length - 1)];
    if (q.method === "POST" && (q.url ?? "").endsWith("/settle") && settles++ >= 0 && now !== "real") {
      if (now === "lost") { q.socket.destroy(); return; }
      if (now === "late" || now === "hang") await released;
      if (now === "hang") { q.socket.destroy(); return; }
      const asked = JSON.parse(body.toString());
      r.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ success: false, errorReason: now === "pending" ? "settlement_pending" : now === "late" ? word : now,
        transaction: now === "pending" ? `0x${"7".repeat(64)}` : "", network: asked?.paymentRequirements?.network ?? BASE_SEPOLIA }));
      return;
    }
    const up = await fetch(double.url.replace(/\/$/, "") + (q.url ?? "/"), { method: q.method, headers: { "content-type": "application/json" },
      body: q.method === "POST" ? body : undefined });
    r.writeHead(up.status, { "content-type": up.headers.get("content-type") ?? "application/json" }).end(await up.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(front.address() as AddressInfo).port}`, word, settles: () => settles, release,
    close: () => new Promise<void>((ok) => { front.closeAllConnections(); front.close(() => ok()); }) };
}

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: a buyer who was never charged is told so and is not held, at the first try and at the next`, async () => {
    // "No money" as the ONE answer of the ONE call of a try: nobody was charged. The payment is let go: the answer never says "send the same
    // one again", and the same payment at the next try is a first try once more, with the same answer.
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-poor-"));
    const double = await startDouble(0), service = await poor(double);
    const shop = await start({ url: service.url } as Double, dir);
    try {
      const unpaid = await fetch(shop.url);
      const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
      const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
      const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
      const ask = async () => { const r = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }); return { status: r.status, body: await r.text(), offer: r.headers.has("payment-required") }; };
      const first = await ask(), second = await ask();
      for (const [which, got] of [["the first try", first], ["the next", second]] as const) {
        assert.equal(got.status, 402, `${which}: ${JSON.stringify(got)}`);
        assert.equal(got.offer, true, `${which}: told to sign a new payment, and given no offer to sign: ${JSON.stringify(got)}`);
        assert.doesNotMatch(got.body, /send the same one again|outcome is unknown|not final/, `${which}: held, though nobody was charged`);
        assert.match(got.body, new RegExp(`${service.word}: nobody was charged`), `${which}: not told that nobody was charged`);
      }
      assert.deepEqual([second.status, second.body], [first.status, first.body], "the same answer each time");
      assert.equal(service.settles(), 2, "each try asked /settle once: the payment was a first try again");
    } finally { await shop.close(); await service.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: no money, when it is not the first word about a payment, lets nothing go: after a pending answer, and after a lost one`, async () => {
    // The money may have moved at the answer before: "no money" after it can be the very sign that it did. Three tries each: none gets an
    // offer, and none is told that nobody was charged.
    for (const before of ["pending", "lost"]) {
      const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-poor-"));
      const double = await startDouble(0), service = await poor(double, undefined, [before, "invalid_exact_evm_insufficient_balance"]);
      const shop = await start({ url: service.url } as Double, dir);
      try {
        const unpaid = await fetch(shop.url);
        const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
        const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
        const payload = freshPayload(accepted), name = (payload as any).authorization.nonce;
        const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
        for (const which of ["the first try", "the second", "the third"]) {
          const got = await fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }), body = await got.text();
          assert.equal(got.headers.has("payment-required"), false, `after ${before}, ${which}: a new offer: ${got.status} ${body}`);
          assert.doesNotMatch(body, /nobody was charged/, `after ${before}, ${which}`);
          assert.ok(body.includes(name), `after ${before}, ${which}: the payment is not named: ${got.status} ${body}`);
        }
        assert.ok(service.settles() >= 1);
      } finally { await shop.close(); await service.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
    }
  });
}

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: no money lets nothing go while an earlier call of /settle for the same payment is still out`, async () => {
    // Two copies of one payment arrive together. The first copy's /settle has left and has no answer yet (it is lost in the end: the money
    // may have moved); whatever the second copy hears meanwhile, "no money" included, neither is told that nobody was charged.
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-poor-"));
    const double = await startDouble(0), service = await poor(double, undefined, ["hang", "invalid_exact_evm_insufficient_balance"]);
    const shop = await start({ url: service.url } as Double, dir);
    try {
      const unpaid = await fetch(shop.url);
      const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
      const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
      const payload = freshPayload(accepted), name = (payload as any).authorization.nonce;
      const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
      const ask = () => fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header } }).then(async (r) => ({ status: r.status, offer: r.headers.has("payment-required"), body: await r.text() }));
      const first = ask();
      for (let i = 0; i < 200 && service.settles() < 1; i++) await new Promise((ok) => setTimeout(ok, 10));
      assert.equal(service.settles(), 1, "the first copy's call is out");
      const second = ask();
      for (let i = 0; i < 40 && service.settles() < 2; i++) await new Promise((ok) => setTimeout(ok, 10));   // a server that takes one copy at a time asks nothing yet
      service.release();
      for (const [which, got] of [["the first copy", await first], ["the second copy", await second]] as const) {
        assert.equal(got.offer, false, `${which}: a new offer: ${JSON.stringify(got)}`);
        assert.doesNotMatch(got.body, /nobody was charged/, `${which}: ${JSON.stringify(got)}`);
        assert.ok(got.body.includes(name), `${which}: the payment is not named: ${JSON.stringify(got)}`);
      }
    } finally { service.release(); await shop.close(); await service.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}

test("mcp-server.ts: no money lets nothing go while an earlier call of /settle for the same payment is still out", async () => {
  const double = await startDouble(0), service = await poor(double, undefined, ["hang", "invalid_exact_evm_insufficient_balance"]);
  const tool = await startMcpServer(service.url, "", BASE_SEPOLIA, 0, { facilitatorTimeoutMs: 8000 });
  try {
    const one = new McpSession(tool.url, 12000), two = new McpSession(tool.url, 12000);
    await one.initialize(); await two.initialize();
    const sc: any = ((await one.callTool(PAID_TOOL, {})).result as any).structuredContent;
    const accepted = sc.accepts[0], payload = freshPayload(accepted), name = (payload as any).authorization.nonce;
    const pay = (s: McpSession): Promise<any> => s.callTool(PAID_TOOL, {}, { "x402/payment": { x402Version: 2, resource: sc.resource, accepted, payload } }).then((r) => r.result);
    const first = pay(one);
    for (let i = 0; i < 200 && service.settles() < 1; i++) await new Promise((ok) => setTimeout(ok, 10));
    assert.equal(service.settles(), 1, "the first copy's call is out");
    const second = await pay(two);
    assert.equal(service.settles(), 2, "the second copy's call was answered while the first was out");
    service.release();
    for (const [which, got] of [["the first copy", await first], ["the second copy", second]] as const) {
      assert.equal(got.isError, true, which);
      assert.equal(got.structuredContent.accepts, undefined, `${which}: a new offer: ${JSON.stringify(got.structuredContent)}`);
      assert.doesNotMatch(JSON.stringify(got.structuredContent), /nobody was charged/, which);
      assert.equal(got.structuredContent.payment, name, which);
    }
  } finally { service.release(); await tool.close(); await service.close(); await double.close(); }
});

test("mcp-server.ts: no money, when it is not the first word about a payment, lets nothing go: after a pending answer, and after a lost one", async () => {
  for (const before of ["pending", "lost"]) {
    const double = await startDouble(0), service = await poor(double, undefined, [before, "invalid_exact_evm_insufficient_balance"]);
    const tool = await startMcpServer(service.url, "", BASE_SEPOLIA);
    try {
      const session = new McpSession(tool.url, 8000);
      await session.initialize();
      const sc: any = ((await session.callTool(PAID_TOOL, {})).result as any).structuredContent;
      const accepted = sc.accepts[0], payload = freshPayload(accepted), name = (payload as any).authorization.nonce;
      for (const which of ["the first try", "the second", "the third"]) {
        const got: any = (await session.callTool(PAID_TOOL, {}, { "x402/payment": { x402Version: 2, resource: sc.resource, accepted,
          payload: which === "the third" ? respelled(payload) : payload } })).result;
        assert.equal(got.isError, true, `after ${before}, ${which}`);
        assert.equal(got.structuredContent.accepts, undefined, `after ${before}, ${which}: a new offer: ${JSON.stringify(got.structuredContent)}`);
        assert.doesNotMatch(JSON.stringify(got.structuredContent), /nobody was charged/, `after ${before}, ${which}`);
        assert.equal(got.structuredContent.payment.toLowerCase(), name.toLowerCase(), `after ${before}, ${which}`);
      }
    } finally { await tool.close(); await service.close(); await double.close(); }
  }
});

test("mcp-server.ts: a buyer who was never charged gets the payment error with its offers, at the first try and at the next", async () => {
  const double = await startDouble(0), service = await poor(double);
  const tool = await startMcpServer(service.url, "", BASE_SEPOLIA);
  try {
    const session = new McpSession(tool.url, 8000);
    await session.initialize();
    const sc: any = ((await session.callTool(PAID_TOOL, {})).result as any).structuredContent;
    const accepted = sc.accepts[0], payload = freshPayload(accepted);
    const pay = async (): Promise<any> => (await session.callTool(PAID_TOOL, {}, { "x402/payment": { x402Version: 2, resource: sc.resource, accepted, payload } })).result;
    for (const which of ["the first try", "the next"]) {
      const got = await pay();
      assert.equal(got.isError, true, which);
      assert.ok(Array.isArray(got.structuredContent.accepts) && got.structuredContent.accepts.length > 0, `${which}: no offers: ${JSON.stringify(got)}`);
      assert.match(got.structuredContent.error, new RegExp(`${service.word}: nobody was charged`), which);
    }
    assert.equal(service.settles(), 2);
  } finally { await tool.close(); await service.close(); await double.close(); }
});

test("replica-server.ts: no money for the call of one replica lets nothing go while the call of the other replica for the same payment is out", async () => {
  // Two copies of one payment, one at each replica. The first replica's /settle is answered late, and with "no money"; the second replica's
  // call for the same payment has left by then and its answer is lost: the money may have moved there, and "no money" can be its very sign.
  const double = await startDouble(0), service = await poor(double, undefined, ["late", "lost"]);
  const store = newReplicaStore();
  const at = { url: service.url } as Double;
  const a = await startReplicaServer(at.url, { network: BASE_SEPOLIA, store });
  delete store.turns;   // the second replica has a turn of its own: replicas that share it never have two calls out at once
  const b = await startReplicaServer(at.url, { network: BASE_SEPOLIA, store });
  try {
    const unpaid = await fetch(a.url);
    const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
    const accepted = required.accepts.find((x: any) => x.network === BASE_SEPOLIA) ?? required.accepts[0];
    const payload = freshPayload(accepted), name = (payload as any).authorization.nonce;
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
    const first = fetch(a.url, { headers: { "PAYMENT-SIGNATURE": header } });
    for (let i = 0; i < 200 && service.settles() < 1; i++) await new Promise((ok) => setTimeout(ok, 10));
    assert.equal(service.settles(), 1, "the first replica's call is out");
    const second = await fetch(b.url, { headers: { "PAYMENT-SIGNATURE": header } });
    assert.equal(service.settles(), 2, "the second replica asked /settle too");
    service.release();
    const got = await first, body = await got.text();
    assert.equal(got.headers.has("payment-required"), false, `a new offer: ${got.status} ${body}`);
    assert.doesNotMatch(body, /nobody was charged/, `${got.status} ${body}`);
    assert.ok(body.includes(name), `the payment is not named: ${got.status} ${body}`);
    assert.equal(second.headers.has("payment-required"), false);
  } finally { service.release(); await a.close(); await b.close(); await service.close(); await double.close(); }
});

test("replica-server.ts: a retry that reaches the other replica of a shared store gets no new offer either", async () => {
  const double = await startDouble(0);
  const store = newReplicaStore();
  const a = await startReplicaServer(double.url, { network: BASE_SEPOLIA, store }), b = await startReplicaServer(double.url, { network: BASE_SEPOLIA, store });
  try {
    const unpaid = await fetch(a.url);
    const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
    const accepted = required.accepts.find((x: any) => x.network === BASE_SEPOLIA) ?? required.accepts[0];
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
    double.mode = "reference";
    double.onSettled = async () => {};
    const first = await fetch(a.url, { headers: { "PAYMENT-SIGNATURE": header } });
    assert.equal(double.successes.length, 1);
    double.mode = "verify_refused";
    const second = await fetch(b.url, { headers: { "PAYMENT-SIGNATURE": header } });
    assert.deepEqual([first.headers.has("payment-required"), second.headers.has("payment-required")], [false, false],
      `${first.status} ${await first.text()} | ${second.status} ${await second.text()}`);
  } finally { await a.close(); await b.close(); await double.close(); }
});

test("mcp-server.ts: after a settle without a clear yes the tool's error names the payment and carries no new offer", async () => {
  const double = await startDouble(0);
  const tool = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const [x2] = await probeMcpTransport({ url: tool.url, tool: PAID_TOOL }, double, { network: BASE_SEPOLIA, timeoutMs: 8000 });
    const d = x2.detail as any;
    assert.deepEqual([x2.pass, x2.status], [true, "pass"], JSON.stringify(x2, null, 1));
    const again = Object.entries(d.cases).filter(([, c]: [string, any]) => c.offers_again === true).map(([name]) => name);
    assert.deepEqual(again, [], "these cases' errors carry a new offer");
    assert.deepEqual([d.told, d.warnings], [undefined, undefined]);
  } finally { await tool.close(); await double.close(); }
});

/** The double with every /verify held until release() is called: a buyer has time to give up before the shop has written anything. */
async function slowVerify(double: Double) {
  let asked = 0, release!: () => void;
  const released = new Promise<void>((ok) => { release = ok; });
  const front = http.createServer(async (q, r) => {
    const chunks: Buffer[] = [];
    try { for await (const c of q) chunks.push(c as Buffer); } catch { return; }
    if ((q.url ?? "").endsWith("/verify")) { asked++; await released; }
    const up = await fetch(double.url.replace(/\/$/, "") + (q.url ?? "/"), { method: q.method, headers: { "content-type": "application/json" },
      body: q.method === "POST" ? Buffer.concat(chunks) : undefined });
    r.writeHead(up.status, { "content-type": up.headers.get("content-type") ?? "application/json" }).end(await up.text());
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(front.address() as AddressInfo).port}`, asked: () => asked, release,
    close: () => new Promise<void>((ok) => { release(); front.closeAllConnections(); front.close(() => ok()); }) };
}

for (const file of ["crash-server.ts", "replica-server.ts", "retry-server.ts"]) {
  test(`${file}: a buyer who hangs up while the payment is being verified and sends again with the same identifier is charged once`, async () => {
    // The first request stands at /verify when its buyer gives up and closes the connection; the second carries the same payment identifier
    // and a signed payment of its own. The first request's work goes on in the shop all the same: only one of the two payments may settle.
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-hangup-"));
    const double = await startDouble(0), slow = await slowVerify(double);
    const shop = await EXAMPLES[file]({ url: slow.url } as Double, dir);
    try {
      const unpaid = await fetch(shop.url);
      const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
      const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
      const id = newPaymentId();
      const header = () => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted),
        extensions: withPaymentId(required, id) } as any);
      assert.ok(JSON.stringify(withPaymentId(required, id)).includes(id), "the payment carries the identifier");
      const givesUp = new AbortController();
      const first = fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header() }, signal: givesUp.signal }).then((r) => r.status, () => "gave up");
      for (let i = 0; i < 300 && slow.asked() < 1; i++) await new Promise((ok) => setTimeout(ok, 10));
      assert.equal(slow.asked(), 1, "the first request stands at /verify");
      givesUp.abort();
      assert.equal(await first, "gave up");
      await new Promise((ok) => setTimeout(ok, 100));   // the shop hears of the closed connection
      const waits = new AbortController();              // a copy that hangs up while it waits for its turn must not let the next one in early
      const between = fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header() }, signal: waits.signal }).then((r) => r.status, () => "gave up");
      await new Promise((ok) => setTimeout(ok, 100));
      waits.abort();
      assert.equal(await between, "gave up");
      await new Promise((ok) => setTimeout(ok, 100));
      const second = fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header() } }).then(async (r) => ({ status: r.status, body: await r.text() }));
      await new Promise((ok) => setTimeout(ok, 300));   // a shop that lets it pass has asked /verify by now
      slow.release();
      const got = await second;
      for (let i = 0; i < 30; i++) await new Promise((ok) => setTimeout(ok, 10));   // the first request's work ends too
      assert.equal(double.successes.length, 1, `settled ${double.successes.length} times for one identifier; the second request heard ${JSON.stringify(got).slice(0, 200)}`);
    } finally { slow.release(); await shop.close(); await slow.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}

/** The same signed payment, its fields in another order and its hex in capitals: the same money. */
const respelled = (payload: any): any => ({ signature: payload.signature, authorization: Object.fromEntries(Object.entries(payload.authorization).reverse()
  .map(([k, v]) => [k, k === "nonce" || k === "from" ? `0x${String(v).slice(2).toUpperCase()}` : v])) });
/** A shop's offer and a way to send it a payment without an identifier. */
async function buyer(url: string) {
  const unpaid = await fetch(url);
  const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required") ?? "");
  const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA) ?? required.accepts[0];
  const send = async (payload: any, extensions?: any) => {
    const r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload,
      ...(extensions ? { extensions } : {}) } as any) } });
    return { status: r.status, offer: r.headers.has("payment-required"), body: await r.text() };
  };
  return { required, accepted, send };
}

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: an open payment is known however it is written: respelled, it gets no new offer and is not called uncharged`, async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-spelling-"));
    const double = await startDouble(0), service = await poor(double, undefined, ["lost", "invalid_exact_evm_insufficient_balance"]);
    const shop = await start({ url: service.url } as Double, dir);
    try {
      const { accepted, send } = await buyer(shop.url), payload = freshPayload(accepted);
      const first = await send(payload), other = await send(respelled(payload));
      for (const [which, got] of [["the first try", first], ["the same payment respelled", other]] as const) {
        assert.equal(got.offer, false, `${which}: a new offer: ${JSON.stringify(got)}`);
        assert.doesNotMatch(got.body, /nobody was charged/, `${which}: ${JSON.stringify(got)}`);
      }
    } finally { await shop.close(); await service.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });

  test(`${file}: a payment served after a late yes gets no new offer when it comes a third time, however it is written`, async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-third-"));
    const double = await startDouble(0), service = await poor(double, undefined, ["pending", "pending", "real"]);
    const shop = await start({ url: service.url } as Double, dir);
    try {
      const { accepted, send } = await buyer(shop.url), payload = freshPayload(accepted);
      const tries = [await send(payload)];
      while (tries.at(-1)!.status !== 200 && tries.length < 4) tries.push(await send(payload));
      assert.equal(tries.at(-1)!.status, 200, `never served: ${JSON.stringify(tries)}`);
      double.mode = "verify_refused";   // what a payment service says of a payment that went through
      for (const got of [await send(payload), await send(respelled(payload))]) assert.equal(got.offer, false, `a new offer: ${JSON.stringify(got)}`);
      assert.equal(double.successes.length, 1);
    } finally { await shop.close(); await service.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}

test("record-server.ts: a payment service that says yes twice sells nothing twice when the payment comes back respelled", async () => {
  const double = await startDouble(0);
  let settles = 0;
  const yes = http.createServer(async (q, r) => {
    try { for await (const _ of q) { /* read */ } } catch { return; }
    const settle = (q.url ?? "").endsWith("/settle");
    if (settle) settles++;
    r.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(settle
      ? { success: true, transaction: `0x${"5".repeat(64)}`, network: BASE_SEPOLIA, payer: "0x0" } : { isValid: true, payer: "0x0" }));
  });
  await new Promise<void>((ok) => yes.listen(0, "127.0.0.1", ok));
  const shop = await startRecordServer(`http://127.0.0.1:${(yes.address() as AddressInfo).port}`);
  try {
    const { accepted, send } = await buyer(shop.url), payload = freshPayload(accepted);
    const first = await send(payload), other = await send(respelled(payload)), same = await send(payload);
    assert.deepEqual([first.status, same.status, same.body], [200, 200, first.body], "the same header gets the stored answer");
    assert.deepEqual([other.status, other.offer, settles, shop.ran()], [409, false, 1, 1], JSON.stringify(other));
  } finally { await shop.close(); await new Promise((ok) => { yes.closeAllConnections(); yes.close(ok); }); await double.close(); }
});

test("crash-server.ts: the same identifier with a fresh payment gives the earlier answer to the same payer and nothing of it to another", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-payer-"));
  const double = await startDouble(0), shop = await startCrashServer(double.url, { store: path.join(dir, "crash-store.json"), network: BASE_SEPOLIA });
  try {
    const { required, accepted, send } = await buyer(shop.url), ext = withPaymentId(required, newPaymentId());
    const mine = freshPayload(accepted) as any, first = await send(mine, ext);
    assert.equal(first.status, 200);
    const again = await send(freshPayload(accepted), ext);
    assert.deepEqual([again.status, again.body], [200, first.body], "the same payer, a fresh payment: the earlier answer");
    const theirs = freshPayload(accepted) as any;
    theirs.authorization = { ...theirs.authorization, from: "0x00000000000000000000000000000000000000AA" };
    const stranger = await send(theirs, ext);
    assert.equal(stranger.status, 409, JSON.stringify(stranger));
    assert.doesNotMatch(stranger.body, /paid content/);
    double.mode = "verify_refused";   // a payment that /verify refuses proves nobody
    const unproven = await send(freshPayload(accepted), ext);
    assert.equal(unproven.status, 409, JSON.stringify(unproven));
    assert.doesNotMatch(unproven.body, /paid content/);
    assert.equal(double.successes.length, 1, "one payment settled for one identifier");
  } finally { await shop.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
});

test("the five examples know a payment by one rule, written the same in each file", () => {
  for (const f of ["record-server.ts", "retry-server.ts", "replica-server.ts", "crash-server.ts", "mcp-server.ts"]) {
    const text = fs.readFileSync(new URL(`../../example/${f}`, import.meta.url), "utf8");
    assert.match(text, /import \{ [^}]*\bpaymentName\b[^}]* \} from "\.\/open-payments\.js"/, f);
    assert.doesNotMatch(text, /(?:const|function) paymentName\b/, `${f} has a rule of its own beside it`);
  }
});

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: a buyer who hangs up while the payment settles and sends it again gets the paid answer, once, and pays once`, async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-paid-")), double = await startDouble(0);
    let settling!: () => void, go!: () => void;
    const isSettling = new Promise<void>((ok) => { settling = ok; }), released = new Promise<void>((ok) => { go = ok; });
    const front = http.createServer(async (q, r) => {
      const chunks: Buffer[] = [];
      try { for await (const c of q) chunks.push(c as Buffer); } catch { return; }
      if ((q.url ?? "").endsWith("/settle")) { settling(); await released; }
      const up = await fetch(double.url.replace(/\/$/, "") + (q.url ?? "/"), { method: q.method, headers: { "content-type": "application/json" },
        body: q.method === "POST" ? Buffer.concat(chunks) : undefined });
      r.writeHead(up.status, { "content-type": "application/json" }).end(await up.text());
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    const shop = await start({ url: `http://127.0.0.1:${(front.address() as AddressInfo).port}` } as Double, dir);
    try {
      const { required, accepted, send } = await buyer(shop.url), payload = freshPayload(accepted), givesUp = new AbortController();
      const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
      const first = fetch(shop.url, { headers: { "PAYMENT-SIGNATURE": header }, signal: givesUp.signal }).then((r) => r.status, () => "gave up");
      await isSettling;
      givesUp.abort();
      assert.equal(await first, "gave up");
      await new Promise((ok) => setTimeout(ok, 100));   // the shop hears of the closed connection
      go();
      await new Promise((ok) => setTimeout(ok, 300));   // the settlement ends, and nobody is there to take the answer
      const back = await send(payload), third = await send(payload);
      assert.equal(back.status, 200, `the buyer paid and got nothing: ${JSON.stringify(back)}`);
      assert.equal(third.offer, false, JSON.stringify(third));
      assert.equal(double.successes.length, 1);
    } finally { go(); await shop.close(); front.closeAllConnections(); front.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}

test("mcp-server.ts: a settled payment that comes again gets no new offer: its buyer may have lost the answer on the way", async () => {
  const double = await startDouble(0), tool = await startMcpServer(double.url, "", BASE_SEPOLIA);
  try {
    const session = new McpSession(tool.url, 8000);
    await session.initialize();
    const sc: any = ((await session.callTool(PAID_TOOL, {})).result as any).structuredContent, payload = freshPayload(sc.accepts[0]);
    const pay = async (p: any): Promise<any> => (await session.callTool(PAID_TOOL, {}, { "x402/payment": { x402Version: 2, resource: sc.resource, accepted: sc.accepts[0], payload: p } })).result;
    assert.notEqual((await pay(payload)).isError, true);
    double.mode = "verify_refused";
    for (const p of [payload, respelled(payload)]) {
      const got = await pay(p);
      assert.deepEqual([got.isError, got.structuredContent.accepts], [true, undefined], JSON.stringify(got));
    }
    assert.equal(double.successes.length, 1);
  } finally { await tool.close(); await double.close(); }
});

for (const [file, start] of Object.entries(EXAMPLES)) {
  test(`${file}: who knows only the payer and the nonce, which stand on the chain, gets nothing of a paid answer and settles nothing`, async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-stranger-"));
    const double = await startDouble(0), service = await poor(double, undefined, ["lost", "real"]);
    const shop = await start({ url: service.url } as Double, dir);
    try {
      const { accepted, send } = await buyer(shop.url), payload = freshPayload(accepted) as any;
      const stranger = { authorization: payload.authorization, signature: `0x${"0".repeat(130)}` };
      await send(payload);                                  // /settle was asked, and its answer is lost: the payment is open
      const before = service.settles(), early = await send(stranger);
      assert.equal(service.settles(), before, "the stranger's words had /settle asked");
      const back = await send(payload), late = await send(stranger);
      assert.equal(back.status, 200, `the buyer: ${JSON.stringify(back)}`);
      for (const got of [early, late]) {
        assert.notEqual(got.status, 200, JSON.stringify(got));
        assert.equal(got.offer, false, JSON.stringify(got));
      }
    } finally { await shop.close(); await service.close(); await double.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  });
}
