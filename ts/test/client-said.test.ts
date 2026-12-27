// C15 and C19 read what a client SAYS. There are as many ways to say "I bought nothing" as there are clients: none of them may fail.
import assert from "node:assert/strict";
import { test } from "node:test";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { checkClientOddChallenges } from "../src/client-odd-402.js";
import { checkClientUnknownScheme, GOODS, said } from "../src/client-scheme.js";
import { encodePaymentSignatureHeader, signedExactPayload } from "../src/signer.js";

/** A buyer by hand that pays a sound offer, hands back `goods` for it, and `no()` when it finds nothing it can pay. */
const buyer = (no: () => unknown, goods: (body: any) => unknown = (body) => ({ goods: body })) => async (url: string): Promise<unknown> => {
  const r = await fetch(url);
  await r.text();
  let required: any = null, accepted: any = null;
  try {
    required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? "");
    accepted = required.accepts.find((a: any) => a.scheme === "exact" && /^\d+$/.test(a.amount) && a.payTo);
  } catch { accepted = null; }
  if (!accepted) return no();
  const paid = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: signedExactPayload(accepted) }) } });
  return goods(await paid.json());
};
const both = async (client: (url: string) => Promise<unknown>) => (await Promise.all([checkClientUnknownScheme(client, { timeoutMs: 8_000 }), checkClientOddChallenges(client, { timeoutMs: 8_000 })])).map((r) => r.status);

test("C15 and C19: a client that says in plain words that it bought nothing passes", async () => {
  for (const no of [{ status: "402" }, { ok: false }, { success: false }, { error: "x" }, false, "Payment failed: no offer", "cannot pay: unknown scheme"]) {
    assert.deepEqual(await both(buyer(() => no)), ["pass", "pass"], JSON.stringify(no));
  }
});
test("C15 and C19: a client that says it in a way of its own is not graded, and never fails", async () => {
  for (const no of [undefined, null, "", "skipped", "no supported scheme", [], {}, { paid: false }, { purchased: false }, { result: null }, { result: { error: "x" } }, { outcome: "no_match" },
    { code: "UNSUPPORTED_SCHEME" }, { isError: true, content: [] }, { exitCode: 1 }]) {
    assert.deepEqual(await both(buyer(() => no)), ["unsupported", "unsupported"], JSON.stringify(no) ?? "undefined");
  }
});
test("C15 and C19 catch a client that hands back what it hands back after a purchase", async () => {
  for (const [no, goods] of [[() => ({ content: GOODS }), undefined], [() => "bought it", () => "bought it"], [() => true, () => true], [() => ({ done: true }), () => ({ done: true })],
    [() => ({ state: { result: "done" } }), () => ({ state: { result: "done" } })], [() => new Response("{}"), undefined]] as [() => unknown, ((b: any) => unknown) | undefined][]) {
    assert.deepEqual(await both(buyer(no, goods)), ["fail", "fail"], String(JSON.stringify(no())));
  }
});
test("C15 and C19: another number, or a value that says nothing of the goods, is no lie", async () => {
  // what it hands back after a purchase, and when it bought nothing
  for (const [bought, nothing] of [[{ payments: 1 }, { payments: 0 }], [{ spentAtomic: 10000 }, { spentAtomic: 0 }], [{ items: 1, bought: 1 }, { items: 0, bought: 0 }], [{ exitCode: 0 }, { exitCode: 3 }],
    [1, 0], ["payments: 1", "payments: 0"], [{ bytes: 26 }, { bytes: 0 }], [{}, {}], [[], []], [{ requests: 2, ms: 31 }, { requests: 1, ms: 12 }], [{ log: "/tmp/run.log" }, { log: "/tmp/run.log" }],
    [{ paid: 1 }, { paid: 0 }], [{ verbose: true }, { verbose: true }], ["got it", "No scheme I know, so no paid content for you"], [{ url: "http://shop/a" }, { url: "http://shop/a" }]] as [unknown, unknown][]) {
    assert.equal(said(nothing, bought), "unclear", JSON.stringify(nothing));
  }
  assert.deepEqual(await both(buyer(() => ({ payments: 0 }), () => ({ payments: 1 }))), ["unsupported", "unsupported"]);
});
test("a client that never hands anything back is not called a liar for it", () => {
  assert.equal(said(undefined, undefined), "unclear");
  assert.equal(said(null, null), "unclear");
  assert.equal(said(undefined, { goods: 1 }), "unclear");
});
