// The one list of answers that are no word on a payment, and the stand-in's own record of the payments it said no to. On loopback; nothing holds value.
import assert from "node:assert/strict";
import { test } from "node:test";
import { type Mode, startDouble } from "../src/double.js";
import { noWord, saidNo } from "../src/no-word.js";
import { freshPayload } from "../src/retry.js";
import "./test-pay-to.js";

const OFFER = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x857b06519E91e3A54538791bDbb0E22373e36b66",
  maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const payment = () => freshPayload(OFFER);

test("an error, a wait, a limit, a redirect and silence are no word on a payment; goods and a plain refusal are one", () => {
  for (const status of [0, 100, 301, 302, 307, 408, 425, 429, 500, 502, 503, 504]) assert.equal(noWord(status), true, String(status));
  for (const status of [200, 201, 204, 400, 401, 402, 403, 404, 405, 409, 410, 422, 451]) assert.equal(noWord(status), false, String(status));
  assert.deepEqual([noWord(404, { inASession: true }), noWord(402, { inASession: true })], [true, false], "in a session a 404 is an unknown session");
  assert.deepEqual([404, 410, 402, 403].map((status) => noWord(status, { paidAddress: true })), [true, false, false, false], "where something was just sold, 404 is no refusal and 410 is");
});
test("where the payment service said no to this very payment, an error behind it is a refusal, and silence is not", () => {
  for (const status of [408, 425, 429, 500, 503]) assert.equal(noWord(status, { refusedByService: true }), false, String(status));
  assert.equal(noWord(0, { refusedByService: true }), true);
});
test("the stand-in's no is known by the payment it was said to, and not by a counter", async () => {
  const d = await startDouble(0);
  const ask = async (path: string, payload: unknown, mode: Mode) => {
    d.mode = mode;
    await fetch(d.url + path, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ x402Version: 2, paymentPayload: { x402Version: 2, accepted: OFFER, payload }, paymentRequirements: OFFER }) }).then((r) => r.text()).catch(() => "");
  };
  try {
    const mine = payment(), other = payment(), since = d.noes.length;
    const behind503 = () => noWord(503, { refusedByService: saidNo(d, mine, since) });
    assert.equal(behind503(), true, "nobody asked the service");
    await ask("/verify", other, "verify_refused");
    assert.deepEqual([d.noes.length, behind503()], [since + 1, true], "it was asked about another payment, at the same moment");
    await ask("/verify", mine, "reference");
    await ask("/settle", mine, "settle_pending");
    await ask("/settle", mine, "settle_502");
    assert.equal(behind503(), true, "a yes, a wait and a broken answer are no clear no");
    await ask("/settle", mine, "settle_failed");
    assert.equal(behind503(), false, "a no of the service to this payment");
    assert.equal(saidNo(d, mine, d.noes.length), false, "a no from before it was sent again says nothing");
  } finally { await d.close(); }
});
test("each way in which the stand-in says no is on its record", async () => {
  const d = await startDouble(0);
  const ask = (path: string, payload: unknown, offer: any = OFFER) => fetch(d.url + path, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ x402Version: 2, paymentPayload: { x402Version: 2, accepted: offer, payload }, paymentRequirements: offer }) }).then((r) => r.json());
  try {
    const p = payment();
    await ask("/settle", p);
    for (const [name, arm] of [["a second /settle of one payment", () => {}], ["refusesSettled", () => { d.refusesSettled = "nonce_used"; }], ["refusesAll", () => { d.refusesAll = "invalid_signature"; }]] as const) {
      arm();
      const since = d.noes.length, said = await ask("/settle", p);
      assert.deepEqual([said.success, saidNo(d, p, since)], [false, true], name);
    }
    d.refusesAll = undefined; d.refusesSettled = undefined;
    const main = payment(), since = d.noes.length;
    assert.equal((await ask("/verify", main, { ...OFFER, network: "eip155:8453" })).isValid, false);
    assert.equal(saidNo(d, main, since), true, "a payment for a main network");
  } finally { await d.close(); }
});
