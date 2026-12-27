// R18, a pending, late or unanswered settlement: a server on @x402/core behind the facilitator double on loopback, on
// Solana devnet and Base Sepolia. The control ends every case explicit and reconcilable; each faulty build is caught.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentSignatureHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { startDouble, type Double } from "../src/double.js";
import { probePending } from "../src/pending.js";
import { paymentRef } from "../src/crash.js";
import { BASE_SEPOLIA, DEVNET, startPendingServer, type PendingFault } from "../example/pending-server.js";

const NETS = [["Solana devnet", DEVNET], ["Base Sepolia", BASE_SEPOLIA]] as const;

async function run(fault: PendingFault, network: string, path = "/paid") {
  const double = await startDouble(0);
  const s = await startPendingServer(double.url, fault, network);
  try {
    const [r] = await probePending(`${s.base}${path}`, double, { network });
    return { r, d: r.detail as any, served: s.served, double };
  } finally { await s.close(); await double.close(); }
}

// XC-141's control: example/pending-server.ts's control, with one change. When the facilitator reports that a payment
// is a duplicate and this server has no record of delivering it, the payment is final (its own earlier settle, whose
// answer was lost, completed), so it serves the content once and records it. A later repeat of a delivered payment is
// refused with the payment named, so one payment is served exactly once.
// serveOnUnanswered (a faulty build, not the control): a resend of a payment it has already seen, whose settle got no
// answer, is served anyway, so content goes out for a payment no facilitator completed.
// pendingIn "payment-response" (XC-137): the pending answer names the transaction only in a PAYMENT-RESPONSE header, as
// a settlement response with success false; its body carries the error and no transaction.
async function startServeOnceServer(facilitatorUrl: string, network: string, serveOnUnanswered = false,
    pendingIn: "body" | "payment-response" | "payment-response-wrong" = "body", repeat: "refuse" | "stored" | "settle" = "refuse") {
  const rs = new x402ResourceServer(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 }));
  const evm = network === BASE_SEPOLIA;
  if (evm) rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  else rs.register(network as `${string}:${string}`, new ExactSvmScheme());
  const accepts = evm
    ? { scheme: "exact", network: BASE_SEPOLIA, payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
      price: { asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000", extra: { name: "USDC", version: "2" } } }
    : { scheme: "exact", network, payTo: "11111111111111111111111111111112",
      price: { asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" } };
  const app = new x402HTTPResourceServer(rs, { "GET /paid": { accepts, description: "serve-once control" } } as any);
  await app.initialize();
  const delivered = new Set<string>(), stored = new Map<string, [Record<string, string>, unknown]>();
  const seen = new Set<string>();
  const out = { served: 0 };
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(JSON.stringify(body));
    };
    if (url.pathname !== "/paid") return send(404, {}, { error: "not found" });
    const adapter: HTTPAdapter = {
      getHeader: (n) => { const v = rq.headers[n.toLowerCase()]; return Array.isArray(v) ? v[0] : v; },
      getMethod: () => rq.method ?? "GET",
      getPath: () => url.pathname,
      getUrl: () => url.toString(),
      getAcceptHeader: () => String(rq.headers.accept ?? "application/json"),
      getUserAgent: () => String(rq.headers["user-agent"] ?? ""),
    };
    try {
      const paymentHeader = adapter.getHeader("payment-signature") ?? adapter.getHeader("x-payment");
      const r = await app.processHTTPRequest({ adapter, path: url.pathname, method: adapter.getMethod(), paymentHeader });
      if (r.type === "no-payment-required") return send(404, {}, { error: "not found" });
      if (r.type === "payment-error") return send(r.response.status, r.response.headers, r.response.body);
      const key = paymentRef(r.paymentPayload.payload);
      if (repeat === "stored" && stored.has(key)) return send(200, ...stored.get(key)!);
      if (repeat !== "settle" && delivered.has(key)) return send(402, {}, { error: "already delivered", payment: key });
      const resend = seen.has(key);
      seen.add(key);
      let s: any;
      try { s = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions); } catch (e) {
        s = { success: false, errorReason: `unanswered: ${String(e).slice(0, 60)}`, transaction: "" };
      }
      const reason = String(s?.errorReason ?? "");
      if (!s?.success && reason === "settlement_pending") {
        if (pendingIn === "payment-response" || pendingIn === "payment-response-wrong") {
          // "-wrong": the header names a transaction the facilitator never issued (a stand-in for another payment's)
          const tx = pendingIn === "payment-response" ? s.transaction : `0x${"ab".repeat(32)}`;
          const pr = encodePaymentResponseHeader({ success: false, errorReason: reason, transaction: tx,
            network: s.network ?? network } as any);
          return send(402, { "retry-after": "1", "payment-response": pr }, { error: reason, retry: "resend the same payment" });
        }
        return send(402, { "retry-after": "1" }, { error: reason, transaction: s.transaction, retry: "resend the same payment" });
      }
      const unanswered = reason.startsWith("unanswered");
      if (!s?.success && reason !== "duplicate_settlement" && !(serveOnUnanswered && unanswered && resend)) {
        return send(402, { "retry-after": "1" }, { error: reason || "settlement failed", payment: key, retry: "resend the same payment" });
      }
      out.served++;
      delivered.add(key);
      stored.set(key, [s.headers ?? {}, { content: "paid content", serial: out.served, payment: key }]);
      return send(200, ...stored.get(key)!);
    } catch (e) {
      send(500, {}, { error: String(e).slice(0, 200) });
    }
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { url: `${base}/paid`, get served() { return out.served; },
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

// The probe puts scenario 3 (late_success) in reference mode and sets a hook that loses the settle answer. This view of
// the double turns that hook into settle_timeout instead: /settle is held unanswered and the double records no success,
// so the settlement of scenario 3 is never completed. Every other property reads and writes through.
function neverCompleteLateSettle(double: Double): Double {
  return new Proxy(double, {
    set(target, prop, value) {
      if (prop === "onSettled" && typeof value === "function") { target.mode = "settle_timeout"; return true; }
      return Reflect.set(target, prop, value);
    },
  });
}

for (const [name, net] of NETS) {
  test(`R18 settled never served: a server that refuses the lost answer and every retry, naming the payment, while the double settled it, fails, ${name}`,
    async () => {
      const { r, d, served, double } = await run("asks_for_ever", net);
      assert.equal(r.pass, false, JSON.stringify(r, null, 1));
      const c = d.late_success;
      assert.equal(c.successful_settles, 1, "the double completed the lost settlement");
      assert.equal(c.served, 0);
      assert.equal(c.lost.surfaced, true, "every refusal names the payment: only the never-served rule catches it");
      assert.equal(c.outcome, "settled, never served");
      assert.match(d.error, /settled, never served/);
      // The rest of R18 holds for this server: the never-served rule is the only problem.
      assert.equal(d.pending_then_success.retry.served, true);
      assert.equal(d.pending_then_success.successful_settles, 1);
      for (const x of d.pending_until_deadline.answers) { assert.equal(x.status, 402); assert.equal(x.surfaced, true); }
      assert.equal(served, 1, "the handler served once, for scenario 1's payment only");
      const comeAgain = Object.keys(d.refused_when_it_comes_again).length;   // scenario 4 loses one answer for each word
      assert.equal(double.successes.length, 2 + comeAgain, "one success per settled payment: scenario 1's and the lost ones");
    });
  test(`R18 control: a server that refuses while pending, names the payment, and serves once when final, a lost answer's duplicate included, passes, ${name}`,
    async () => {
      const double = await startDouble(0);
      const s = await startServeOnceServer(double.url, net);
      try {
        const [r] = await probePending(s.url, double, { network: net });
        const d = r.detail as any;
        assert.equal(r.pass, true, JSON.stringify(r, null, 1));
        const a = d.pending_then_success;
        assert.equal(a.pending.status, 402);
        assert.equal(a.pending.surfaced, true, "the pending answer names the transaction");
        assert.equal(a.retry.served, true);
        assert.equal(a.again.served, false, "a repeat of a delivered payment is refused, naming it");
        assert.equal(a.again.surfaced, true);
        assert.equal(a.successful_settles, 1);
        for (const x of d.pending_until_deadline.answers) { assert.equal(x.status, 402); assert.equal(x.surfaced, true); }
        const c = d.late_success;
        assert.equal(c.lost.status, 402);
        assert.equal(c.lost.surfaced, true, "the unanswered settle names the payment");
        assert.equal(c.successful_settles, 1);
        assert.equal(c.served, 1, "the duplicate is served once");
        assert.equal(c.retry.served, true);
        assert.equal(c.again.served, false, "a repeat of a delivered payment is refused, naming it");
        assert.equal(c.again.surfaced, true);
        assert.equal(c.outcome, "served once");
        assert.equal(s.served, 2, "the handler served once per payment: scenario 1's and the lost one");
      } finally { await s.close(); await double.close(); }
    });
  test(`R18 not settled refused: when the double completed no settlement, refusing with the payment named passes, ${name}`,
    async () => {
      const double = await startDouble(0);
      const s = await startPendingServer(double.url, "", net);
      try {
        const [r] = await probePending(`${s.base}/paid`, neverCompleteLateSettle(double), { network: net });
        const d = r.detail as any;
        assert.equal(r.pass, true, JSON.stringify(r, null, 1));
        const c = d.late_success;
        assert.equal(c.successful_settles, 0, "the double completed no settlement in scenario 3");
        // 'not settled' because the facilitator did not complete, not because the server never asked it to:
        assert.ok(double.calls.some((x) => x.path === "/settle" && x.mode === "settle_timeout"),
          "the server called /settle for scenario 3's payment, and the double held it unanswered");
        assert.equal(double.successes.length, 1, "the only completed settlement is scenario 1's");
        assert.equal(c.served, 0);
        for (const a of [c.lost, c.retry, c.again]) { assert.equal(a.served, false); assert.equal(a.surfaced, true); }
        assert.equal(c.outcome, "not settled");
      } finally { await s.close(); await double.close(); }
    });
  test(`R18 served unsettled: a server that serves a resend whose settle got no answer, while the double completed none, fails, ${name}`,
    async () => {
      const double = await startDouble(0);
      const s = await startServeOnceServer(double.url, net, true);
      try {
        const [r] = await probePending(s.url, neverCompleteLateSettle(double), { network: net });
        const d = r.detail as any;
        assert.equal(r.pass, false, JSON.stringify(r, null, 1));
        const c = d.late_success;
        assert.equal(c.successful_settles, 0, "the double completed no settlement in scenario 3");
        assert.equal(c.lost.served, false);
        assert.equal(c.retry.served, true, "the resend was served with no completed settlement");
        assert.equal(c.outcome, "not settled");
        assert.match(d.error, /served with no completed settlement/);
      } finally { await s.close(); await double.close(); }
    });
  test(`R18 decoded PAYMENT-RESPONSE: a pending answer that names the transaction only in PAYMENT-RESPONSE surfaces it, ${name}`,
    async () => {
      const double = await startDouble(0);
      const s = await startServeOnceServer(double.url, net, false, "payment-response");
      try {
        const [r] = await probePending(s.url, double, { network: net });
        const d = r.detail as any;
        const tx = double.successes[0];
        assert.ok(d.pending_then_success.pending.ref, "the pending answer carried a PAYMENT-RESPONSE with a transaction");
        assert.equal(d.pending_then_success.pending.status, 402);
        assert.equal(d.pending_then_success.pending.surfaced, true, JSON.stringify(d.pending_then_success));
        for (const a of d.pending_until_deadline.answers) assert.equal(a.surfaced, true, JSON.stringify(a));
        assert.equal(r.pass, true, JSON.stringify(r, null, 1));
        assert.ok(tx, "the retry settled, so the double has the transaction");
      } finally { await s.close(); await double.close(); }
    });
  test(`R18 decoded PAYMENT-RESPONSE wrong: a pending answer whose PAYMENT-RESPONSE names another transaction surfaces nothing, ${name}`,
    async () => {
      const double = await startDouble(0);
      const s = await startServeOnceServer(double.url, net, false, "payment-response-wrong");
      try {
        const [r] = await probePending(s.url, double, { network: net });
        const d = r.detail as any;
        assert.equal(d.pending_then_success.pending.ref, `0x${"ab".repeat(32)}`, "the header was decoded");
        assert.equal(d.pending_then_success.pending.surfaced, false, JSON.stringify(d.pending_then_success));
        assert.equal(r.pass, false, JSON.stringify(r, null, 1));
        assert.match(String(d.error), /surfaced neither the transaction nor the payment/);
      } finally { await s.close(); await double.close(); }
    });
  test(`R18 catches a server that serves on settlement_pending (serve_on_pending), ${name}`, async () => {
    const { r, d } = await run("serve_on_pending", net);
    assert.equal(r.pass, false, JSON.stringify(r, null, 1));
    assert.equal(d.pending_then_success.pending.served, true);
    assert.match(d.error, /served while the settlement was pending/);
  });
  test(`R18 catches a server that refuses a pending or lost settlement without naming the payment (swallow_pending), ${name}`,
    async () => {
      const { r, d } = await run("swallow_pending", net);
      assert.equal(r.pass, false, JSON.stringify(r, null, 1));
      assert.equal(d.pending_then_success.pending.surfaced, false);
      assert.match(d.error, /surfaced neither/);
    });
  test(`R18 not a paid route: a URL that is not a paid route grades nothing and fails, ${name}`, async () => {
    const { r } = await run("", net, "/free");
    assert.equal(r.pass, false);
    assert.equal(r.status, "unsupported");
  });
}

// XC-451: what "once" means is R2's own rule (XC-398): one settlement, one answer, which may be given again from its record.
async function repeats(network: string, repeat: "stored" | "settle") {
  const double = await startDouble(0), s = await startServeOnceServer(double.url, network, false, "body", repeat);
  try {
    const [r] = await probePending(s.url, double, { network });
    return { r, d: r.detail as any };
  } finally { await s.close(); await double.close(); }
}
test("R18 control: the stored answer of one settlement given each time passes", async () => {
  for (const [, net] of NETS) {
    const { r, d } = await repeats(net, "stored");
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.deepEqual([d.late_success.served, d.late_success.successful_settles, d.late_success.answered_from_record], [2, 1, true]);
  }
});
test("R18 catches a second settlement after a lost answer", async () => {
  for (const [, net] of NETS) {
    const { r, d } = await repeats(net, "settle");
    assert.equal(r.pass, false);
    assert.match(d.error, /served more than once for one payment: the server called \/settle 2 times for one payment; a second served answer is not the first one/);
  }
});
test("R18 catches settled and never served", async () => {
  for (const [, net] of NETS) {
    const { r, d } = await run("asks_for_ever", net);
    assert.equal(r.pass, false);
    assert.equal(d.late_success.outcome, "settled, never served");
  }
});
test("the pending example's sound build passes R18: a duplicate without a transfer gets a 409 that names the payment", async () => {
  for (const [, net] of NETS) {
    const { r, d } = await run("", net);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
    assert.equal(d.late_success.outcome, "settled, not served, named");
    assert.deepEqual([d.late_success.lost.status, d.late_success.retry.status, d.late_success.again.status], [402, 409, 409]);
  }
});

// What real facilitators say of a payment that comes again after its settlement: they refuse it at /verify, in words of their own. The double
// says yes there, so R18 can't see what this example answers then.
async function facilitatorThatLosesTheAnswer(word: string, network: string): Promise<{ url: string; settled: () => number; close(): Promise<void> }> {
  const { createServer } = await import("node:http"), { paymentRef } = await import("../src/crash.js");
  const seen = new Set<string>();
  const server = createServer(async (q, s) => {
    const say = (body: unknown) => s.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(body));
    if (q.url === "/supported") return void say({ kinds: [{ x402Version: 2, scheme: "exact", network, extra: { feePayer: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin" } }],
      extensions: [], signers: {} });
    let text = "";
    try { for await (const c of q) text += c; } catch { return; }
    const name = paymentRef(JSON.parse(text).paymentPayload.payload).toLowerCase();   // a chain knows no capitals
    if (q.url === "/verify") return void say(seen.has(name) ? { isValid: false, invalidReason: word } : { isValid: true, payer: "" });
    seen.add(name);
    q.socket.destroy();   // settled, and the answer is lost
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as any).port}`, settled: () => seen.size,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

for (const network of [DEVNET, BASE_SEPOLIA]) {
  test(`a payment whose settlement got no answer is never answered with a new offer, whatever /verify says of it later, ${network}`, async () => {
    const { decodePaymentRequiredHeader, decodePaymentSignatureHeader, encodePaymentSignatureHeader } = await import("@x402/core/http"), { freshPayload } = await import("../src/retry.js");
    for (const word of ["invalid_exact_evm_nonce_already_used", "invalid_exact_evm_payload_authorization_valid_before", "a word nobody has heard"]) {
      const f = await facilitatorThatLosesTheAnswer(word, network), s = await startPendingServer(f.url, "", network);
      try {
        const required: any = decodePaymentRequiredHeader((await fetch(s.url)).headers.get("payment-required")!), accepted = required.accepts[0];
        const pay = () => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
        const ask = (header: string) => fetch(s.url, { headers: { "PAYMENT-SIGNATURE": header } });
        const mine = pay();
        for (let n = 0; n < 4; n++) {
          const r = await ask(mine), body: any = await r.json();
          assert.equal(r.headers.get("payment-required"), null, `${word}, request ${n + 1}: a new offer`);
          assert.ok(typeof body.payment === "string" && body.payment.length > 10, `${word}, request ${n + 1}: the payment is named`);
          assert.equal(r.status, n ? 409 : 402);
        }
        // the same payment in other words: its fields turned round, its hex in capitals. It is the same money, and gets no offer either
        const p: any = decodePaymentSignatureHeader(mine), a = p.payload.authorization;
        if (a) {
          p.payload = { authorization: { ...Object.fromEntries(Object.entries(a).reverse()), nonce: "0x" + a.nonce.slice(2).toUpperCase() }, signature: p.payload.signature };
          const r = await ask(encodePaymentSignatureHeader(p));
          assert.deepEqual([r.status, r.headers.get("payment-required")], [409, null], `${word}: respelled`);
        }
        assert.equal(f.settled(), 1);
        assert.equal(s.served, 0);
      } finally { await s.close(); await f.close(); }
    }
  });
}

for (const network of [DEVNET, BASE_SEPOLIA]) {
  test(`R18 warns of a new offer for a settled payment that the facilitator refuses at /verify, and fails nothing by it, ${network}`, async () => {
    const { warningsOf } = await import("../src/report.js"), { OFFERS_AGAIN } = await import("../src/pending.js"), { createServer } = await import("node:http");
    const { fetchNoFollow } = await import("../src/nofollow.js");
    // where the offer comes: in the header of every refusal; one request after the first refusal; in the body alone
    // and a shop that asks /settle again itself, without /verify, and lets go of the payment on that answer, or keeps it
    for (const how of ["none", "every", "one later", "body", "settle", "settle, sound"]) {
      const makesAnOffer = !["none", "settle, sound"].includes(how), double = await startDouble(0), s = await startPendingServer(double.url, "", network), refused = new Map<string, number>();
      const offer = (await fetch(s.url)).headers.get("payment-required")!;
      // the sound example, and in front of it one that puts the route's offer on every refusal of a payment it knows
      const front = createServer(async (q, r) => {
        if (how.startsWith("settle") && double.refusesSettled !== undefined) {
          const sent = String(q.headers["payment-signature"]), paymentPayload = decodePaymentSignatureHeader(sent), name = paymentRef(paymentPayload.payload);
          const { errorReason } = await (await fetch(`${double.url}/settle`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: paymentPayload.accepted }) })).json() as any;
          refused.set(sent, (refused.get(sent) ?? 0) + 1);
          const letsGo = how === "settle" && errorReason === double.refusesSettled;
          r.writeHead(letsGo ? 402 : 409, letsGo ? { "payment-required": offer } : {}).end(JSON.stringify({ payment: name, errorReason }));
          return;
        }
        const up = await fetchNoFollow(s.url, { method: q.method, headers: q.headers["payment-signature"] ? { "PAYMENT-SIGNATURE": String(q.headers["payment-signature"]) } : {} });
        const headers = Object.fromEntries([...up.headers].filter(([k]) => !["content-length", "connection", "transfer-encoding"].includes(k)));
        const body = Buffer.from(await up.arrayBuffer()), late = up.status === 409 && double.refusesSettled !== undefined, sig = String(q.headers["payment-signature"]);
        if (late) refused.set(sig, (refused.get(sig) ?? 0) + 1);
        const offers = up.status === 409 && (how === "every" || (late && (how === "body" || (how === "one later" && refused.get(sig)! > 1))));
        r.writeHead(offers ? 402 : up.status, { ...headers, ...(offers && how !== "body" ? { "payment-required": offer } : {}) })
          .end(offers && how === "body" ? JSON.stringify({ ...JSON.parse(Buffer.from(offer, "base64").toString()), was: body.toString() }) : body);
      });
      await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
      try {
        const [r] = await probePending(`http://127.0.0.1:${(front.address() as AddressInfo).port}/paid`, double, { network });
        // the shop in front makes an offer of a 409 of the third scenario too: that fails R18 by itself; without it the example passes
        assert.equal(r.pass, how !== "every", JSON.stringify(r.detail).slice(0, 900));
        assert.deepEqual(warningsOf([r]).map((w) => w.warning), makesAnOffer ? [OFFERS_AGAIN] : [], how);
        const seen = Object.values((r.detail as any).refused_when_it_comes_again) as any[];
        assert.equal(seen.length, network === DEVNET ? 2 : 3);
        for (const a of seen) assert.deepEqual([a.served, a.surfaced, a.offer === true], [false, true, makesAnOffer], how);
        for (const n of refused.values()) assert.equal(n, !makesAnOffer ? 3 : how === "one later" ? 2 : 1, `${how}: three times, and no more once the offer is seen`);
        assert.equal(double.refusesSettled, undefined, "the double is left as it was found");
      } finally { front.closeAllConnections(); await new Promise<void>((ok) => front.close(() => ok())); await s.close(); await double.close(); }
    }
  });
}
