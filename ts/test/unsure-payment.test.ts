// XC-442: once /settle has been asked and gave no yes, the hardened example makes no new offer, names the payment, and hands on no
// text of the facilitator's: not in the body, not in PAYMENT-RESPONSE, not as a transaction.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "../src/index.js";
import { signedExactPayload } from "../src/signer.js";
import { BASE_SEPOLIA, startHardenedServer } from "../example/hardened-server.js";

/** What a facilitator is asked. */
const PATHS = ["/supported", "/verify", "/settle"] as const;

/** The double, with a /settle of the test's own in front of it for as long as `own.say` is set (the SDK asks again by itself on a pending). */
async function settleSays(double: string, own: { say?: (res: http.ServerResponse) => void }) {
  const server = http.createServer(async (rq, res) => {
    const body: Buffer[] = [];
    try { for await (const chunk of rq) body.push(chunk as Buffer); } catch { return; }
    if (rq.url === "/settle" && own.say) return own.say(res);
    const path = PATHS.find((p) => p === rq.url);   // a word of this list goes on, never the request's own text
    if (!path) { res.writeHead(404); return void res.end(); }
    const r = await fetch(double + path, rq.method === "POST"
      ? { method: "POST", headers: { "content-type": "application/json" }, body: Buffer.concat(body) } : {});
    res.writeHead(r.status, { "content-type": "application/json" });
    res.end(await r.text());
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

test("the hardened example makes no new offer for an unsure payment and hands on no text of the facilitator", async () => {
  const PLANTED = "PLANTED-by-the-facilitator";
  const json = (o: object) => (res: http.ServerResponse) => { res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
  const no = (o: object) => json({ success: false, network: BASE_SEPOLIA, transaction: "", ...o });
  const hash = `0x${"ab".repeat(32)}`;
  const cases: Record<string, { say: (res: http.ServerResponse) => void; reason: string; transaction?: string }> = {
    pending: { say: no({ errorReason: "settlement_pending", transaction: hash }), reason: "settlement_pending", transaction: hash },
    "refused, with a hash": { say: no({ errorReason: "invalid_exact_evm_transaction_failed", transaction: hash }), reason: "invalid_exact_evm_transaction_failed", transaction: hash },
    lost: { say: (res) => { res.destroy(); }, reason: "not settled" },
    "a 502 page": { say: (res) => { res.writeHead(502, { "content-type": "text/html" }); res.end(`<html>${PLANTED}</html>`); }, reason: "not settled" },
    "an unknown reason": { say: no({ errorReason: PLANTED, errorMessage: PLANTED, transaction: `<b>${PLANTED}</b>` }), reason: "not settled" },
  };
  for (const [name, c] of Object.entries(cases)) {
    const double = await startDouble(0), own: { say?: typeof c.say } = { say: c.say }, front = await settleSays(double.url, own), server = await startHardenedServer(front.url, BASE_SEPOLIA);
    try {
      const required: any = decodePaymentRequiredHeader((await fetch(server.url)).headers.get("payment-required")!), accepted = required.accepts[0];
      const pay = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: signedExactPayload(accepted) } as any);
      for (const time of ["first", "again"]) {
        const r = await fetch(server.url, { headers: { "PAYMENT-SIGNATURE": pay } }), text = await r.text(), at = `${name}, ${time}`;
        const all = [text, ...[...r.headers].map(([k, v]) => `${k}: ${v} ${Buffer.from(v, "base64").toString("utf8")}`)].join("\n");
        assert.equal(r.status, 402, at);
        assert.equal(r.headers.get("payment-required"), null, `${at}: no new offer`);
        assert.equal(all.includes("PLANTED"), false, `${at}: ${all}`);
        const said = JSON.parse(text), receipt = JSON.parse(Buffer.from(r.headers.get("payment-response")!, "base64").toString("utf8"));
        assert.equal(said.error, `the payment is not final (${c.reason}); resend it`, at);
        assert.ok(said.payment, `${at}: names the payment`);
        assert.equal(said.transaction, c.transaction, at);
        assert.deepEqual([receipt.success, receipt.errorReason, receipt.transaction], [false, c.reason, c.transaction ?? ""], at);
      }
      own.say = undefined;
      const r = await fetch(server.url, { headers: { "PAYMENT-SIGNATURE": pay } });
      assert.equal(r.status, 200, `${name}: the same payment is served once /settle says yes`);
      assert.equal(double.successes.length, 1, `${name}: settled once`);
    } finally { await server.close(); await front.close(); await double.close(); }
  }
});

test("a payment that was refused for want of money took nothing: the buyer is told so and gets the offer, and no text of the facilitator", async () => {
  // The one refusal of the first /settle that is no unsure payment: the payer had no money, so nobody was charged. Held in the words of the
  // packages and of the specification alone; every other refusal stands in the test above and gets no offer.
  for (const reason of ["insufficient_funds", "invalid_exact_evm_insufficient_balance"]) {
    const own = { say: (res: http.ServerResponse) => { res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ success: false, errorReason: reason, errorMessage: "PLANTED", transaction: "", network: BASE_SEPOLIA })); } };
    const double = await startDouble(0), front = await settleSays(double.url, own), server = await startHardenedServer(front.url, BASE_SEPOLIA);
    try {
      const required: any = decodePaymentRequiredHeader((await fetch(server.url)).headers.get("payment-required")!), accepted = required.accepts[0];
      const r = await fetch(server.url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: signedExactPayload(accepted) } as any) } });
      const text = await r.text();
      assert.equal(r.status, 402, reason);
      assert.deepEqual(decodePaymentRequiredHeader(r.headers.get("payment-required")!).accepts, required.accepts, `${reason}: the offer it had`);
      assert.equal(/not final|resend/.test(text), false, `${reason}: ${text}`);
      assert.equal([text, ...[...r.headers].map(([, v]) => `${v} ${Buffer.from(v, "base64").toString("utf8")}`)].join().includes("PLANTED"), false, reason);
    } finally { await server.close(); await front.close(); await double.close(); }
  }
});
