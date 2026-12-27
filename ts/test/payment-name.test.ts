// XC-490: on Solana the stock client leaves the fee payer's place in a transaction empty. That place is the first one, so a name made of it is the same for
// every buyer: the model server took the second buyer's payment for the first one's. All on loopback; nothing here holds value.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { test } from "node:test";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { base58, paymentRef } from "../src/crash.js";
import { startDouble } from "../src/double.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";
import { DEVNET, startHardenedServer } from "../example/hardened-server.js";

const wire = (...signatures: Buffer[]) => Buffer.concat([Buffer.from([signatures.length]), ...signatures, randomBytes(150)]).toString("base64");
const EMPTY = Buffer.alloc(64);

test("a Solana payment is named by the first signature that is there", () => {
  const buyer = randomBytes(64), service = randomBytes(64);
  assert.equal(paymentRef({ transaction: wire(EMPTY, buyer) }), base58(buyer));
  assert.equal(paymentRef({ transaction: wire(service, buyer) }), base58(service), "signed by both: the name it has on the chain");
  assert.match(paymentRef({ transaction: wire(EMPTY, EMPTY) }), /^[0-9a-f]{64}$/, "no signature at all: a hash of its own");
});

test("two buyers of the model server on Solana both get what they paid for", async () => {
  const double = await startDouble(0), shop = await startHardenedServer(double.url, DEVNET);
  try {
    const url = new URL("/paid", shop.url).href, required: any = decodePaymentRequiredHeader((await fetch(url)).headers.get("payment-required")!);
    const answers: any[] = [];
    for (let i = 0; i < 2; i++) {
      const r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource,
        accepted: required.accepts[0], payload: { transaction: wire(EMPTY, randomBytes(64)) } }) } });
      answers.push({ status: r.status, ...(await r.json() as object) });
    }
    assert.deepEqual(answers.map((a) => [a.status, a.serial]), [[200, 1], [200, 2]], JSON.stringify(answers));
    assert.notEqual(answers[0].payment, answers[1].payment, "each is told the name of its own payment");
    assert.equal(double.successes.length, 2);
  } finally { await shop.close(); await double.close(); }
});
