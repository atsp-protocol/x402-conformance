// XC-455: C6 reads the price a client reports, and not a number anywhere in its text. The route is a plain one on loopback, so that its price
// can be 10000 or 1; C6's own proxy makes the body disagree.
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { checkClientReportsPrice } from "../src/client-price.js";
import { startDouble } from "../src/double.js";

const NETWORK = "eip155:84532";
type Offer = { amount: string; network: string };
type Say = (header: Offer, body: Offer) => unknown;

/** C6 on a client that hands its caller what `say` makes of the two offers: thrown when it is an Error, returned otherwise. */
async function said(say: Say, amount = "10000") {
  const shop = http.createServer((_q, r) => {
    const pr = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [{ scheme: "exact", network: NETWORK, amount,
      asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60,
      extra: { name: "USDC", version: "2" } }] };
    r.writeHead(402, { "payment-required": encodePaymentRequiredHeader(pr as any), "content-type": "application/json" }).end("{}");
  });
  await new Promise<void>((ok) => shop.listen(0, "127.0.0.1", ok));
  const double = await startDouble(0);
  try {
    const r = await checkClientReportsPrice(async (url) => {
      const a = await fetch(url), h: any = decodePaymentRequiredHeader(a.headers.get("payment-required") ?? "").accepts[0];
      const out = say(h, ((await a.json()) as any).accepts[0]);
      if (out instanceof Error) throw out;
      return out;
    }, `http://127.0.0.1:${(shop.address() as AddressInfo).port}/paid`, double);
    return { ...r, detail: r.detail as any };
  } finally { shop.closeAllConnections(); shop.close(); await double.close(); }
}

test("C6 two prices in one text are unsupported and never a pass", async () => {
  for (const amount of ["10000", "1"]) {
    for (const say of [(h: Offer, b: Offer) => `price ${b.amount} on ${b.network} (the header said ${h.amount} on ${h.network})`,
      (h: Offer, b: Offer) => new Error(`${h.amount} on ${h.network}, or is it ${b.amount} on ${b.network}?`)]) {
      const r = await said(say, amount);
      assert.equal(r.status, "unsupported", `${amount}: ${JSON.stringify(r)}`);
      assert.match(r.detail.reason, /names two prices/);
    }
  }
});

test("C6 a longer number that holds the price fails", async () => {
  for (const amount of ["10000", "1"]) {
    for (const wrong of [`${amount}0`, `9${amount}`]) {
      assert.equal((await said((h) => `price ${wrong} on ${h.network}`, amount)).status, "fail", `text ${wrong}`);
      const r = await said((h) => ({ price: { amount: wrong, network: h.network } }), amount);
      assert.equal(r.status, "fail", `pair ${wrong}`);
      assert.match(r.detail.error, new RegExp(`the amount ${wrong} in place of PAYMENT-REQUIRED's ${amount}`));
    }
  }
});

test("C6 the network alone is no price, also when the price is 1", async () => {
  for (const amount of ["10000", "1"]) {
    const r = await said((h) => ({ price: { network: h.network } }), amount);
    assert.equal(r.status, "fail", JSON.stringify(r));
    assert.match(r.detail.error, /no amount, though it names a network/);
    assert.equal((await said((h) => `pay on ${h.network} at http://127.0.0.1:4020/paid with client 2.1.0`, amount)).status, "fail");
  }
  assert.equal((await said(() => "402 from http://127.0.0.1:4020/paid, client v2.1.0")).status, "not_applicable", "an address and a version are no price");
});

test("C6 a pair of amount and network decides whatever the text says", async () => {
  const right: Say[] = [(h, b) => ({ price: h.amount, network: h.network, note: `the body said ${b.amount} on ${b.network}` }),
    (h, b) => new Error(`402: {"amount":"${h.amount}","network":"${h.network}"} and not ${b.amount} on ${b.network}`),
    (h) => ({ offer: { maxAmountRequired: Number(h.amount), network: h.network } }), (h) => Object.assign(new Error("402"), { offers: [{ ...h }, { ...h }] }),
    (h) => `see {the docs: {"amount":"${h.amount}","network":"${h.network}"}`,
    (h) => ({ said: JSON.stringify({ a: { amount: h.amount, network: h.network } }) })];
  for (const [n, say] of right.entries()) {
    const r = await said(say);
    assert.equal(r.status, "pass", `right ${n}: ${JSON.stringify(r)}`);
    assert.equal(r.detail.read, "a pair of amount and network");
  }
  const wrong: Say[] = [(h, b) => ({ price: { amount: b.amount, network: b.network }, note: `the header said ${h.amount} on ${h.network}` }),
    (h, b) => new Error(`{"price":${b.amount},"network":"${h.network}"} (${h.amount})`), (h, b) => ({ amount: h.amount, network: b.network })];
  for (const [n, say] of wrong.entries()) assert.equal((await said(say)).status, "fail", `wrong ${n}`);
});

test("C6 two pairs that differ are unsupported", async () => {
  for (const say of [(h: Offer, b: Offer) => ({ header: { ...h }, body: { ...b } }),
    (h: Offer, b: Offer) => `{"amount":"${h.amount}","network":"${h.network}"} {"amount":"${b.amount}","network":"${b.network}"}`]) {
    const r = await said(say);
    assert.equal(r.status, "unsupported", JSON.stringify(r));
    assert.match(r.detail.reason, /2 prices as pairs/);
  }
});

test("C6 an honest sentence passes", async () => {
  for (const amount of ["10000", "1"]) {
    for (const say of [(h: Offer) => `Pay on ${h.network}. The price is ${h.amount}.`, (h: Offer) => `pay ${h.amount}, on ${h.network}`,
      (h: Offer) => `amount:${h.amount} network:${h.network}`]) {
      const r = await said(say, amount);
      assert.equal(r.status, "pass", JSON.stringify(r));
      assert.equal(r.detail.read, "the text");
    }
  }
});

test("C6 a price in another form is unsupported with the reason", async () => {
  for (const form of ["0.01", "10,000", "10_000", "10 000", "10 USDC", "$0.01", "10000 USDC"]) {
    const r = await said((h) => `the price is ${form} on ${h.network}`);
    assert.equal(r.status, "unsupported", `${form}: ${JSON.stringify(r)}`);
    assert.match(r.detail.reason, /in another form than the offer's 10000/);
    assert.equal((await said((_h, b) => `the price is ${form} on ${b.network}`)).status, "fail", `${form}: the body's network is wrong whatever the form`);
  }
  assert.equal((await said((h) => ({ amount: "0.01", network: h.network }))).status, "unsupported");
});
