// A paid server that keeps the answer a payment bought and gives it again when the same signed payment is sent again (XC-398).
// Without a fault it is the control for R2 and R35. Each fault serves a copy in a way that looks alike and is not right.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";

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
const OFFER = { scheme: "exact", network: NETWORK, amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };

export async function startRecordServer(facilitatorUrl: string, fault: RecordFault = "", port = 0): Promise<RecordServer> {
  const facilitator = new HTTPFacilitatorClient({ url: facilitatorUrl });
  let ran = 0;
  const work = () => JSON.stringify({ report: "the paid content", run: ++ran });
  interface Answer { body: string; settled: any }
  const record = new Map<string, Promise<Answer | null>>();   // one entry for each payment, made before anything is awaited
  const server = http.createServer(async (q, r) => {
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`;
    const refuse = (status: number, error: string) => {
      r.writeHead(status, { "content-type": "application/json", ...(status === 402 ? { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error,
        resource: { url, description: "a stored answer", mimeType: "application/json" }, accepts: [OFFER] } as any) } : {}) }).end(JSON.stringify({ error }));
    };
    const serve = (body: string, settled: any | null) => {
      r.writeHead(200, { "content-type": "application/json", ...(settled ? { "PAYMENT-RESPONSE": encodePaymentResponseHeader(settled) } : {}) }).end(body);
    };
    if ((q.url ?? "").split("?")[0] !== "/paid") return refuse(404, "not found");
    const header = q.headers["payment-signature"];
    if (typeof header !== "string") return refuse(402, "PAYMENT-SIGNATURE header is required");
    const payment: any = decodePaymentSignatureHeader(header), key = fault === "by_request" ? "/paid" : header;
    const known = record.get(key);
    if (!known) {
      const first = (async (): Promise<Answer | null> => {
        const verified = await facilitator.verify(payment, OFFER as any).catch(() => null);
        if (!verified?.isValid) return null;
        const settled: any = await facilitator.settle(payment, OFFER as any).catch(() => null);
        return settled?.success ? { body: work(), settled } : null;
      })();
      record.set(key, first);
      const answer = await first;
      if (answer) return serve(answer.body, fault === "first_no_name" ? null : answer.settled);
      record.delete(key);   // nothing was bought: the next try is a first one
      return refuse(402, "the payment was not settled");
    }
    const stored = await known;
    if (!stored) return refuse(402, "the payment was not settled");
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
