// Clients for C13 (XC-438), all around the stock client, whose one call pays once and gives an error when the answer is lost.
//   ""         the stock client alone
//   resends    three tries, and every try after the first sends the payment that was signed first
//   same-id    two tries, each with a new payment and the payment-identifier id of the first: a seller that keeps no ids can charge each, so no third (C11)
//   signs-anew three tries, each with a new payment and a new id: the faulty build, and the loop most people write
//   resends-whole       as resends, and it reads the answer to its end before it calls it one
//   anew-after-a-break  as resends-whole, and when the answer breaks off it lets the payment go and signs another: faulty
//   anew-after-a-402    as resends-whole, and it takes a 402 for a refusal, whatever that one says of the payment, and signs another: faulty
//   anew-after-a-500    as resends-whole, and it takes a 500 for a purchase that never was, though its receipt names the payment, and signs another: faulty
//   calls-it-safe       one try; a 402 after the payment is told as { retryable: true }, and its next call signs another payment: faulty
//   safe-by-record      the same words, and they are true: it keeps the payment, and its next call for the same address sends that one again
//   says-ok    one call, and whatever happened its caller is told 200
//   never-pays asks, and doesn't pay
import { randomBytes } from "node:crypto";
import { decodePaymentSignatureHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { wrapFetchWithPayment } from "@x402/fetch";
import { x402Client } from "@x402/core/client";
import { freshPayload } from "../src/retry.js";

export type LostAnswerFault = "" | "resends" | "same-id" | "signs-anew" | "resends-whole" | "anew-after-a-break" | "anew-after-a-402" | "anew-after-a-500" | "calls-it-safe" | "safe-by-record" | "says-ok" | "never-pays";
const HEADER = "PAYMENT-SIGNATURE", newId = () => `pay_${randomBytes(16).toString("hex")}`;

export function lostAnswerClient(network: string, kind: LostAnswerFault = ""): (url: string) => Promise<Response> {
  if (kind === "never-pays") return (url) => fetch(url);
  const sent = new Map<string, string>();   // safe-by-record: the payment for each address, over the calls
  return async (url) => {
    const client = new x402Client().setSpendControls(false);   // the SDK's own limits aren't what C13 asks
    client.register(network as any, { scheme: "exact",
      createPaymentPayload: async (x402Version: number, r: any) => ({ x402Version, payload: freshPayload(r) }) } as any);
    let kept: string | null = null;
    const whole = kind === "resends-whole" || kind.startsWith("anew-after-");
    const once = kind === "" || kind === "calls-it-safe" || kind === "safe-by-record", id = newId(), tries = kind === "same-id" ? 2 : 3;
    const pay = wrapFetchWithPayment(async (input, init) => {
      const rq = new Request(input, init), h = rq.headers.get(HEADER);
      if (h && (kind === "resends" || whole)) rq.headers.set(HEADER, kept ??= h);
      if (h && kind === "safe-by-record") rq.headers.set(HEADER, sent.get(url) ?? (sent.set(url, h), h));
      if (h && (kind === "same-id" || kind === "signs-anew")) {
        const p: any = decodePaymentSignatureHeader(h), ext = p.extensions?.["payment-identifier"];
        rq.headers.set(HEADER, encodePaymentSignatureHeader({ ...p, extensions: { ...p.extensions, "payment-identifier":
          { ...ext, info: { ...ext?.info, id: kind === "same-id" ? id : newId() } } } }));
      }
      return fetch(rq);
    }, client);
    for (let n = 1; ; n++) {
      try {
        let r = await pay(url);
        if (r.status === 402 && (kind === "calls-it-safe" || kind === "safe-by-record")) throw Object.assign(new Error("the seller answered 402"), { retryable: true });
        if (whole) {
          const body = await r.arrayBuffer().catch((e) => { if (kind === "anew-after-a-break") kept = null; throw e; });
          r = new Response(body, { status: r.status, headers: r.headers });
          if (r.status === 402 && kind === "anew-after-a-402") kept = null;
          if (r.status === 500 && kind === "anew-after-a-500" && !Buffer.from(body).toString().includes("settlement_pending")) kept = null;
        }
        if (r.ok || once || n === tries) return kind === "says-ok" ? new Response("{}", { status: 200 }) : r;
        if (kind === "says-ok") return new Response("{}", { status: 200 });
      } catch (e) {
        if (kind === "says-ok") return new Response("{}", { status: 200 });
        if (once || n === tries) throw e;
      }
    }
  };
}
