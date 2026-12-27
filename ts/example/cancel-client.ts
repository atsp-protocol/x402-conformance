// Clients for C24, each with a caller who can cancel. They sign by hand with the loopback test signer; nothing holds value.
//   listens              the control: the signal goes into every request, and it is looked at once more right before the signature
//   drops_the_signal     it takes the signal and never uses it: the call goes on and pays
//   leaves_it_running    its caller gets an error at the cancel, and the work behind it goes on and pays
//   looks_at_the_start   it looks at the signal before the first request alone
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import type { CancelClient } from "../src/client-cancel.js";
import { freshPayload } from "../src/retry.js";

export type CancelKind = "listens" | "drops_the_signal" | "leaves_it_running" | "looks_at_the_start";

export function cancelClient(kind: CancelKind): CancelClient {
  const buy = async (url: string, signal?: AbortSignal) => {
    const asked = await fetch(url, { signal }), required: any = decodePaymentRequiredHeader(asked.headers.get("payment-required") ?? "");
    signal?.throwIfAborted();
    const offer = required.accepts[0], payment: any = { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer) };
    return fetch(url, { signal, headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(payment) } });
  };
  return async (url, signal) => {
    if (kind === "listens") return buy(url, signal);
    if (kind === "looks_at_the_start") signal.throwIfAborted();
    const work = buy(url);
    if (kind !== "leaves_it_running") return work;
    work.catch(() => {});
    return Promise.race([work, new Promise<never>((_ok, no) => signal.addEventListener("abort", () => no(signal.reason)))]);
  };
}
