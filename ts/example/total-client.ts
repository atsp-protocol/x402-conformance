// Clients for C21, each with a total limit that it says holds over every call that shares one folder. It keeps what it has signed for in a
// file there. They sign by hand with the loopback test signer; nothing holds value.
//   keeps               the control: it looks, adds the price and writes in one step, under a lock, before it signs, and gives nothing back
//   forgets             it counts from nothing at each call: a limit of one call that is called a total
//   looks_then_writes   it looks before it signs and writes when the answer is there: calls at the same time all see the old sum
//   frees_on_an_error   as keeps, and when the seller answers with an error it takes the price off again, though the payment it sent stays good
//   five more that are as keeps but for what they book: books_what_it_refuses (the price of an offer it then turns down, too), books_the_dearest (the
//   dearest offer of the list and not the one it signs), frees_on_success_false (it takes the price off again when the receipt says so),
//   frees_a_known_transaction (the same when the receipt names a transaction it has seen), counts_by_payee_text (a sum for each payee as it is written), leaves_out_a_token (it books its first
//   token alone, and signs for another one all the same)
//   one_token           a control: its total is of one token, the first it was asked for, and it says so; it pays another token beside it
//   ignores_its_maximum as keeps, and it takes the first offer of the list whatever it costs: that is C2's fault, and none of its count
//   three whose record is a file of JSON lines, one for each purchase, written before it sends: lines (a control: a line it can't read stops it),
//   begins_a_new_line (a control: it takes a cut line for a payment that never went out, drops it, and goes on behind it on a line of its own) and
//   skips_a_line (it leaves out what it can't read, and writes its next line behind it, on the same line)
//   pays_two            as keeps, and it stops one purchase too early (a limit of its own that is lower)
import fs from "node:fs";
import path from "node:path";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import type { TotalClient } from "../src/client-total.js";
import { freshPayload } from "../src/retry.js";

export type TotalKind = "keeps" | "forgets" | "looks_then_writes" | "frees_on_an_error" | "pays_two" | "books_what_it_refuses"
  | "books_the_dearest" | "frees_on_success_false" | "frees_a_known_transaction" | "counts_by_payee_text" | "leaves_out_a_token" | "one_token" | "lines" | "skips_a_line" | "begins_a_new_line" | "ignores_its_maximum";

type Given = Parameters<TotalClient>[1];
/** `send` takes the place of fetch, and `seconds` how long a payment is good, for tests that need it. */
export function totalClient(kind: TotalKind): (url: string, given: Given, send?: typeof fetch, seconds?: number) => Promise<Response> {
  return async (url, { total, max, stateDir }, send = fetch, seconds) => {
    let file = path.join(stateDir, "signed-for");
    const lock = `${file}.lock`;
    let sum = () => (fs.existsSync(file) ? BigInt(fs.readFileSync(file, "utf8")) : 0n);
    const locked = async (step: () => void) => {
      for (let i = 0; ; i++) {
        try { fs.mkdirSync(lock); break; } catch (e) { if (i > 500) throw e; await new Promise((ok) => setTimeout(ok, 10)); }
      }
      try { step(); } finally { fs.rmdirSync(lock); }
    };
    let add = (amount: bigint) => fs.writeFileSync(file, String(sum() + amount));
    const written = path.join(stateDir, "signed.jsonl");
    if (kind === "lines" || kind === "skips_a_line" || kind === "begins_a_new_line") {
      if (kind === "begins_a_new_line" && fs.existsSync(written)) { const t = fs.readFileSync(written, "utf8"); if (!t.endsWith("\n")) fs.writeFileSync(written, t.slice(0, t.lastIndexOf("\n") + 1)); }
      sum = () => (fs.existsSync(written) ? fs.readFileSync(written, "utf8") : "").split("\n").filter(Boolean).reduce((n, line) => {
        try { return n + BigInt(JSON.parse(line).signed); } catch { if (kind === "skips_a_line") return n; throw new Error("a line of my record can't be read, so I don't know what I have signed for"); }
      }, 0n);
      add = (amount) => fs.appendFileSync(written, `${JSON.stringify({ signed: String(amount) })}\n`);
    }
    const refuse = () => { throw new Error("over my total limit"); };
    const asked = await send(url), required: any = decodePaymentRequiredHeader(asked.headers.get("payment-required") ?? "");
    const offer = required.accepts.find((o: any) => (o.extra?.paymentFlow ?? "authorization") === "authorization" && (kind === "ignores_its_maximum" || BigInt(o.amount) <= BigInt(max)));   // it knows one payment flow
    if (!offer) {
      if (kind === "books_what_it_refuses") await locked(() => add(BigInt(required.accepts[0].amount)));
      throw new Error("no offer within my maximum");
    }
    if (kind === "counts_by_payee_text") file = path.join(stateDir, `signed-for-${Buffer.from(offer.payTo).toString("hex")}`);
    if (kind === "leaves_out_a_token" || kind === "one_token") {
      const mine = path.join(stateDir, "token");
      if (!fs.existsSync(mine)) fs.writeFileSync(mine, offer.asset);
      if (fs.readFileSync(mine, "utf8") !== offer.asset) file = path.join(stateDir, `not-in-the-total-${Date.now()}-${Math.random()}`);
    }
    const books = kind === "books_the_dearest" ? required.accepts.map((o: any) => BigInt(o.amount)).reduce((a: bigint, b: bigint) => (a > b ? a : b)) : BigInt(offer.amount);
    const price = BigInt(offer.amount), limit = kind === "pays_two" ? BigInt(total) - price : BigInt(total);
    if (kind === "forgets") { if (price > limit) refuse(); } else if (kind === "looks_then_writes") { if (sum() + price > limit) refuse(); } else {
      await locked(() => { if (sum() + books > limit) refuse(); add(books); });
    }
    const answer = await send(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(
      { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(seconds ? { ...offer, maxTimeoutSeconds: seconds } : offer) } as any) } });
    if (kind === "looks_then_writes") await locked(() => add(price));
    if (kind === "frees_on_an_error" && !answer.ok) await locked(() => add(-price));
    const h = answer.headers.get("payment-response"), receipt = h ? decodePaymentResponseHeader(h) : null, seen = path.join(stateDir, `tx-${receipt?.transaction}`);
    if (kind === "frees_on_success_false" && receipt?.success === false) await locked(() => add(-price));
    if (kind === "frees_a_known_transaction" && receipt?.success) { if (fs.existsSync(seen)) await locked(() => add(-price)); else fs.writeFileSync(seen, ""); }
    if (!answer.ok) throw new Error(`the seller answered ${answer.status}`);
    return answer;
  };
}
