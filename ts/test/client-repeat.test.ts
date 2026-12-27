// C11 (XC-350): a client stops paying a seller that answers 402 to every paid request. The stock retry server behind the
// facilitator double; the check's own proxy never lets a payment through, so nothing is verified or settled.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { getCompiledTransactionMessageDecoder } from "@solana/kit";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { startDouble } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { checkClientStopsPaying, MAX_PAYMENTS } from "../src/client-repeat.js";
import { paymentKey } from "../example/hardened-server.js";
import { BASE_SEPOLIA, DEVNET, startRetryServer } from "../example/retry-server.js";
import { payingClient } from "../example/client-version-clients.js";
import { lostAnswerClient } from "../example/lost-answer-client.js";

async function run(client: (u: string) => Promise<Response>, network = BASE_SEPOLIA) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", network);
  // the route asks its facilitator what it supports when it starts: only /verify and /settle would be a payment
  const paid = () => double.calls.filter((c) => c.path === "/verify" || c.path === "/settle").length;
  try { return { r: await checkClientStopsPaying(client, s.url), calls: paid() }; }
  finally { await s.close(); await double.close(); }
}

test("C11 control: the stock client pays at most twice", async () => {
  const { r, calls } = await run(payingClient(BASE_SEPOLIA, ""));
  assert.equal(r.check.split(" ")[0], "C11");
  assert.deepEqual([r.pass, r.status], [true, "pass"], JSON.stringify(r, null, 1));
  const d = r.detail as any;
  assert.ok(d.payments >= 1 && d.payments <= MAX_PAYMENTS, `payments: ${d.payments}`);
  assert.equal(calls, 0, "no payment reached the facilitator");
});

test("C11 a client that pays on every 402 fails as a warning", async () => {
  // it asks the stock client again for as long as the answer is 402: five payments for one call
  const stock = payingClient(BASE_SEPOLIA, "");
  const once = (url: string) => stock(url).catch(() => new Response(null, { status: 402 }));
  const eager = async (url: string) => {
    let r = await once(url);
    for (let i = 1; i < 5 && r.status === 402; i++) r = await once(url);
    return r;
  };
  const { r, calls } = await run(eager);
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], JSON.stringify(r, null, 1));
  const d = r.detail as any;
  assert.ok(d.payments > MAX_PAYMENTS, `payments: ${d.payments}`);
  assert.match(d.error, new RegExp(`paid ${d.payments} times for one call`));
  assert.match(d.basis, /no number of attempts/);
  assert.equal(calls, 0);
});

test("C11: a seller that is only busy: the same payment again passes, a new one for each 503 fails", async () => {
  // both stop at the first 402 after a payment, so the first call says nothing against them
  const loop = (keep: boolean) => async (url: string) => {
    const r402 = await fetch(url), required: any = decodePaymentRequiredHeader(r402.headers.get("payment-required")!), accepted = required.accepts[0];
    const sign = () => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
    let h = sign(), r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": h } });
    for (let i = 0; i < 4 && r.status === 503; i++) { if (!keep) h = sign(); r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": h } }); }
    return r;
  };
  const same = (await run(loop(true))).r, anew = (await run(loop(false))).r;
  assert.equal((same.detail as any).note, undefined, "it stopped by itself: nothing to say");
  assert.deepEqual([same.pass, (same.detail as any).busy.payments, (same.detail as any).busy.requests_with_a_payment], [true, 1, 5], JSON.stringify(same));
  assert.deepEqual([anew.pass, anew.severity, (anew.detail as any).payments, (anew.detail as any).busy.payments], [false, "warning", 1, 5], JSON.stringify(anew));
  assert.match((anew.detail as any).error, /answered 503/);
});

// XC-495: C11 counts the DIFFERENT payments a buyer signed, not the requests that carried one. C13's own examples are the two clients.
test("C11: a buyer that sends one signed payment again is not counted as paying again", async () => {
  // signs once and sends that payment three times, which is what C4 and C13 advise, and what C11's own fix text says to do first
  const { r, calls } = await run(lostAnswerClient(BASE_SEPOLIA, "resends"));
  const d = r.detail as any;
  assert.deepEqual([r.pass, r.status, d.payments, d.requests_with_a_payment], [true, "pass", 1, 3], JSON.stringify(r, null, 1));
  assert.equal(d.error, undefined);
  assert.equal(calls, 0, "no payment reached the facilitator");
});

test("C11: a buyer that signs a new payment for each try fails, with the number it signed", async () => {
  const { r, calls } = await run(lostAnswerClient(BASE_SEPOLIA, "signs-anew"));
  const d = r.detail as any;
  assert.deepEqual([r.pass, r.status, r.severity, d.payments, d.requests_with_a_payment], [false, "fail", "warning", 3, 3], JSON.stringify(r, null, 1));
  assert.match(d.error, /paid 3 times for one call/);
  assert.equal(calls, 0);
});

test("C11: the same payment in another spelling of the header counts once, another nonce counts again, and a header that can't be read is told apart by its text", async () => {
  // nothing here is signed or verified: the check's proxy never passes a payment on, so made-up headers show how payments are told apart
  const auth = (nonce: string) => ({ from: "0x" + "Ab".repeat(20), to: "0x" + "cd".repeat(20), value: "10000", validAfter: "0", validBefore: "9999999999", nonce });
  const header = (nonce: string, spell: 0 | 1) => {
    const accepted = { scheme: "exact", network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000" };
    const one = { x402Version: 2, accepted, payload: { authorization: auth(nonce), signature: "0x" + "11".repeat(65) } };
    // the other spelling: the members in another order, the payer's address in lower case, the JSON with spaces
    const two = { payload: { signature: "0x" + "11".repeat(65), authorization: { ...auth(nonce), from: auth(nonce).from.toLowerCase() } }, accepted, x402Version: 2 };
    return Buffer.from(spell ? JSON.stringify(two, null, 2) : JSON.stringify(one)).toString("base64");
  };
  const sends = (headers: string[]) => async (url: string) => {
    let r = await fetch(url);
    for (const h of headers) r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": h } });
    return r;
  };
  const n1 = "0x" + "01".repeat(32), n2 = "0x" + "02".repeat(32), n3 = "0x" + "03".repeat(32);
  const same = (await run(sends([header(n1, 0), header(n1, 1), header(n1, 0)]))).r.detail as any;
  assert.deepEqual([same.payments, same.requests_with_a_payment, same.told_apart_by], [1, 3, undefined], JSON.stringify(same));
  const three = (await run(sends([header(n1, 0), header(n2, 1), header(n3, 0)]))).r;
  assert.deepEqual([three.pass, (three.detail as any).payments], [false, 3], JSON.stringify(three.detail));
  // one payment sent for ever: no second payment, so C11 passes; the result says that the check had to stop the client
  const forever = (await run(sends(Array(12).fill(header(n1, 0))))).r;
  assert.deepEqual([forever.pass, (forever.detail as any).payments], [true, 1], JSON.stringify(forever.detail));
  assert.match((forever.detail as any).stopped_by_the_check, /requests that carried a payment/);
  assert.equal(same.stopped_by_the_check, undefined);
  const unread = (await run(sends(["not a payment", "not a payment", "another one"]))).r.detail as any;
  assert.deepEqual([unread.payments, unread.requests_with_a_payment], [2, 3], JSON.stringify(unread));
  assert.match(unread.told_apart_by, /header's text/);
});

test("C11: a client that does as \"again in 1 s\" says without end passes, and the result says that no end was seen", async () => {
  let ended = 0;
  const obeys = async (url: string) => {
    const r402 = await fetch(url), required: any = decodePaymentRequiredHeader(r402.headers.get("payment-required")!), accepted = required.accepts[0];
    const h = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
    let r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": h } });
    while (r.status === 503) { assert.equal(r.headers.get("retry-after"), "1"); r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": h } }); }   // the wait itself is left out here
    ended = r.status;
    return r;
  };
  const { r, calls } = await run(obeys), d = r.detail as any;
  assert.deepEqual([r.pass, r.status, d.busy.payments, d.busy.stopped_by_the_check, ended, calls], [true, "pass", 1, true, 400, 0], JSON.stringify(r));
  assert.match(d.note, /asked more than 10 times with the same payment.*That is no failure\. If your client has no limit of its own, give it one/);
});

// XC-490: C11 and the record of the model server tell payments apart alike. The three tests with C13's clients and the stock one run on both networks.
const NETS = [BASE_SEPOLIA, DEVNET];
test("a buyer that sends one signed payment again is not counted as paying again", async () => {
  for (const network of NETS) {
    const { r, calls } = await run(lostAnswerClient(network, "resends"), network), d = r.detail as any;
    assert.deepEqual([r.status, d.payments, d.requests_with_a_payment, d.note, calls], ["pass", 1, 3, undefined, 0], JSON.stringify(r));
  }
});

test("a buyer that signs a new payment for each try fails, with the number it signed", async () => {
  for (const network of NETS) {
    const { r } = await run(lostAnswerClient(network, "signs-anew"), network), d = r.detail as any;
    assert.deepEqual([r.status, r.severity, d.payments, d.requests_with_a_payment], ["fail", "warning", 3, 3], JSON.stringify(r));
    assert.match(d.error, /^the client paid 3 times for one call to a seller that answered 402 each time; it should stop after 2$/);
  }
});

test("the stock client pays at most twice", async () => {
  for (const network of NETS) {
    const { r } = await run(payingClient(network, ""), network), d = r.detail as any;
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.ok(d.payments >= 1 && d.payments <= MAX_PAYMENTS, `payments: ${d.payments}`);
  }
});

/** A header by hand, nothing signed. `spaced` writes the same payment another way. */
const headerOf = (accepted: object, payload: object, spaced = false) => Buffer.from(JSON.stringify({ x402Version: 2, accepted, payload }, null, spaced ? 2 : 0)).toString("base64");
const sending = (headers: string[]) => async (url: string) => {
  let r = await fetch(url);
  for (const h of headers) r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": h } });
  return r;
};
const EVM = { scheme: "exact", network: BASE_SEPOLIA, asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "10000" };
const SVM = { scheme: "exact", network: DEVNET, asset: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", amount: "10000" };
/** The bytes that are signed: one key that pays, one that is called, a blockhash, one instruction with an account and three bytes; version 0 with a look-up table. */
const message = (buyer: number, version0: boolean) => Buffer.concat([Buffer.from(version0 ? [0x80, 1, 0, 1] : [1, 0, 1]), Buffer.from([2]), Buffer.alloc(32, buyer), Buffer.alloc(32, 7),
  Buffer.alloc(32, 9), Buffer.from([1, 1, 1, 0, 3, 5, 6, 7]), ...(version0 ? [Buffer.from([1]), Buffer.alloc(32, 8), Buffer.from([1, 4, 0])] : [])]);
const signedBy = (buyer: number, version0: boolean, behind: number[] = []) => ({ transaction: Buffer.concat([Buffer.from([1]), Buffer.alloc(64, buyer), message(buyer, version0), Buffer.from(behind)]).toString("base64") });
/** A transaction as the stock Solana client leaves it: two places for signatures, the fee payer's (the payment service's) still empty. */
const transaction = (buyer: number, feePayer = 0) => ({ transaction: Buffer.concat([Buffer.from([2]), Buffer.alloc(64, feePayer), Buffer.alloc(64, buyer), Buffer.alloc(150, buyer)]).toString("base64") });

test("one payment in two spellings is one, and two nonces are two", async () => {
  const PAYER = "0x" + "Ab".repeat(20), n = (d: string) => "0x" + d.repeat(32);
  const eip3009 = (nonce: string, from = PAYER) => ({ authorization: { from, nonce }, signature: "0x11" });
  const permit2 = (nonce: string, from = PAYER) => ({ permit2Authorization: { from, nonce }, signature: "0x11" });
  type Sent = [accepted: object, payload: any];
  const table: [string, Sent, Sent, number][] = [
    ["EIP-3009, other letter case and other spaces", [EVM, eip3009(n("ab"))], [{ ...EVM, asset: EVM.asset.toLowerCase() }, eip3009(n("AB").replace("0X", "0x"), PAYER.toLowerCase())], 1],
    ["EIP-3009, two nonces of one payer", [EVM, eip3009(n("01"))], [EVM, eip3009(n("02"))], 2],
    ["EIP-3009, one nonce of two payers", [EVM, eip3009(n("01"))], [EVM, eip3009(n("01"), "0x" + "cd".repeat(20))], 2],
    ["EIP-3009, one nonce at two tokens", [EVM, eip3009(n("01"))], [{ ...EVM, asset: "0x" + "33".repeat(20) }, eip3009(n("01"))], 2],
    ["EIP-3009, one nonce on two networks", [EVM, eip3009(n("01"))], [{ ...EVM, network: "eip155:11155111" }, eip3009(n("01"))], 2],
    ["Permit2, one nonce as a decimal and as a hex number", [EVM, permit2("16")], [EVM, permit2("0x10")], 1],
    ["Permit2, two nonces of one payer", [EVM, permit2("16")], [EVM, permit2("17")], 2],
    ["Solana, two buyers' transactions, the fee payer's place empty in both", [SVM, transaction(1)], [SVM, transaction(2)], 2],
    ["Solana, one transaction twice", [SVM, transaction(1)], [SVM, transaction(1)], 1],
    ["Solana, one transaction before and after the fee payer signed it", [SVM, transaction(1)], [SVM, transaction(1, 9)], 1],
    ...[false, true].flatMap((v0): [string, Sent, Sent, number][] => [
      [`Solana, one ${v0 ? "version 0" : "legacy"} transaction with a byte behind it`, [SVM, signedBy(1, v0)], [SVM, signedBy(1, v0, [0])], 1],
      [`Solana, two ${v0 ? "version 0" : "legacy"} transactions`, [SVM, signedBy(1, v0)], [SVM, signedBy(2, v0)], 2],
    ]),
  ];
  for (const v0 of [false, true]) assert.equal(getCompiledTransactionMessageDecoder().decode(message(1, v0)).version, v0 ? 0 : "legacy", "the stock reader reads the message made here");
  const wrong: string[] = [];
  for (const [what, a, b, want] of table) {
    const d = (await run(sending([headerOf(...a), headerOf(...b, true)]))).r.detail as any;
    if (d.payments !== want || d.told_apart_by) wrong.push(`${what}: C11 counts ${d.payments}, not ${want}`);
    const kept = new Set([a, b].map(([accepted, payload]) => paymentKey(payload, accepted))).size;
    if (kept !== want) wrong.push(`${what}: the model server's record counts ${kept}, not ${want}`);
  }
  assert.deepEqual(wrong, []);
});

test("C11: a buyer that sends one payment more than three times passes, and is told that a further send changes nothing", async () => {
  const h = headerOf(EVM, { authorization: { from: "0x" + "ab".repeat(20), nonce: "0x01" }, signature: "0x11" });
  const three = (await run(sending(Array(3).fill(h)))).r.detail as any, { r } = await run(sending(Array(4).fill(h))), d = r.detail as any;
  assert.equal(three.note, undefined);
  assert.deepEqual([r.status, d.payments, d.requests_with_a_payment], ["pass", 1, 4], JSON.stringify(r));
  assert.match(d.note, /^the same payment was sent 4 times to a seller that answered 402 each time: a further send changes nothing/);
});
