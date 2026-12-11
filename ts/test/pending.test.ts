// R18, a pending, late or unanswered settlement: a server on @x402/core behind the facilitator double on loopback, on
// Solana devnet and Base Sepolia. The control ends every case explicit and reconcilable; each faulty build is caught.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { encodePaymentResponseHeader } from "@x402/core/http";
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
    pendingIn: "body" | "payment-response" | "payment-response-wrong" = "body") {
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
  const delivered = new Set<string>();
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
      if (delivered.has(key)) return send(402, {}, { error: "already delivered", payment: key });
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
      return send(200, s.headers ?? {}, { content: "paid content", serial: out.served, payment: key });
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
      const { r, d, served, double } = await run("", net);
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
      assert.equal(double.successes.length, 2, "one success per settled payment: scenario 1's and the lost one");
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
