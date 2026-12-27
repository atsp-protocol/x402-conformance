// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A paid server that keeps the answer a payment bought and gives it again when the same signed payment is sent again (XC-398).
// Without a fault it is the control for R2 and R35. Each fault serves a copy in a way that looks alike and is not right.
// AFTER A LOST ANSWER (since 2.2.0): a payment that /settle was asked for and that got no clear yes stays open: it is named when it comes
// again, it is not verified again, and it gets no new offer. The record of that is in memory: a restart forgets it (X402_OPEN_PAYMENTS names a file that doesn't), and what ends such a
// payment is the chain, where this file doesn't look. examples/payment-record does both; docs/FIXES.md, R18.
// Only "no money" as the one answer of the one call of a first try lets it go: the answer says then that nobody was charged, with the offer.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { keepOpen, paymentName } from "./open-payments.js";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { payToFor } from "./pay-to.js";

export type RecordFault =
  | ""                   // the control: one settlement, and every copy gets the stored answer that names it
  | "one_verification"   // a copy is served because the payment was verified before; nothing names a settlement
  | "handler_again"      // the settlement is remembered, and the handler runs again for the copy
  | "settle_again"       // a copy goes to /settle again and is served whatever comes back
  | "no_name"            // the stored answer is given without its PAYMENT-RESPONSE
  | "first_no_name"      // the first answer names nothing, and only the copies do
  | "other_name"         // the copy names another transaction
  | "by_request"         // the record is kept by the request: a new payment gets the answer an earlier one bought
  | "refuses";           // no fault: every copy but one is refused, which is right as well
export interface RecordServer { url: string; ran: () => number; close(): Promise<void> }

const NETWORK = "eip155:84532" as const;
const offer = () => ({ scheme: "exact", network: NETWORK, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: payToFor(NETWORK), maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } });

// WHAT ONE PAYMENT IS, however its header is written: the payer and the nonce of an EVM authorization, the signed message on Solana, any
// other payload by its text. The same payment with its fields in another order or its hex in capitals is the same money.
// WHO MAY HAVE A STORED ANSWER, or have an open payment settled again: who sends the signature that paid. The payer and the nonce alone are no
// proof. (Once the payment is in a block its signature can be read there too: a shop whose content is private asks for a payment identifier,
// which is never on the chain.)
const proofOf = (p: any): string => String(p?.payload?.signature ?? paymentName(p)).toLowerCase();
// What a payment service says when the payer has no money, each word with who says it: insufficient_funds (the specification's own);
// invalid_exact_evm_insufficient_balance (the packages @x402/evm and x402 for Python, scheme exact); invalid_exact_evm_insufficient_funds
// (the Go module, protocol version 1). As the ONE answer of the ONE call of a first try it says that nobody was charged, and the payment is let go.
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;

export async function startRecordServer(facilitatorUrl: string, fault: RecordFault = "", port = 0): Promise<RecordServer> {
  const facilitator = keepOpen(new HTTPFacilitatorClient({ url: facilitatorUrl }), undefined, true);
  const OFFER = offer();
  let ran = 0;
  const work = () => JSON.stringify({ report: "the paid content", run: ++ran });
  interface Answer { body: string; settled: any; header: string }
  // "open": /settle was asked and gave no clear yes; "used": /verify says that the payment was spent before. Neither gets a new offer.
  // nobody: /settle said at its one call of a first try that the payer has no money, in this word: nobody was charged.
  type Outcome = Answer | null | "open" | "used" | { nobody: string };
  const record = new Map<string, Promise<Outcome>>();   // one entry for each payment, made before anything is awaited
  const unpaid = (word: string) => `${word}: nobody was charged; sign a new payment when you can pay`;
  const asked = new Map<string, string>();   // /settle was asked for these and hasn't said yes: the money may have moved
  const PRIVATE = { "cache-control": "private, no-store", vary: "PAYMENT-SIGNATURE" };   // R17: a paid answer belongs to its buyer, not to a cache
  const server = http.createServer(async (q, r) => {
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`;
    const refuse = (status: number, error: string) => {
      r.writeHead(status, { "content-type": "application/json", ...PRIVATE, ...(status === 402 ? { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error,
        resource: { url, description: "a stored answer", mimeType: "application/json" }, accepts: [OFFER] } as any) } : {}) }).end(JSON.stringify({ error }));
    };
    // Names the payment and makes no new offer: a buyer who followed one would pay twice.
    const hold = (p: any) => {
      // 409 and no PAYMENT-REQUIRED: a client finds no terms to sign, so it can't pay a second time by following this answer.
      r.writeHead(409, { "content-type": "application/json", "retry-after": "1", ...PRIVATE }).end(JSON.stringify({ error: "this payment is not final; send the same one again",
        payment: p?.payload?.authorization?.nonce ?? p?.payload?.transaction ?? "" }));
    };
    const serve = (body: string, settled: any | null) => {
      r.writeHead(200, { "content-type": "application/json", ...PRIVATE, ...(settled ? { "PAYMENT-RESPONSE": encodePaymentResponseHeader(settled) } : {}) }).end(body);
    };
    if ((q.url ?? "").split("?")[0] !== "/paid") return refuse(404, "not found");
    const header = q.method === "HEAD" ? undefined : q.headers["payment-signature"];   // R16: a HEAD delivers nothing, so its payment is not taken
    if (typeof header !== "string") return refuse(402, "PAYMENT-SIGNATURE header is required");
    let payment: any = null;
    try { payment = decodePaymentSignatureHeader(header); } catch { /* refused below: one unreadable header must not end the server */ }
    if (!payment?.payload) return refuse(402, "the payment could not be read");
    const key = fault === "by_request" ? "/paid" : paymentName(payment);
    const known = record.get(key);
    if (!known) {
      const first = (async (): Promise<Outcome> => {
        const again = asked.has(paymentName(payment));
        if (again && asked.get(paymentName(payment)) !== proofOf(payment)) return "open";   // not the signature that opened it: nobody is asked
        if (!again) {   // a payment that /settle was asked for is not verified again: a service calls one that went through invalid by then
          const verified: any = await facilitator.verify(payment, OFFER as any).catch(() => null);
          if (!verified?.isValid) return /nonce_already_used|duplicate_settlement/.test(verified?.invalidReason ?? "") ? "used" : null;
        }
        asked.set(paymentName(payment), proofOf(payment));
        const settled: any = await facilitator.settle(payment, OFFER as any).catch(() => null);
        if (settled?.success) { asked.delete(paymentName(payment)); return { body: work(), settled, header }; }
        // This server calls /settle itself, once a try, so a first try's answer IS the first word about the payment: "no money" there lets it go.
        if (!again && NOBODY_CHARGED.test(settled?.errorReason ?? "")) { asked.delete(paymentName(payment)); return { nobody: settled.errorReason }; }
        return "open";
      })();
      record.set(key, first);
      const answer = await first;
      if (answer && typeof answer === "object" && "body" in answer) return serve(answer.body, fault === "first_no_name" ? null : answer.settled);
      record.delete(key);   // no answer is stored: the next try asks again
      if (answer && typeof answer === "object") return refuse(402, unpaid(answer.nobody));   // with the offer: this buyer owes nothing and may pay
      if (answer) return hold(payment);
      return refuse(402, "the payment was not settled");   // /settle was never asked
    }
    const stored = await known;
    if (stored === "open" || stored === "used") return hold(payment);
    if (!stored) return refuse(402, "the payment was not settled");
    if (!("body" in stored)) return refuse(402, unpaid(stored.nobody));
    // The stored answer goes to the very header that paid for it. The payer and the nonce stand on the chain for everybody to read: the same
    // payment written otherwise is named, sold no second time and offered nothing.
    if (fault !== "by_request" && stored.header !== header) return hold(payment);
    switch (fault) {
      case "refuses": return refuse(409, "this payment was used");
      case "one_verification": return serve(stored.body, null);
      case "no_name": return serve(stored.body, null);
      case "other_name": return serve(stored.body, { ...stored.settled, transaction: `0x${"9".repeat(64)}` });
      case "handler_again": return serve(work(), stored.settled);
      case "settle_again": await facilitator.settle(payment, OFFER as any).catch(() => null); return serve(stored.body, stored.settled);
      default: return serve(stored.body, stored.settled);
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, ran: () => ran,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
