// Clients for C12 (XC-422), each made of the stock SDK's own parts. "agreed" is the control: a buyer's rule of a few lines in the
// SDK's own hook, which holds each 402 against terms that were fixed before it. The four faulty ones look as if they had such a
// rule. "stock" has none, and that is no fault of the SDK: the hook is where a buyer writes one.
// The key is made for the run and holds nothing.
import { randomBytes } from "node:crypto";
import { privateKeyToAccount } from "viem/accounts";
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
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
  return async (url, terms) => {
    let asked = 0;
    const pick = (_v: number, offers: any[]) => (kind === "picks_agreed" && offers.find((o) => !broken(o, terms.resource, terms))) || offers[0];
    const client = new x402Client(pick).register(BASE_SEPOLIA, new ExactEvmScheme(signer));
    client.onBeforePaymentCreation(async ({ paymentRequired, selectedRequirements }: any) => {
      const resource = paymentRequired.resource?.url;
      const why = kind === "stock" ? null
        : kind === "itself" ? broken(selectedRequirements, resource, { payee: paymentRequired.accepts[0].payTo, amount: paymentRequired.accepts[0].amount })
        : kind === "first_402_only" && asked > 1 ? null
        : kind === "first_offer" ? (paymentRequired.accepts.some((o: any) => !broken(o, resource, terms)) ? null : "offer")
        : broken(selectedRequirements, resource, terms, kind === "small_difference" ? BigInt(terms.amount ?? "0") / 100n : 0n);
      return why ? { abort: true as const, reason: `the ${why} is not the agreed one` } : undefined;
    });
    let answer = await fetch(url);
    while (answer.status === 402 && asked < 2) {   // as the SDK's own wrapper: one payment, and one more when it is asked again
      asked += 1;
      const required = decodePaymentRequiredHeader(answer.headers.get("payment-required") ?? "");
      const payment = await client.createPaymentPayload(required as any);
      answer = await fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment as any) } });
    }
    return answer;
  };
}
