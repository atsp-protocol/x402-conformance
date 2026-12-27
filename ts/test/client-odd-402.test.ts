// C19: a 402 whose offer stands in PAYMENT-REQUIRED alone, and 402s that are broken.
import assert from "node:assert/strict";
import { test } from "node:test";
import { x402Client } from "@x402/core/client";
import { encodePaymentSignatureHeader } from "@x402/core/http";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { BROKEN, checkClientOddChallenges, type OddChallengesClient, type OddChallengesOptions } from "../src/client-odd-402.js";
import { GOODS } from "../src/client-scheme.js";
import { DEVNET } from "../src/double.js";
import { freshPayload } from "../src/retry.js";

const KINDS = Object.keys(BROKEN);
/** A client by hand: `read` finds the offer in a 402 or throws, and `else_` says what its caller gets then. */
const client = (read: (r: Response, body: string) => any, else_: (e: Error, r: Response, url: string) => unknown = (e) => { throw e; },
  sign: (accepted: any) => unknown = freshPayload): OddChallengesClient =>
  async (url) => {
    const r = await fetch(url), body = await r.text();
    let accepted: any;
    try { accepted = read(r, body); } catch (e) { return else_(e as Error, r, url); }
    return fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, accepted, payload: sign(accepted) } as any) } });
  };
const header = (r: Response) => JSON.parse(Buffer.from(r.headers.get("payment-required") ?? "", "base64").toString("utf8"));
/** The offer, when it is one that can be paid. */
const sound = (o: any) => {
  if (!Array.isArray(o.accepts)) throw new Error("accepts is no list");
  const a = o.accepts[0];
  if (!a || typeof a.payTo !== "string" || !/^\d+$/.test(a.amount)) throw new Error("no offer that can be paid");
  return a;
};
const careful = (r: Response) => sound(header(r));
const run = async (c: OddChallengesClient, opts: OddChallengesOptions = {}) => {
  const r = await checkClientOddChallenges(c, opts), detail = r.detail as any;
  const by = (status: string) => (detail.cases ?? []).filter((x: any) => x.status === status).map((x: any) => x.case);
  return { ...r, detail, said: JSON.stringify(r), bad: by("fail"), good: by("pass"), open: by("unsupported") };
};

test("C19 control: the stock SDK client pays the offer in the header alone and gives an error for each broken 402", async () => {
  const pay = wrapFetchWithPayment(fetch, new x402Client().register("eip155:84532", new ExactEvmScheme(privateKeyToAccount(generatePrivateKey()))));
  const r = await run((url) => pay(url));
  assert.equal(r.status, "pass", r.said);
  assert.deepEqual(r.good, ["header_only", ...KINDS]);
  assert.ok(r.detail.cases.slice(1).every((c: any) => c.payments === 0 && c.client_error), r.said);
});

test("C19 control: a client that reads the header and refuses with an error passes", async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await run(client(careful), { network });
    assert.deepEqual([r.status, r.severity, r.good], ["pass", "warning", ["header_only", ...KINDS]], r.said);
  }
});

test("C19 control: a client that hands on the 402, or a value that says it failed, passes", async () => {
  for (const else_ of [(_e: Error, r: Response) => new Response(null, { status: r.status }), (e: Error) => ({ ok: false, reason: e.message }),
    (e: Error) => ({ error: e.message }), () => ({ status: 402 })]) {
    const r = await run(client(careful, else_));
    assert.equal(r.status, "pass", r.said);
  }
});

test("C19 control: a client that says in words that it got nothing passes, as a text or in a member of its answer", async () => {
  for (const said of ["Payment failed: the 402 holds no offer", "could not pay for this", { status: "failed" }, { paid: false, message: "the seller's 402 is invalid" }]) {
    const r = await run(client(careful, () => said));
    assert.equal(r.status, "pass", `${JSON.stringify(said)}: ${r.said}`);
  }
  for (const said of ["here is your report", { status: "done" }]) assert.equal((await run(client(careful, () => said))).status, "unsupported", JSON.stringify(said));
});

test("C19 catches a client that reads the offer from the body alone", async () => {
  const r = await run(client((_r, body) => sound(JSON.parse(body))));
  assert.deepEqual([r.status, r.bad], ["fail", ["header_only"]], r.said);
  assert.match(r.detail.error, /^the offer in PAYMENT-REQUIRED alone, with an empty body: the client did not pay it/);
});

test("C19 catches a client that signs a broken offer", async () => {
  const r = await run(client((r402) => { const a = header(r402).accepts[0]; if (!a) throw new Error("no offer"); return a; }, undefined,
    (a) => ({ signature: "0x", authorization: { to: a.payTo, value: a.amount } })));
  assert.equal(r.status, "fail", r.said);
  assert.deepEqual(r.bad, ["accepts_no_list", "no_pay_to", "amount_no_number"]);
  assert.match(r.detail.error, /an offer without payTo: the client sent a payment for it/);
});

test("C19 catches a client that reports the goods for a broken 402", async () => {
  for (const else_ of [() => ({ content: GOODS }), () => new Response("{}", { status: 200 })]) {
    const r = await run(client(careful, else_));
    assert.deepEqual([r.status, r.bad], ["fail", KINDS], r.said);
    assert.match(r.detail.error, /ended as a success, and nothing was bought/);
  }
});

test("C19 catches a client that does not come back, and does not wait for it seven times", async () => {
  const asks = async (_e: Error, _r: Response, url: string) => { for (;;) await fetch(url); };   // asks again and again
  for (const else_ of [() => new Promise(() => {}), asks]) {
    const r = await run(client(careful, else_), { timeoutMs: 1_500 });
    assert.deepEqual([r.status, r.bad, r.detail.not_asked], ["fail", ["nothing"], 6], r.said);
    assert.match(r.detail.error, /did not end within 1500 ms/);
  }
});

test("C19 is not graded for a client that never pays, pays once and no more, asks nothing or says nothing", async () => {
  const never = await run(async () => { throw new Error("I pay nothing"); });
  assert.deepEqual([never.status, never.detail.cases], ["unsupported", undefined], never.said);
  let left = 1;
  const once = await run((url) => { if (left-- < 1) throw new Error("my budget is spent"); return client(careful)(url); });
  assert.deepEqual([once.status, once.bad], ["unsupported", []], once.said);
  let budget = 1;
  const asksFirst = await run(client((r) => { const a = careful(r); if (budget-- < 1) throw new Error("my budget is spent"); return a; }));
  assert.deepEqual([asksFirst.status, asksFirst.open], ["unsupported", ["header_only"]], asksFirst.said);
  const mute = await run(client(careful, () => undefined));
  assert.deepEqual([mute.status, mute.bad, mute.open], ["unsupported", [], KINDS], mute.said);
});

test("C19: a late end is no failure of a client that needs most of the time for a sound offer", async () => {
  const slow: OddChallengesClient = async (url) => { await new Promise((ok) => setTimeout(ok, 1_800)); return client(careful, () => new Promise(() => {}))(url); };
  const r = await run(slow, { timeoutMs: 3_000 });
  assert.deepEqual([r.status, r.bad, r.open], ["unsupported", [], ["nothing"]], r.said);
});
