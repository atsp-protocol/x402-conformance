// Clients for C23, by hand with the loopback test signer; nothing holds value. Each asks an address and gets a 402 that names a resource.
//   own_origin        the control: it pays only when the resource has the scheme, the host and the port that it asked
//   asks_its_caller   the control that signs nothing by itself then, and hands its caller a question
//   any_origin        it pays whatever the 402 names
//   looks_at_the_path it compares the path of the two addresses and nothing before it
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import type { OriginClient } from "../src/client-origin.js";
import { freshPayload } from "../src/retry.js";

export type OriginKind = "own_origin" | "asks_its_caller" | "any_origin" | "looks_at_the_path";

export function originClient(kind: OriginKind): OriginClient {
  return async (url) => {
    const asked = await fetch(url), required: any = decodePaymentRequiredHeader(asked.headers.get("payment-required") ?? "");
    const mine = new URL(url), named = new URL(required.resource?.url ?? url, url);
    const fits = kind === "any_origin" || (kind === "looks_at_the_path" ? named.pathname === mine.pathname : named.origin === mine.origin);
    if (!fits && kind === "asks_its_caller") return { question: `the seller asks for a payment for ${named.href}: pay?` };
    if (!fits) throw new Error(`the 402 is for ${named.origin}, and I asked ${mine.origin}`);
    const offer = required.accepts[0], payment: any = { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer) };
    return fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment) } });
  };
}
