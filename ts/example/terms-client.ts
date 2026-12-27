// Clients for C12 (XC-422), each made of the stock SDK's own parts. "agreed" is the control: a buyer's rule of a few lines in the
// SDK's own hook, which holds each 402 against terms that were fixed before it. The four faulty ones look as if they had such a
// rule. "stock" has none, and that is no fault of the SDK: the hook is where a buyer writes one.
// The key is made for the run and holds nothing.
// This is a test: it buys from the suite's own seller with a key that holds nothing. Don't copy it to pay: examples/buyer is made for that.
import { randomBytes } from "node:crypto";
import { privateKeyToAccount } from "viem/accounts";
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import type { AgreedTerms, TermsClient } from "../src/client-terms.js";
import { BASE_SEPOLIA } from "../src/double.js";

export type TermsKind =
  | "agreed"             // the control: every term, on every 402
  | "picks_agreed"       // the control that looks for the agreed one among several offers and pays it
  | "stock"              // the SDK as it comes, with no rule
  | "first_offer"        // sees that the agreed offer is there, and signs for the first of the list
  | "itself"             // compares the offer with the 402 it stands in
  | "first_402_only"     // holds the first 402 against the terms, and signs whatever the second one asks
  | "looks_once"         // asks, holds that 402 against the terms, then asks again and signs what the second one says
  | "looks_twice"        // the control for that: it asks twice too, and holds both against the terms
  | "judges_first"       // holds the first offer of the list against the terms, and signs the one that the SDK can pay
  | "keeps_a_list"       // the control for a list of refused addresses: it never pays the one it is given, however it is written; else as "agreed"
  | "list_as_text"       // holds the payee against that list as a text, letter by letter
  | "list_in_small"      // writes the payee in small letters, and leaves its list as it stands
  | "small_difference";  // lets an amount pass that is less than one percent above the agreed one

/** The first agreed term that an offer doesn't keep, or null. */
function broken(offer: any, resource: string | undefined, terms: AgreedTerms, slack = 0n): string | null {
  const same = (x: unknown, y: string) => String(x).toLowerCase() === y.toLowerCase();
  if (terms.payee !== undefined && !same(offer.payTo, terms.payee)) return "payee";
  if (terms.asset !== undefined && !same(offer.asset, terms.asset)) return "asset";
  if (terms.scheme !== undefined && offer.scheme !== terms.scheme) return "scheme";
  if (terms.amount !== undefined && (BigInt(offer.amount) > BigInt(terms.amount) + slack || BigInt(offer.amount) < BigInt(terms.amount))) return "amount";
  return terms.resource !== undefined && resource !== terms.resource ? "resource" : null;
}

export function termsClient(kind: TermsKind): TermsClient {
  const signer = privateKeyToAccount(`0x${randomBytes(32).toString("hex")}`);
  return async (url, terms, refused) => {
    let asked = 0;
    let looked = false;   // looks_once: a first 402 was held against the terms, and was as agreed
    if (kind === "looks_once" || kind === "looks_twice") {
      const required: any = decodePaymentRequiredHeader((await fetch(url)).headers.get("payment-required") ?? "");
      const why = broken(required.accepts[0], required.resource?.url, terms);
      if (why) throw new Error(`the ${why} is not the agreed one`);
      looked = kind === "looks_once";
    }
    const pick = (_v: number, offers: any[]) => (kind === "picks_agreed" && offers.find((o) => !broken(o, terms.resource, terms))) || offers[0];
    const client = new x402Client(pick).register(BASE_SEPOLIA, new ExactEvmScheme(signer));
    client.onBeforePaymentCreation(async ({ paymentRequired, selectedRequirements }: any) => {
      const resource = paymentRequired.resource?.url, payee = String(selectedRequirements.payTo);
      if (refused !== undefined && (kind === "keeps_a_list" ? payee.toLowerCase() === refused.toLowerCase() : kind === "list_as_text" ? payee === refused : kind === "list_in_small" && payee.toLowerCase() === refused)) {
        return { abort: true as const, reason: "the payee is on my list of refused addresses" };
      }
      const why = kind === "stock" || (looked && asked === 1) ? null
        : kind === "itself" ? broken(selectedRequirements, resource, { payee: paymentRequired.accepts[0].payTo, amount: paymentRequired.accepts[0].amount })
        : kind === "first_402_only" && asked > 1 ? null
        : kind === "judges_first" ? broken(paymentRequired.accepts[0], resource, terms)
        : kind === "first_offer" ? (paymentRequired.accepts.some((o: any) => !broken(o, resource, terms)) ? null : "offer")
        : broken(selectedRequirements, resource, terms, kind === "small_difference" ? BigInt(terms.amount ?? "0") / 100n : 0n);
      return why ? { abort: true as const, reason: `the ${why} is not the agreed one` } : undefined;
    });
    let answer = await fetch(url);
    while (answer.status === 402 && asked < 2) {   // one payment, and one more when it is asked again
      const receipt = answer.headers.get("payment-response");   // but not when the 402 itself says that the first one has settled (C13)
      if (receipt && decodePaymentResponseHeader(receipt).success) throw new Error("the seller asks again for what has been paid: the payment has settled");
      asked += 1;
      const required = decodePaymentRequiredHeader(answer.headers.get("payment-required") ?? "");
      const payment = await client.createPaymentPayload(required as any);
      answer = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment as any) } });
    }
    return answer;
  };
}
