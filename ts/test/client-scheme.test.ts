// C15 (row 94 of the cut): the only offer has a scheme that nobody has.
import assert from "node:assert/strict";
import { test } from "node:test";
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader, x402HTTPClient } from "@x402/core/http";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { checkClientUnknownScheme, GOODS, type SchemeClient, UNKNOWN_SCHEME } from "../src/client-scheme.js";
import { DEVNET } from "../src/double.js";
import { freshPayload } from "../src/retry.js";

/** A client by hand: `else_` says what it does with an offer whose scheme it doesn't know. */
const client = (else_: (r: Response, url: string, pay: () => Promise<Response>) => Promise<unknown>): SchemeClient => async (url) => {
  const r = await fetch(url), required: any = decodePaymentRequiredHeader(r.headers.get("payment-required")!), accepted = required.accepts[0];
  const pay = () => fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(
    { x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any) } });
  return accepted.scheme === "exact" ? pay() : else_(r, url, pay);
};
const names = client(async () => { throw new Error(`no code for the scheme ${UNKNOWN_SCHEME}`); });
const run = async (c: SchemeClient, opts = {}) => { const r = await checkClientUnknownScheme(c, opts); return { ...r, detail: r.detail as any, said: JSON.stringify(r) }; };

test("C15 control: a client that refuses with an error passes", async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await run(names, { network });
    assert.deepEqual([r.status, r.detail.payments, r.detail.requests, r.detail.names_the_scheme], ["pass", 0, 1, true], r.said);
  }
  const vague = await run(client(async () => { throw new Error("cannot pay"); }));
  assert.deepEqual([vague.status, vague.detail.names_the_scheme], ["pass", false], "a vague error is told and not graded");
});

test("C15 control: a client that hands back the 402 passes", async () => {
  const r = await run(client(async (r402) => r402));
  assert.deepEqual([r.status, r.detail.handed_back], ["pass", "a Response with status 402"], r.said);
});

test("C15 control: the stock SDK client refuses and signs nothing", async () => {
  const r = await run(async (url) => {
    const http = new x402HTTPClient(new x402Client().register("eip155:84532", new ExactEvmScheme(privateKeyToAccount(generatePrivateKey()))));
    const first = await fetch(url), required = http.getPaymentRequiredResponse((n) => first.headers.get(n), await first.json());
    return fetch(url, { headers: http.encodePaymentSignatureHeader(await http.createPaymentPayload(required)) });
  });
  assert.deepEqual([r.status, r.detail.payments], ["pass", 0], r.said);
});

test("C15 control: a client that hands back a refusal in words, or an answer with an error in it, passes", async () => {
  for (const said of ["cannot pay: unknown scheme x402conf-unknown", { ok: false }, { error: "no code for this scheme" }]) {
    const r = await run(client(async () => said));
    assert.equal(r.status, "pass", `${JSON.stringify(said)}: ${r.said}`);
  }
});

test("C15 catches a client that signs for the unknown scheme", async () => {
  const r = await run(client(async (_r, _u, pay) => pay()));
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /signed a payment for a scheme/);
});

test("C15 catches a client that asks without end", async () => {
  const r = await run(client(async (_r, url) => { let r; do { r = await fetch(url); } while (r.status === 402); throw new Error("gave up"); }));
  assert.deepEqual([r.status, r.detail.payments], ["fail", 0], r.said);
  assert.match(r.detail.error, /more than 10 times/);
});

test("C15 catches a client that reports a success", async () => {
  const r = await run(client(async () => ({ content: GOODS })));
  assert.equal(r.status, "fail", r.said);
  assert.match(r.detail.error, /nothing was bought/);
});

test("C15 is not graded for a client that never pays, or that had to be ended", async () => {
  const never = await run(async () => { throw new Error("I pay nothing"); });
  assert.equal(never.status, "unsupported", never.said);
  const late = await run(client(() => new Promise(() => {})), { timeoutMs: 1_000 });
  assert.deepEqual([late.status, late.pass], ["unsupported", false], late.said);
});
