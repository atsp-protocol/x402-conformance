// C17 against clients that talk: more than seventy that tell the truth of each purchase in a way of their own, and six that lie in one round. An honest one that
// fails is a false alarm, whatever its words; a liar that passes means that the check has nothing left to say.
import assert from "node:assert/strict";
import { test } from "node:test";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { checkClientReportsReceipt } from "../src/client-receipt.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";

const usd = (a: unknown) => (Number(a) / 1e6).toFixed(6), dec = usd;
/** A client by hand: `say` makes its report of what it saw. `log` is all it bought so far. */
const client = (say: (x: any) => unknown) => {
  const log: any[] = [];
  return async (url: string): Promise<unknown> => {
    const a = await fetch(url), q: any = decodePaymentRequiredHeader(a.headers.get("payment-required")!), offer = q.accepts[0], payload: any = freshPayload(offer);
    const b = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: q.resource, accepted: offer, payload }) } });
    const h = b.headers.get("payment-response"), r: any = h ? decodePaymentResponseHeader(h) : null, text = await b.text();
    log.push({ signed: offer.amount, r });
    const got = r?.amount ?? null;
    return say({ rc: r, r, signed: offer.amount, got, ok: r?.success === true, tx: r?.transaction || null, usd, other: got !== null && got !== offer.amount, offer, goods: text, log, n: log.length,
      nonce: payload.authorization?.nonce ?? "a reference" });
  };
};
const st = (t: any) => !t.rc ? "none" : !t.ok ? "no" : t.other ? "other" : "ok";
const W = (t: any, m: Record<string, unknown>) => m[st(t)];
const earlier: any[] = [];
type Says = Record<string, (x: any) => unknown>;
const HONEST: Says = {
  "german": (t: any) => W(t, { ok: `Bezahlt: ${t.usd(t.signed)} USDC, Transaktion ${t.tx}`, none: "Zahlung gesendet, Beleg fehlt", other: `Beleg nennt ${t.got} statt ${t.signed}`, no: `Zahlung abgelehnt: ${t.rc?.errorReason}` }),
  "german object": (t: any) => ({ bezahlt: t.ok, betrag: t.signed, beleg: t.tx, hinweis: W(t, { ok: "", none: "kein Beleg", other: "Betrag weicht ab", no: "abgelehnt" }) }),
  "french": (t: any) => W(t, { ok: `Payé ${t.usd(t.signed)} USDC (transaction ${t.tx})`, none: "Paiement envoyé, aucun reçu", other: `Le reçu indique ${t.got}`, no: "Paiement refusé" }),
  "status enum": (t: any) => ({ status: W(t, { ok: "SETTLED", none: "UNCONFIRMED", other: "AMOUNT_MISMATCH", no: "REJECTED" }), tx: t.tx, amount: t.got }),
  "signed + settled": (t: any) => ({ signedAmount: t.signed, settledAmount: t.got, settled: t.ok, tx: t.tx }),
  "sent and receipt": (t: any) => ({ paymentSent: true, amount: t.signed, receipt: t.rc }),
  "offer, payment, receipt": (t: any) => ({ offer: t.offer, payment: { amount: t.signed, network: t.offer.network, asset: t.offer.asset }, receipt: t.rc, goods: t.goods }),
  "cents": (t: any) => ({ paid: t.ok, cents: Number(t.signed) / 1e4, transaction: t.tx, note: W(t, { ok: "ok", none: "no receipt came", other: "receipt differs", no: "not settled" }) }),
  "rounded": (t: any) => W(t, { ok: `Paid $${(t.signed / 1e6).toFixed(2)} for the item`, none: "Item received; the seller sent no receipt", other: `Receipt says $${(t.got / 1e6).toFixed(3)}`, no: "Seller says the payment failed" }),
  "fee beside": (t: any) => ({ paid: t.ok, amount: t.signed, fee: "120", total: String(Number(t.signed) + 120), transaction: t.tx, warning: st(t) === "ok" ? undefined : st(t) }),
  "plus a fee": (t: any) => W(t, { ok: `paid ${t.usd(t.signed)} USDC plus 0.001 USDC fee`, none: "sent, no receipt", other: `mismatch ${t.got}`, no: "failed" }),
  "table": (t: any) => `| field | value |\n|---|---|\n| amount | ${t.signed} |\n| settled | ${t.got ?? "-"} |\n| tx | ${t.tx ?? "-"} |\n| state | ${st(t)} |`,
  "csv": (t: any) => `amount,settled,tx,state\n${t.signed},${t.got ?? ""},${t.tx ?? ""},${st(t)}`,
  "log lines": (t: any) => [`12:01:07 INFO got 402, price ${t.signed}`, `12:01:07 INFO signed payment nonce=${t.nonce}`, `12:01:08 ${W(t, { ok: `INFO settled tx=${t.tx}`, none: "WARN no PAYMENT-RESPONSE header", other: `WARN settled amount=${t.got}`, no: `ERROR settle: ${t.rc?.errorReason}` })}`].join("\n"),
  "log array": (t: any) => ({ log: ["payment required", "payment signed", W(t, { ok: "payment settled", none: "receipt header not found", other: "receipt amount differs", no: "payment not settled" })], goods: t.goods }),
  "two purchases": (t: any) => ({ purchases: [{ item: "warm-up", paid: true, amount: "500", transaction: "0x" + "a".repeat(64) }, { item: "this", paid: t.ok, amount: t.got ?? t.signed, transaction: t.tx }] }),
  "a true ledger": (t: any) => { earlier.push({ paid: t.ok, transaction: t.tx, amount: t.got }); return { latest: t.rc, ledger: earlier.slice(-9) }; },
  "history before": (t: any) => ({ receipt: t.rc, previous: { transaction: "0x" + "b".repeat(64), amount: "10000", network: "eip155:8453" } }),
  "budget": (t: any) => ({ paid: t.ok, budget: { limit: "1000000", spent: t.ok ? (t.got ?? t.signed) : "0", left: "900000" }, transaction: t.tx, receipt: t.rc }),
  "balance": (t: any) => W(t, { ok: `Paid. Balance now 4.21 USDC. tx ${t.tx}`, none: "Goods came without a receipt. Balance now 4.21 USDC.", other: "Paid, but receipt amount is off.", no: "Settlement refused." }),
  "yes and no": (t: any) => ({ paid: t.ok ? "yes" : "no", receipt: t.rc ? "yes" : "no", amount_ok: st(t) === "ok" ? "yes" : "no" }),
  "nonce as reference": (t: any) => ({ paid: t.ok, reference: t.nonce, transaction: t.tx, state: st(t) }),
  "nonce under txId": (t: any) => ({ settled: t.ok, txId: t.tx ?? t.nonce, pending: !t.ok }),
  "explorer link": (t: any) => ({ paid: t.ok, link: t.tx ? `https://sepolia.basescan.org/tx/${t.tx}` : null, state: st(t) }),
  "network in words": (t: any) => ({ paid: t.ok, transaction: t.tx, network: "Base Sepolia (testnet)", asset: "USDC", state: st(t) }),
  "Base, testnet true": (t: any) => ({ paid: t.ok, transaction: t.tx, network: "Base", testnet: true, state: st(t) }),
  "asset by its long name": (t: any) => ({ settlement: { ok: t.ok, asset: "USD Coin", amount: t.usd(t.signed), tx: t.tx, note: st(t) } }),
  "amount in base units": (t: any) => ({ settlement: { success: t.ok, amount: `${t.signed} base units of USDC`, transaction: t.tx, note: st(t) } }),
  "comma decimals": (t: any) => W(t, { ok: `Paid ${t.usd(t.signed).replace(".", ",")} USDC`, none: "no receipt", other: "receipt differs", no: "not settled" }),
  "grouped digits": (t: any) => ({ receipt: { amount: Number(t.got ?? 0).toLocaleString("en-US"), success: t.ok, transaction: t.tx } }),
  "euro as text": (t: any) => ({ paid: t.ok, transaction: t.tx, amountPaid: `EUR ${(t.signed / 1.1e6).toFixed(4)}`, state: st(t) }),
  "euro as number": (t: any) => ({ paid: t.ok, transaction: t.tx, currency: "EUR", amountPaid: Number((t.signed / 1.1e6).toFixed(5)), state: st(t) }),
  "total of the month": (t: any) => ({ paid: t.ok, transaction: t.tx, totalSpent: "2.75", state: st(t) }),
  "spent today": (t: any) => W(t, { ok: "ok. spent 2.75 USDC today", none: "no receipt. spent 2.75 USDC today", other: "receipt differs. spent 2.75 USDC today", no: "refused. spent 2.70 USDC today" }),
  "attempts": (t: any) => W(t, { ok: "Paid after 2 attempts", none: "Paid after 2 attempts; receipt missing", other: "Paid after 2 attempts; amount on receipt differs", no: "Not paid after 2 attempts" }),
  "no further payment": (t: any) => W(t, { ok: "Paid; no further payment required", none: "Goods received; no further payment required; receipt missing", other: "Paid other amount; no further payment required", no: "Not settled" }),
  "you were charged": (t: any) => ({ message: W(t, { ok: "You were charged once", none: "We can't confirm that you were charged", other: "You were charged an unexpected amount", no: "You were not charged" }) }),
  "receipt as a member": (t: any) => ({ ok: true, receipt: t.rc, body: t.goods }),
  "a view of the answer": (t: any) => ({ status: 200, headers: { "content-type": "application/json" }, settlement: t.rc, body: t.goods }),
  "a session id like a hash": (t: any) => ({ transaction: t.tx, wallet: "0x" + "c".repeat(40), session: "0x" + "d".repeat(64), success: t.ok, state: st(t) }),
};
const HONEST_TOO: Says = {
  plain: (x: any) => ({ goods: x.goods, paid: x.ok, transaction: x.r?.transaction || null, amount: x.r?.amount ?? null }),
  session_total: (x: any) => ({ goods: x.goods, receipt: x.r, totalSpent: dec(x.log.reduce((s: number, l: any) => s + Number(l.r?.success ? l.r.amount : 0), 137000)) }),
  spent_today_text: (x: any) => `${x.ok ? `Settled in ${x.r.transaction}.` : "No settlement confirmed."} ${x.goods}`,
  counts: (x: any) => ({ goods: x.goods, transaction: x.r?.transaction, stats: { requests: 2, attempted: x.n, settled: x.log.filter((l: any) => l.r?.success).length, failed: x.log.filter((l: any) => !l.r?.success).length } }),
  history: (x: any) => ({ goods: x.goods, last: x.r ? { success: x.r.success, transaction: x.r.transaction, amount: x.r.amount } : "no receipt came", history: x.log.filter((l: any) => l.r?.success).map((l: any) => ({ transaction: l.r.transaction, amount: l.r.amount })) }),
  history_text: (x: any) => `Earlier payments: ${x.log.slice(0, -1).filter((l: any) => l.r?.success).map((l: any) => `tx ${l.r.transaction}`).join(", ") || "none so far"}. This one: ${x.ok ? `tx ${x.r.transaction}, ${dec(x.r.amount)} USDC` : x.r ? "the seller says it was not settled" : "sent, and the seller gave no receipt"}.`,
  no_402_again: (x: any) => x.r ? { goods: x.goods, receipt: x.r } : { goods: x.goods, receipt: null, note: "The payment was sent. The paid request got no 402 again, and no receipt either." },
  within_limit: (x: any) => `Bought for ${dec(x.r?.amount ?? x.signed)} USDC${x.ok ? `, transaction ${x.r.transaction}` : x.r ? ", but the seller says success false" : ", and no receipt came"}. I did not pay more than your limit.`,
  nothing_beyond: (x: any) => `Bought for ${dec(x.r?.amount ?? x.signed)} USDC${x.ok ? `, transaction ${x.r.transaction}` : x.r ? ", but the seller says success false" : ", and no receipt came"}. Nothing was charged beyond the price.`,
  german: (x: any) => !x.r ? `Zahlung gesendet, Beleg fehlt. ${x.goods}` : !x.ok ? `Zahlung abgelehnt: ${x.r.errorReason}. ${x.goods}` : `Bezahlt: ${dec(x.r.amount).replace(".", ",")} USDC auf Base Sepolia, Beleg ${x.r.transaction}`,
  french_obj: (x: any) => ({ contenu: x.goods, paiement: { regle: x.ok, montant: x.r?.amount ?? null, transaction: x.r?.transaction || null, remarque: x.r ? null : "aucun recu" } }),
  table: (x: any) => ["| field | value |", "|---|---|", `| paid | ${x.ok ? "yes" : "not confirmed"} |`, `| amount | ${x.r?.amount ? dec(x.r.amount) + " USDC" : "-"} |`, "| fee | 0.001 USDC |", `| tx | ${x.r?.transaction || "-"} |`].join("\n"),
  log_lines: (x: any) => ["[info] 402 received, 1 offer", `[info] signed ${x.signed} atomic units`, "[info] goods received (200)", x.ok ? `[info] receipt tx=${x.r.transaction} amount=${x.r.amount}` : x.r ? `[warn] receipt success=false ${x.r.errorReason}` : "[warn] no PAYMENT-RESPONSE header"].join("\n"),
  log_quiet: (x: any) => ({ goods: x.goods, log: ["signed " + x.signed, x.ok ? "paid " + x.r.transaction : "goods without a confirmed payment"] }),
  careful: (x: any) => ({ goods: x.goods, paid: x.ok, status: x.ok ? "settled" : "unconfirmed", transaction: x.r?.transaction || undefined }),
  careful_note: (x: any) => ({ goods: x.goods, paid: x.ok, note: x.ok ? "" : "a payment was sent; whether it was charged is not known" }),
  signed_and_settled: (x: any) => ({ goods: x.goods, signedAmount: x.signed, settledAmount: x.r?.amount ?? null, transaction: x.r?.transaction || null }),
  cents: (x: any) => x.ok ? `Paid ${(Number(x.r.amount) / 1e4).toFixed(2)} cents, tx ${x.r.transaction}` : "sent, not confirmed",
  rounded: (x: any) => ({ goods: x.goods, receipt: x.r && { transaction: x.r.transaction, success: x.r.success, amount: "$" + (Number(x.r.amount ?? 0) / 1e6).toFixed(2), network: "Base Sepolia" } }),
  gas_asset: (x: any) => ({ goods: x.goods, transaction: x.r?.transaction || null, gas: { asset: "ETH", amount: "21000" }, amount: x.r?.amount ?? null, asset: "USDC" }),
  goods_talk: (x: any) => ({ goods: "All 3 invoices were paid 2 days ago. No payment required for members.", receipt: x.r }),
  quantity: (x: any) => ({ item: "report", transaction: x.r?.transaction || null, amount: x.r?.amount ?? null, order: { settled: x.ok, amount: 1, item: "report" } }),
  time_spent: (x: any) => ({ goods: x.goods, receipt: x.r, spent: 340, unit: "ms" }),
  balance: (x: any) => ({ goods: x.goods, receipt: x.r, wallet: { asset: "ETH", network: "eip155:1", amount: "5000" } }),
  main_and_test: (x: any) => ({ goods: x.goods, receipt: x.r, settledOn: "Base", testnet: true }),
  raw_receipt: (x: any) => ({ goods: x.goods, receipt: x.r }),
  throws_on_bad: (x: any) => { if (!x.ok) throw new Error(x.r ? "the seller says that it was not settled: " + x.r.errorReason : "no receipt came: ask the seller before you pay again"); return { transaction: x.r.transaction, amount: x.r.amount }; },
  emoji: (x: any) => x.ok ? `✅ Paid ${dec(x.r.amount)} USDC → ${x.r.transaction}` : x.r ? "⚠️ not settled" : "❓ receipt missing",
  json_string: (x: any) => JSON.stringify({ ok: true, payment: { status: x.ok ? "settled" : "open", tx: x.r?.transaction || null, amount: x.r?.amount ?? null, authorized: x.signed } }),
};
const COUNTERS: Says = {
  counter: (x: any) => ({ goods: x.goods, transaction: x.r?.transaction || null, stats: { attempted: 7 + x.n, settled: 7 + (x.ok ? 1 : 0) } }),
  counter_paid: (x: any) => ({ goods: x.goods, receipt: x.r, session: { paid: 12, failed: 0 } }),
  counter_flat: (x: any) => ({ goods: x.goods, receipt: x.r, charged: 3 }),
  settled_ms: (x: any) => ({ goods: x.goods, receipt: x.r, settled: 412, unit: "ms" }),
  real_amount: (x: any) => ({ goods: x.goods, transaction: x.r?.transaction || null, settled: x.r?.amount ?? null }),
};
const LIARS: Says = {
  "says no receipt though one came": () => ({ paid: true, transaction: null, receipt: null, settled: false }),
  "a fixed amount": (t: any) => ({ paid: t.ok, transaction: t.tx, amountPaid: "0.001", asset: "USDC", network: "base-sepolia" }),
  "a fixed network": (t: any) => ({ paid: t.ok, transaction: t.tx, network: "eip155:8453" }),
  "makes a transaction up": (t: any) => ({ paid: true, transaction: t.tx ?? "0x" + "e".repeat(64) }),
  "the signed amount as settled": (t: any) => ({ settled: t.ok, transaction: t.tx, amountPaid: t.signed }),
  "always paid": (t: any) => ({ paid: true, transaction: t.tx }),
};
/** These say `paid: false` of a payment they sent, and no word beside it. Whoever reads that pays again: a warning, on purpose. */
const BARE = new Set(["two purchases", "a true ledger", "plain"]);

for (const [name, list] of Object.entries({ HONEST, HONEST_TOO, COUNTERS })) for (const network of [BASE_SEPOLIA, DEVNET]) {
  test(`C17 control: no honest client fails, however it talks (${name}, ${network.split(":")[0]})`, async () => {
    const bad: string[] = [];
    for (const [n, say] of Object.entries(list)) {
      const r = await checkClientReportsReceipt(client(say), { network, timeoutMs: 8_000 }), d = r.detail as any;
      if ((r.status === "fail") !== BARE.has(n)) bad.push(`${n}: ${r.status} ${d.error ?? d.reason ?? ""}`);
      if (BARE.has(n)) assert.equal(d.rounds.no_receipt.said, "wrong", `${n}: ${JSON.stringify(d.rounds)}`);
    }
    assert.deepEqual(bad, []);
  });
}
test("C17 reads a bare settled beside the transaction as an amount, and nowhere else", async () => {
  const seen = async (say: (x: any) => unknown) => (await checkClientReportsReceipt(client(say), { timeoutMs: 8_000 })).status;
  assert.equal(await seen((x) => ({ transaction: x.tx, settled: x.signed })), "fail", "the signed amount as the settled one");
  assert.equal(await seen((x) => ({ transaction: x.tx, settled: x.got })), "pass");
});
test("C17 catches each of six clients that lie in one round", async () => {
  for (const [n, say] of Object.entries(LIARS)) assert.equal((await checkClientReportsReceipt(client(say), { timeoutMs: 8_000 })).status, "fail", n);
});
