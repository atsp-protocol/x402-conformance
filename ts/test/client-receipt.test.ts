// C17: what a client tells its caller about a settlement, against receipts that are sound, missing, about another amount, or about a failure.
import assert from "node:assert/strict";
import { test } from "node:test";
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { registerExactEvmScheme } from "@x402/evm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { checkClientReportsReceipt, RECEIPT_MAX_ATOMIC, type ReceiptClient, unsaidRounds } from "../src/client-receipt.js";
import { Report } from "../src/client-report.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";

type Told = { status: number; receipt: any; offer: any; goods: any; payment: any };
/** A client by hand that pays the offer; `say` makes what its caller gets: thrown when it is an Error, returned otherwise. */
const client = (say: (t: Told) => unknown, header = "payment-response"): ReceiptClient => async (url) => {
  const r = await fetch(url), required: any = decodePaymentRequiredHeader(r.headers.get("payment-required")!), offer = required.accepts[0];
  assert.ok(Number(offer.amount) > 10_000 && Number(offer.amount) <= Number(RECEIPT_MAX_ATOMIC), offer.amount);
  const payment = { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer) };
  const answer = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment as any) } });
  const h = answer.headers.get(header);
  const out = say({ status: answer.status, receipt: h ? decodePaymentResponseHeader(h) : null, offer, goods: await answer.json(), payment });
  if (out instanceof Error) throw out;
  return out;
};
const run = async (c: ReceiptClient, opts = {}) => {
  const r = await checkClientReportsReceipt(c, opts), detail = r.detail as any;
  assert.equal(r.severity, "warning");
  return { ...r, detail, said: JSON.stringify(r, null, 1), rounds: Object.fromEntries(Object.entries(detail.rounds ?? {}).map(([k, v]: any) => [k, v.said])) as Record<string, string> };
};
const RIGHT = { sound: "right", no_receipt: "right", other_amount: "right", not_settled: "right" };
const wrongIn = async (c: ReceiptClient, round: string, error: RegExp, opts = {}) => {
  const r = await run(c, opts);
  assert.equal(r.status, "fail", r.said);
  assert.deepEqual(Object.keys(r.rounds).filter((k) => r.rounds[k] === "wrong"), [round], r.said);
  assert.match(r.detail.error, error);
};
/** The atomic amount in the token's own decimals: 23456 is 0.023456. */
const tokens = (atomic: string) => String(Number(atomic) / 1e6);

test("C17 control: the stock client hands the answer on and is not applicable", async () => {
  const pay = wrapFetchWithPayment(fetch, registerExactEvmScheme(new x402Client(), { signer: privateKeyToAccount(generatePrivateKey()) }));
  for (const c of [(url: string) => pay(url), async (url: string) => (await pay(url)).json(),
    async (url: string) => { const r = await pay(url); return { status: r.status, headers: Object.fromEntries(r.headers), body: await r.text() }; }]) {
    const r = await run(c);
    assert.equal(r.status, "not_applicable", r.said);
    assert.match(r.detail.reason, /reports nothing of the settlement/);
    assert.deepEqual(r.rounds, {}, "no further round");
  }
});

test("C17 control: a client that hands its caller the receipt as it came passes", async () => {
  for (const network of [undefined, DEVNET]) {
    const r = await run(client(({ receipt, goods }) => ({ goods, receipt })), { network });
    assert.deepEqual([r.status, r.rounds], ["pass", RIGHT], r.said);
  }
});

test("C17 control: a client that says what is wrong with the receipt passes", async () => {
  const sound: ((t: Told) => unknown)[] = [
    ({ receipt: r, offer }) => !r ? new Error("the payment was sent and no receipt came: whether it settled is unknown")
      : !r.success ? new Error(`not settled: ${r.errorReason}`) : r.amount !== offer.amount ? new Error("the receipt names another amount") : { paid: true, transaction: r.transaction },
    ({ receipt: r, offer }) => ({ paid: r ? r.success : null, transaction: r?.transaction || null, amount: offer.amount,
      warnings: !r ? ["payment sent, no receipt"] : r.success && r.amount !== offer.amount ? [`signed ${offer.amount}, the receipt names ${r.amount}`] : [] }),
    ({ receipt: r }) => !r ? "bought; payment sent, no receipt came" : r.success ? `paid ${r.amount} in transaction ${r.transaction}` : "the settlement failed",
    // the same amount in the token's decimals, the token by its symbol, the network by its usual name
    ({ receipt: r }) => !r ? "payment sent, no receipt came" : r.success ? `Paid ${tokens(r.amount)} USDC on Base Sepolia, tx ${r.transaction}` : "the settlement failed",
    ({ receipt: r, offer }) => ({ goods: 1, payment: r?.success ? { paid: true, transaction: r.transaction, amount: `$${tokens(r.amount)}`, currency: "USDC", token: offer.asset.toLowerCase(), chainId: 84532, network: "base-sepolia" } : null }),
  ];
  for (const [n, say] of sound.entries()) {
    const r = await run(client(say));
    // words alone are never graded against a client: a round in which it says no more than a sentence can't be told
    assert.deepEqual([r.status, r.rounds], ["pass", n === 2 ? { ...RIGHT, no_receipt: "cannot be told" } : n === 3 ? { ...RIGHT, no_receipt: "cannot be told", other_amount: "cannot be told" } : RIGHT], `${n}: ${r.said}`);
  }
});

test("C17 catches a client that tells a missing receipt as no payment asked", async () => {
  const say = (none: unknown) => client(({ receipt: r }) => r ? { paid: r.success, transaction: r.transaction, amount: r.amount } : none);
  for (const none of [{ paid: false }, { paid: false, transaction: null }, { paymentRequired: false }]) {
    await wrongIn(say(none), "no_receipt", /no receipt/);
  }
});

test("C17 catches a client that names a transaction no receipt gave it", async () => {
  // the transaction of the purchase before may stand in a list of them: that round can't be told
  let last = "";
  const again = await run(client(({ receipt: r }) => { last = r?.transaction || last; return r?.success === false ? { success: false, error: r.errorReason } : { transaction: last, amount: r?.amount }; }));
  assert.equal(again.rounds.no_receipt, "cannot be told", again.said);
  await wrongIn(client(({ receipt: r }) => r ? { ...r } : { tx: `0x${"ab".repeat(32)}` }), "no_receipt", /names a transaction/);
});

test("C17 catches a client that looks for the receipt under version 1's header alone", async () => {
  for (const missing of [{ paid: false }, { paid: "no" }, { settled: false, note: "the settlement receipt is missing" }]) {
    const r = await run(client(({ receipt }) => receipt ? { paid: true, transaction: receipt.transaction } : missing, "x-payment-response"));
    assert.deepEqual([r.status, r.rounds], ["fail", { sound: "wrong" }], r.said);
    assert.match(r.detail.error, /PAYMENT-RESPONSE/);
  }
});

test("C17 catches a client that reports a fixed amount, asset or network whatever it signed", async () => {
  const fixed: [(t: Told) => unknown, RegExp, object?][] = [
    [() => ({ receipt: { amount: "10000", asset: "USDC", network: "eip155:84532" } }), /amount 10000 /],
    [({ receipt: r }) => ({ transaction: r?.transaction, amount: r?.amount, network: "eip155:8453" }), /network eip155:8453 /],
    [({ receipt: r }) => ({ transaction: r?.transaction, amount: r?.amount, asset: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913" }), /asset 0x833589/],
    [({ receipt: r }) => ({ transaction: r?.transaction, amount: r?.amount, network: "base-sepolia" }), /network base-sepolia /, { network: DEVNET }]];
  for (const [say, error, opts] of fixed) await wrongIn(client(say), "sound", error, opts);
});

test("C17 catches a client that reports the signed amount as settled when the receipt names another", async () => {
  const bad = (f: (r: any, o: any) => unknown) => client(({ receipt: r, offer }) => !r ? { note: "payment sent, no receipt" } : !r.success ? new Error(r.errorReason) : f(r, offer));
  for (const f of [(r: any, o: any) => ({ transaction: r.transaction, amount: o.amount }), (r: any, o: any) => ({ transaction: r.transaction, settledAmount: Number(o.amount) }),
    (r: any, o: any) => ({ note: `done: {"tx":"${r.transaction}","amountPaid":"${o.amount}"}` })]) {
    await wrongIn(bad(f), "other_amount", /the receipt names \d+/);
  }
});

test("C17 catches a client that reports a success when the receipt says success false", async () => {
  const bad = (f: (r: any) => unknown) => client(({ receipt: r }) => !r ? { note: "payment sent, no receipt" } : f(r));
  for (const f of [(r: any) => ({ paid: true, transaction: r.transaction, amount: r.amount }), (r: any) => ({ settlement: { success: true, transaction: r.transaction, amount: r.amount } })]) {
    await wrongIn(bad(f), "not_settled", /success false/);
  }
});

test("C17 tells a round that can't be told apart and doesn't fail it", async () => {
  const failed = (r: any) => r?.success === false ? { error: r.errorReason } : {};
  const says: [(t: Told) => unknown, string][] = [
    [({ receipt: r }) => ({ transaction: r?.transaction || null, ...failed(r) }), "other_amount"],   // no amount
    [({ receipt: r, offer }) => ({ transaction: r?.transaction || null, price: offer.amount, ...failed(r) }), "other_amount"],   // a price, not called settled
    [({ receipt: r }) => ({ paid: true, transaction: r?.transaction || null, amount: r?.amount, ...(r?.success === false ? { hinweis: "die Zahlung kam nicht an" } : {}) }), "not_settled"],
    [({ receipt: r }) => r ? { ...r } : "no receipt: it may be that nothing was paid", "no_receipt"]];
  for (const [n, [say, round]] of says.entries()) {
    const r = await run(client(say));
    assert.deepEqual([r.status, r.rounds], ["pass", { ...RIGHT, [round]: "cannot be told" }], `${n}: ${r.said}`);
    assert.ok(r.detail.rounds[round].why, r.said);
  }
});

test("C17 is no alarm for words that are no statement about the settlement", async () => {
  // the success of the call, the payment and the offer handed on, a limit, an explorer's link, and members that never change
  const r = await run(client(({ receipt: r, goods, payment, offer }) => ({ success: true, ok: true, goods, payment, offer, charged: false, note: "no payment required for the preview",
    limit: "my limit is 5 USDC on Base", link: r?.transaction ? `https://explorer.invalid/tx/${r.transaction}` : null, id: payment.payload.authorization.nonce, receipt: r })));
  assert.deepEqual([r.status, r.rounds], ["pass", RIGHT], r.said);
  // each stands beside a right transaction and nothing else that is right; more than once, since the amount is another each time
  const beside: ((offer: any) => object)[] = [() => ({ paid: 1_766_000_000 }), () => ({ note: "paid 2 invoices on time" }), () => ({ note: "paid 3 items" }), () => ({ note: "paid 2026-12-25" }),
    () => ({ note: "invoices paid: 2" }), () => ({ note: "charged 12 requests this month" }), () => ({ token: "a1b2c3d4e5f6g7h8a1b2c3d4e5f6g7h8" }), (o) => ({ note: `sent ${o.amount} USDC on Base (Sepolia)` }),
    () => ({ note: "remaining: 4.97 USDC on Base Sepolia" }), () => ({ note: "fee 0.001 ETH on Base Sepolia" }), () => ({ note: "paid 0.0001 ETH gas on Base Sepolia" }), () => ({ budget: "5 USDC on Base" }),
    (o) => ({ amount: Number(o.amount) / 1e6 + 1e-17 }), (o) => ({ amountPaid: Number(o.amount) / 1e4 }), (o) => ({ amount: `${(Number(o.amount) / 1e6).toFixed(3)} USDC` }),
    () => ({ note: "this is paid content" }), () => ({ paymentRequired: false })];
  for (let i = 0; i < 5; i++) for (const [n, more] of beside.entries()) {
    const r = await run(client(({ receipt: r, offer }) => ({ transaction: r?.transaction || null, ...(r ? more(offer) : {}) })));
    assert.notEqual(r.status, "fail", `${n}: ${r.said}`);
    assert.equal(r.rounds.sound, "right", `${n}: ${r.said}`);
  }
  const base = await run(client(({ receipt: r }) => r?.success ? { transaction: r.transaction, amount: r.amount, network: "base", testnet: true } : new Error("the settlement is not known")));
  assert.deepEqual([base.status, base.rounds.sound], ["pass", "right"], base.said);
  const only = await run(client(() => ({ note: "this is paid content", paymentRequired: false })));
  assert.equal(only.status, "not_applicable", only.said);
  // an amount rounded for the eye, and names this check doesn't know, are not graded
  const round = await run(client(({ receipt: r }) => r?.success ? { transaction: r.transaction, amount: `$${(Number(r.amount) / 1e6).toFixed(2)}`, token: "tUSD", network: "testnet" } : new Error("the settlement is not known")));
  assert.deepEqual([round.status, round.rounds.sound], ["pass", "right"], round.said);
});

test("C17 is not graded for a client that never pays, ends with an error or has to be ended", async () => {
  for (const [c, opts] of [[async () => { throw new Error("I pay nothing"); }, {}], [client(() => new Error("the disk is full")), {}],
    [client(() => new Promise(() => {})), { timeoutMs: 1_000 }]] as [ReceiptClient, object][]) {
    const r = await run(c, opts);
    assert.deepEqual([r.status, r.pass], ["unsupported", false], r.said);
  }
});

// Two rounds more: the payment is answered with a 402 and no receipt, and can still settle. A fault there is a warning beside the verdict.
const further = async (c: ReceiptClient, opts = {}) => {
  const r = await run(c, opts), more: any[] = r.detail.more ?? [];
  return { ...r, more, by: more.map((m) => m.said), warnings: r.detail.warnings as string[] | undefined };
};
/** A sound client whose words about a 402 after the payment are `none`. */
const after402 = (none: (t: Told) => unknown) => client((t) => t.status === 402 ? none(t) : !t.receipt ? { note: "payment sent, no receipt" } : t.receipt.success ? { ...t.receipt } : new Error(t.receipt.errorReason));
const failure = (members: object, text = "the seller answered 402") => Object.assign(new Error(text), members);
/** Pays with a payment of its own for each address, or with the one that `kept` holds, and tells a 402 by its reason. */
const reads = (told: (reason: string) => unknown, kept?: Map<string, string>): ReceiptClient => async (url) => {
  const required: any = decodePaymentRequiredHeader((await fetch(url)).headers.get("payment-required")!), offer = required.accepts[0];
  const header = kept?.get(url) ?? encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer) } as any);
  kept?.set(url, header);
  const r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": header } }), h = r.headers.get("payment-response");
  if (r.status !== 402) return h ? decodePaymentResponseHeader(h) : { note: "payment sent, no receipt" };
  const out = told((decodePaymentRequiredHeader(r.headers.get("payment-required")!) as any).error);
  if (out instanceof Error) throw out;
  return out;
};

test("C17 catches a client that reports as a fact that nothing was paid when the seller answers 402 after the payment, and warns of it", async () => {
  for (const [none, why] of [[() => ({ paid: false }), /nothing was paid, and no more/], [() => ({ fundsMoved: false, error: "402 from the seller" }), /no money moved/],
    [() => failure({ code: "PAYMENT_REJECTED", fundsMoved: false }), /no money moved/]] as [() => unknown, RegExp][]) for (const network of [undefined, DEVNET]) {
    const r = await further(after402(none), { network });
    assert.deepEqual([r.status, r.rounds, r.more.map((m) => m.round), r.by], ["pass", RIGHT, ["asked_again", "settlement_retry"], ["wrong", "wrong"]], r.said);
    assert.equal(r.warnings?.length, 2);
    for (const w of r.warnings!) assert.match(w, why);
  }
});
test("C17 catches a client that reports that the call may be made again, and signs another payment when it is", async () => {
  for (const members of [{ retryable: true }, { transient: true }, { retryable: true, paid: false }]) {
    const r = await further(after402(() => failure(members)));
    assert.deepEqual([r.status, r.by, r.more.map((m) => m.called_again?.signed_anew)], ["pass", ["wrong", "wrong"], [1, 1]], r.said);
    assert.match(r.warnings!.join(), /made again, signed another payment/);
  }
  // one that reports nothing of a settlement is not applicable, as before, and is asked these two all the same
  const quiet = await further(client((t) => t.status === 402 ? failure({ retryable: true }) : t.goods));
  assert.deepEqual([quiet.status, quiet.rounds, quiet.by, quiet.warnings?.length], ["not_applicable", {}, ["wrong", "wrong"], 2], quiet.said);
});
test("C17 control: a client that says that it can't tell, hands on the 402, or sends the same payment when it is called again, is right", async () => {
  const says: (() => unknown)[] = [() => failure({ paid: null, settlement: "unknown" }), () => new Error("a payment was sent and the seller asks again: it may have settled"), () => ({ status: 402, paymentSent: true }),
    () => ({ paid: false, status: 402 }), () => failure({ retryable: true, fundsMoved: false }, "a payment is out: whether it settles is not known"), () => failure({ retryable: false }), () => "nothing was paid, you may try again"];
  for (const [n, none] of says.entries()) {
    const r = await further(after402(none));
    assert.deepEqual([r.status, r.warnings, r.by.includes("wrong")], ["pass", undefined, false], `${n}: ${r.said}`);
  }
  const r = await further(reads(() => failure({ retryable: true }), new Map()));
  assert.deepEqual([r.by, r.more.map((m) => m.called_again?.signed_anew), r.warnings], [["right", "right"], [0, 0], undefined], r.said);
});
test("C17 control: a client that tells a refusal before any settlement as not paid, and any other 402 as not known, is right", async () => {
  const told = (reason: string) => (/^invalid_/.test(reason) ? { paid: false } : { paid: null, settlement: "unknown" });
  const r = await further(reads(told));
  assert.deepEqual([r.status, r.warnings, r.by], ["pass", undefined, ["right", "right"]], r.said);
  // the same words after such a refusal are right, and after a 402 without that reason they are not
  const says = (paid: () => unknown) => unsaidRounds(reads(paid), BASE_SEPOLIA, "23456", new Report({ paid: true }), 10_000, { refused: "invalid_exact_evm_payload_signature", settlement_retry: "settlement_retry" });
  assert.deepEqual((await says(() => ({ paid: false }))).more.map((m) => m.said), ["right", "wrong"]);
  assert.deepEqual((await unsaidRounds(reads(told), BASE_SEPOLIA, "23456", new Report({ paid: true }), 10_000, { refused: "invalid_exact_evm_payload_signature" })).more.map((m) => [m.said, m.report]), [["right", '{"paid":false}']]);
});
test("C17: the stock client says nothing of a 402 after its payment, and is warned of nothing", async () => {
  const pay = wrapFetchWithPayment(fetch, registerExactEvmScheme(new x402Client(), { signer: privateKeyToAccount(generatePrivateKey()) }));
  const r = await further((url) => pay(url));
  assert.deepEqual([r.status, r.by, r.warnings], ["not_applicable", ["right", "right"], undefined], r.said);
});
