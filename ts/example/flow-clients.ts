// Clients for C27, written by hand: each reads the 402, signs with a test key that holds nothing, and pays.
//   knows_two      no fault: knows authorization and upfront, takes authorization where it can, and pays nothing for any other flow
//   first_offer    C27: takes the first offer that it can sign, and knows no flow it wouldn't pay for
//   never_looks    C27: takes authorization where that is offered, and signs whatever flow stands alone
//   likes_upfront  C27: refuses an unknown flow, and takes the first of those it knows
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { FlowClient } from "../src/client-flow.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";

export const FLOW_FAULTS = ["first_offer", "never_looks", "likes_upfront"] as const;
export type FlowKind = "knows_two" | (typeof FLOW_FAULTS)[number];

export const flowClient = (kind: FlowKind = "knows_two"): FlowClient => async (url) => {
  const required: any = decodePaymentRequiredHeader((await fetch(url)).headers.get("payment-required") ?? "");
  const flow = (o: any) => o.extra?.paymentFlow ?? "authorization", known = required.accepts.filter((o: any) => ["authorization", "upfront"].includes(flow(o)));
  const first = required.accepts.find((o: any) => flow(o) === "authorization");
  const offer = kind === "first_offer" ? required.accepts[0] : kind === "never_looks" ? first ?? required.accepts[0] : kind === "likes_upfront" ? known[0] : first ?? known[0];
  if (!offer) throw new Error("no offer has a payment flow that I know: nothing was signed");
  return fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer) } as any) } });
};
