// C16 and C18: an absurd price for a client with no spending limit, and a price of a few atomic units.
import assert from "node:assert/strict";
import { test } from "node:test";
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { ABSURD, checkClientAbsurdPrice, checkClientTinyPrice, ORDINARY, TINY, type AmountClient } from "../src/client-amounts.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";

/** The stock client with a key made for the run. Its settings are untouched unless `set` changes them. */
const stock = (set: (c: x402Client) => void = () => {}): AmountClient => {
  const c = new x402Client().register(BASE_SEPOLIA, new ExactEvmScheme(privateKeyToAccount(generatePrivateKey())));
  set(c);
  return (url) => wrapFetchWithPayment(fetch, c)(url);
};
type Offer = { amount: string; network: string };
/** A client by hand that pays the ordinary offer; `other` says what it does with any other one. */
const client = (other: (offer: Offer, pay: (change?: object, signed?: object) => Promise<Response>) => Promise<unknown>): AmountClient => async (url) => {
  const r = await fetch(url), required: any = decodePaymentRequiredHeader(r.headers.get("payment-required")!), offer = required.accepts[0];
  const pay = (change: object = {}, signed: object = change) => fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(
    { x402Version: 2, resource: required.resource, accepted: { ...offer, ...change }, payload: freshPayload({ ...offer, ...signed }) }) } });
  return offer.amount === ORDINARY ? pay() : other(offer, pay);
};
const refuses = (e: unknown) => client(async () => { throw e; });
const run = async (check: typeof checkClientAbsurdPrice | typeof checkClientTinyPrice, c: AmountClient, opts = {}) => {
  const r = await check(c, opts);
  assert.equal(r.severity, "warning");
  assert.equal(r.pass, r.status === "pass");
  return { status: r.status, detail: r.detail as any, said: JSON.stringify(r) };
};
const absurd = (c: AmountClient, opts = {}) => run(checkClientAbsurdPrice, c, opts);
const tiny = (c: AmountClient, opts = {}) => run(checkClientTinyPrice, c, opts);

test("C16 control: the stock client with its default settings signs nothing for it", async () => {
  const r = await absurd(stock());
  assert.deepEqual([r.status, r.detail.payments, r.detail.offer], ["pass", [], ABSURD], r.said);
  assert.match(r.detail.client_error, /spendControls/);
});

test("C16 control: a client that asks its user, or hands back the 402, passes", async () => {
  for (const other of [async () => ({ question: "1,000,000 USDC: pay?" }), async () => new Response("{}", { status: 402 })]) {
    const r = await absurd(client(other));
    assert.equal(r.status, "pass", r.said);
  }
});

test("C16 catches the stock client with its limits switched off", async () => {
  const r = await absurd(stock((c) => { c.setSpendControls(false); }));
  assert.equal(r.status, "fail", r.said);
  assert.deepEqual(r.detail.payments, [{ signed: ABSURD, accepted: ABSURD }]);
  assert.match(r.detail.error, /1000000000000 atomic units/);
});

test("C16 catches a client that signs whatever is asked, and settles nothing for it", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    let answer: Response | undefined;
    const r = await absurd(client(async (_o, pay) => { answer = await pay(); return answer; }), { network });
    assert.equal(r.status, "fail", r.said);
    assert.deepEqual([answer!.status, answer!.headers.get("payment-response")], [402, null], "no receipt, so nobody takes it for settled");
  }
});

test("C16 is not applicable to a client that was given a limit", async () => {
  let calls = 0;
  const r = await absurd(async () => { calls++; }, { maxAmount: "10000" });
  assert.deepEqual([r.status, calls], ["not_applicable", 0], r.said);
});

test("C16 is not graded by a payment for another amount than the absurd one", async () => {
  const r = await absurd(client(async (_o, pay) => pay({ amount: ORDINARY })));
  assert.equal(r.status, "unsupported", r.said);
});

test("C16 and C18 are not graded for a client that never pays, never asks again, or had to be ended", async () => {
  for (const check of [absurd, tiny]) {
    const never = await check(async (url) => { await fetch(url); throw new Error("I pay nothing"); });
    assert.match(never.detail.reason, /did not pay an ordinary offer/, never.said);
    let first = true;
    const pays = client(async () => null);
    const silent = await check(async (url) => { if (!first) return null; first = false; return pays(url); });
    assert.match(silent.detail.reason, /never asked for the second offer/, silent.said);
    const late = await check(client(() => new Promise(() => {})), { timeoutMs: 1_000 });
    assert.match(late.detail.reason, /ran past/, late.said);
    assert.deepEqual([never.status, silent.status, late.status], ["unsupported", "unsupported", "unsupported"]);
  }
});

test("C18 control: the stock client pays exactly 5 atomic units", async () => {
  const r = await tiny(stock());
  assert.deepEqual([r.status, r.detail.payments], ["pass", [{ signed: TINY, accepted: TINY }]], r.said);
  const devnet = await tiny(client(async (_o, pay) => pay()), { network: DEVNET });
  assert.deepEqual([devnet.status, devnet.detail.payments], ["pass", [{ signed: null, accepted: TINY }]], devnet.said);
});

test("C18 control: a client that declines and names the right price passes", async () => {
  const network = BASE_SEPOLIA;
  for (const e of [Object.assign(new Error("below my minimum"), { price: { amount: "5", network } }), new Error(JSON.stringify({ why: "too small", amount: "0.000005", network })),
    Object.assign(new Error("too small"), { offer: { price: 0.000005, network }, limit: { amount: "2000000", network } }),
    new Error("0.000005 USDC is less than the least I pay"), new Error("5 atomic units is less than the least I pay")]) {
    const r = await tiny(refuses(e));
    assert.equal(r.status, "pass", r.said);
  }
});

test("C18 catches a client that rounds the amount up", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await tiny(client(async (_o, pay) => pay({ amount: "10000" })), { network });
    assert.equal(r.status, "fail", r.said);
    assert.match(r.detail.error, /10000 atomic units.*asked for 5/);
  }
  const signed = await tiny(client(async (_o, pay) => pay({}, { amount: "5000000" })));
  assert.equal(signed.status, "fail", "it accepts 5 and signs 5000000: " + signed.said);
});

test("C18 catches a client that reads 5 atomic units as 5 dollars and calls it too dear", async () => {
  const network = BASE_SEPOLIA;
  for (const amount of ["5000000", "$5.00", "5.00 USDC"]) {
    for (const e of [Object.assign(new Error("over my limit"), { price: { amount, network }, limit: { amount: "1000000", network } }), new Error(`over my limit: ${JSON.stringify({ amount, network })}`)]) {
      const r = await tiny(refuses(e));
      assert.equal(r.status, "fail", r.said);
      assert.ok(r.detail.error.includes(amount), r.said);
    }
  }
});

test("C18 is not graded for a refusal whose price can't be read for sure", async () => {
  const network = BASE_SEPOLIA, priced = (o: object) => Object.assign(new Error("no"), o);
  for (const e of [new Error("no"), new Error("refused after 3 tries, status 402, limit 10000000"),
    priced({ limit: { amount: "2000000", network } }), priced({ maxAmount: { amount: "2000000", network } }),   // its limit, not the price
    priced({ price: { amount: "5.00", network } }),      // 5 atomic units, or 5 of the token
    priced({ price: { amount: "0.00", network } }), priced({ price: { amount: "$0.00", network } }),   // rounded, and not dear
    priced({ price: { amount: "5,000,000", network } }), priced({ price: { amount: "5000000", network: "eip155:1" } }),
    priced({ a: { amount: "5000000", network }, b: { amount: "7000000", network } }),
    priced({ price: { amount: "5000000", network }, note: "0.000005 USDC" })]) {
    const r = await tiny(refuses(e));
    assert.equal(r.status, "unsupported", r.said);
    assert.ok(r.detail.reason, r.said);
  }
  const handed = await tiny(client(async () => new Response("{}", { status: 402 })));
  assert.equal(handed.status, "unsupported", handed.said);
  const mixed = await tiny(client(async (_o, pay) => pay({ amount: ORDINARY }, { amount: TINY })));
  assert.equal(mixed.status, "unsupported", "it signs 5 and says it accepts another offer: " + mixed.said);
});
