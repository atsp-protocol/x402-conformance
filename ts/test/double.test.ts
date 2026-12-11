// XC-158: the facilitator double reports a settlement transaction with the shape of a real one, so a seller that checks
// the facilitator's settle answer for consistency accepts it. On eip155 that is 0x and 64 hex digits (bytes32); on
// Solana it is the base58 of 64 bytes, a signature's length. Everything runs on loopback and nothing is paid; the EVM
// payloads are signed by the run's throwaway key.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { HTTPFacilitatorClient, x402HTTPResourceServer, x402ResourceServer } from "@x402/core/server";
import type { HTTPAdapter } from "@x402/core/server";
import { ExactEvmScheme } from "@x402/evm/exact/server";
import { BASE_SEPOLIA, DEVNET, doubleTransaction, startDouble } from "../src/double.js";
import { freshPayload } from "../src/retry.js";

const BYTES32 = /^0x[0-9a-f]{64}$/;
const EVM_OFFER = { scheme: "exact", network: BASE_SEPOLIA, payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
  amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", maxTimeoutSeconds: 60,
  extra: { name: "USDC", version: "2" } };   // the EIP-712 domain the probes sign over (XC-157)
const SVM_OFFER = { scheme: "exact", network: DEVNET, payTo: "11111111111111111111111111111112", amount: "10000",
  asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", maxTimeoutSeconds: 60 };

/** Base58 decoding written here, apart from the double's encoder, so the test cannot agree with it by construction. */
function unbase58(s: string): Buffer {
  const alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  const out: number[] = [0];
  for (const ch of s) {
    let carry = alphabet.indexOf(ch);
    assert.ok(carry >= 0, `not base58: ${JSON.stringify(ch)} in ${s}`);
    for (let i = 0; i < out.length; i++) { carry += out[i] * 58; out[i] = carry & 0xff; carry >>= 8; }
    while (carry > 0) { out.push(carry & 0xff); carry >>= 8; }
  }
  const lead = s.length - s.replace(/^1+/, "").length;
  const body = out.reverse();
  while (body.length > 1 && body[0] === 0) body.shift();
  return Buffer.concat([Buffer.alloc(lead), s.replace(/^1+/, "") === "" ? Buffer.alloc(0) : Buffer.from(body)]);
}

/** POST /settle to the double for one payment, and return its answer's body. */
async function settle(url: string, offer: any, payload: any): Promise<any> {
  const r = await fetch(`${url}/settle`, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ x402Version: 2, paymentPayload: { x402Version: 2, accepted: offer, payload },
      paymentRequirements: offer }) });
  return r.json();
}

test("double: eip155 transaction is bytes32, the same on every /settle of one payment, different between payments", async () => {
  const double = await startDouble(0);
  try {
    const p1 = freshPayload(EVM_OFFER);
    const p2 = freshPayload(EVM_OFFER);
    const first = await settle(double.url, EVM_OFFER, p1);
    assert.equal(first.success, true, JSON.stringify(first));
    assert.match(first.transaction, BYTES32);
    assert.equal(first.network, BASE_SEPOLIA);
    // The same payment again: settle_pending answers with the transaction every time.
    double.mode = "settle_pending";
    const again = await settle(double.url, EVM_OFFER, p1);
    assert.equal(again.transaction, first.transaction);
    double.mode = "reference";
    const other = await settle(double.url, EVM_OFFER, p2);
    assert.equal(other.success, true);
    assert.match(other.transaction, BYTES32);
    assert.notEqual(other.transaction, first.transaction);
    // The probes compute the same value (R18 looks for it in a server's answer).
    assert.equal(doubleTransaction(p1), first.transaction);
    assert.deepEqual(double.successes, [first.transaction, other.transaction]);
  } finally { await double.close(); }
});

test("double: solana transaction shape is base58 of the SHA-512 of the payment's transaction (64 bytes), stable per payment", async () => {
  const double = await startDouble(0);
  try {
    const p1 = freshPayload(SVM_OFFER) as { transaction: string };
    const p2 = freshPayload(SVM_OFFER) as { transaction: string };
    const first = await settle(double.url, SVM_OFFER, p1);
    assert.equal(first.success, true, JSON.stringify(first));
    const bytes = unbase58(first.transaction);
    assert.equal(bytes.length, 64, first.transaction);
    assert.deepEqual(bytes, createHash("sha512").update(p1.transaction).digest());
    double.mode = "settle_pending";
    assert.equal((await settle(double.url, SVM_OFFER, p1)).transaction, first.transaction);
    double.mode = "reference";
    const other = await settle(double.url, SVM_OFFER, p2);
    assert.notEqual(other.transaction, first.transaction);
    assert.equal(unbase58(other.transaction).length, 64);
  } finally { await double.close(); }
});

/** A seller on @x402/core that checks the facilitator's settle answer before it serves: on eip155 the transaction must
 * be bytes32, the network the requirement's, and a payer named. Otherwise it refuses with invalid_settle_response. */
async function startConsistencySeller(facilitatorUrl: string) {
  const rs = new x402ResourceServer(new HTTPFacilitatorClient({ url: facilitatorUrl, timeoutMs: 3000 }));
  rs.register(BASE_SEPOLIA, new ExactEvmScheme());
  const accepts = { scheme: "exact", network: BASE_SEPOLIA, payTo: EVM_OFFER.payTo,
    price: { asset: EVM_OFFER.asset, amount: EVM_OFFER.amount, extra: { name: "USDC", version: "2" } } };
  const app = new x402HTTPResourceServer(rs, { "GET /paid": { accepts, description: "consistency-checking seller" } } as any);
  await app.initialize();
  const seen: any[] = [];
  const server = http.createServer(async (rq, res) => {
    const url = new URL(rq.url ?? "/", "http://127.0.0.1");
    const send = (status: number, headers: Record<string, string>, body: unknown) => {
      res.writeHead(status, { "content-type": "application/json", ...headers });
      res.end(JSON.stringify(body));
    };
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
      const s: any = await app.processSettlement(r.paymentPayload, r.paymentRequirements, r.declaredExtensions);
      seen.push(s);
      const consistent = s?.success === true && BYTES32.test(String(s.transaction))
        && s.network === r.paymentRequirements.network && !!s.payer;
      if (!consistent) return send(402, {}, { error: "invalid_settle_response", transaction: s?.transaction ?? null });
      return send(200, s.headers ?? {}, { content: "paid content", transaction: s.transaction });
    } catch (e) {
      send(500, {}, { error: String(e).slice(0, 200) });
    }
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, seen,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

test("double: a consistency-checking seller accepts the double's eip155 settle answer and serves the paid request", async () => {
  const double = await startDouble(0);
  const s = await startConsistencySeller(double.url);
  try {
    const unpaid = await fetch(s.url);
    await unpaid.arrayBuffer();
    assert.equal(unpaid.status, 402);
    const required: any = decodePaymentRequiredHeader(unpaid.headers.get("payment-required")!);
    const accepted = required.accepts.find((a: any) => a.network === BASE_SEPOLIA);
    const payload = freshPayload(accepted);
    const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
    const paid = await fetch(s.url, { headers: { "PAYMENT-SIGNATURE": sig } });
    const body: any = await paid.json();
    assert.equal(s.seen.length, 1, "the seller asked the double to settle once");
    assert.equal(paid.status, 200, `the seller refused the double's answer: ${JSON.stringify(body)}`);
    assert.match(body.transaction, BYTES32);
    assert.equal(body.transaction, doubleTransaction(payload));
  } finally { await s.close(); await double.close(); }
});
