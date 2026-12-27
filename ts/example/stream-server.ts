// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// The shop of R50: GET /report is a report that is streamed, a free head line first and then the goods, line by line. The sound build
// asks /settle before the first line of the goods goes out, and gives a payment that comes again the stored answer. The others, and only the first is a fault:
//   settles_at_the_end   R50: it streams first and asks /settle when the stream has ended; a buyer who leaves before that is never charged
//   settles_when_gone    it streams first, and asks /settle when the stream has ended OR the buyer has left (R3 to R9 are red: goods before the money)
//   breaks_off           it streams first, and its own stream breaks off in the middle of the goods
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { DOUBLE_FEE_PAYER } from "../src/double.js";
import { keepOpen, paymentName } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const BASE_SEPOLIA = "eip155:84532";
export type StreamFault = "" | "settles_at_the_end" | "settles_when_gone" | "breaks_off";
export interface StreamServer { base: string; url: string; close(): Promise<void> }
/** What everybody may read. The goods begin at the byte behind it. */
export const HEAD = `${JSON.stringify({ report: "gold, five days", lines: 5 })}\n`;
const LINES = [1, 2, 3, 4, 5].map((day) => `${JSON.stringify({ day, ounces: 40 + day })}\n`);

export async function startStreamServer(facilitator: string, fault: StreamFault = "", network = BASE_SEPOLIA, port = 0, everyMs = 60): Promise<StreamServer> {
  const evm = network.startsWith("eip155:");
  const offer = { scheme: "exact", network, amount: "10000", maxTimeoutSeconds: 60, payTo: payToFor(network),
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    extra: evm ? { name: "USDC", version: "2" } : { feePayer: DOUBLE_FEE_PAYER } };
  const service = keepOpen(new HTTPFacilitatorClient({ url: facilitator })), terms = offer as any;
  const sold = new Map<string, { proof: string; header: string }>();   // the goods are the same each time, so the record needs no copy of them
  const server = http.createServer(async (rq, rs) => {
    try { for await (const _ of rq); } catch { return; }   // its sender is gone, and there is nobody to answer
    const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    const say = (code: number, body: string, headers: Record<string, string> = {}) => { rs.writeHead(code, { "content-type": "application/json", ...headers }); rs.end(body); };
    if ((rq.url ?? "").split("?")[0] !== "/report") return say(404, "{}");
    const refuse = (error: string) => say(402, "{}", { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error, resource: { url: `${base}/report` }, accepts: [offer] } as any) });
    const h = rq.headers["payment-signature"];
    if (typeof h !== "string") return refuse("pay");
    let payment: any, name = "";
    try { payment = decodePaymentSignatureHeader(h); name = paymentName(payment); } catch { return say(400, JSON.stringify({ error: "the payment header can't be read" })); }
    const proof = String(payment.payload?.signature ?? name);
    /** The head and the lines, one after the other. Answers whether the buyer stayed to the end. */
    const stream = async (headers: Record<string, string> = {}): Promise<boolean> => {
      rs.writeHead(200, { "content-type": "application/x-ndjson", "cache-control": "private, no-store", ...headers });
      rs.write(HEAD);
      for (const [i, line] of LINES.entries()) {
        await new Promise((ok) => setTimeout(ok, everyMs));
        if (rs.destroyed) return false;
        if (fault === "breaks_off" && i === 2) { rs.destroy(); return false; }
        rs.write(line);
      }
      await new Promise((ok) => setTimeout(ok, everyMs));
      return !rs.destroyed;
    };
    const old = sold.get(name);
    if (old) {
      if (old.proof !== proof) return refuse("this payment was made by somebody else");
      return void (await stream({ "PAYMENT-RESPONSE": old.header }) && rs.end());
    }
    const verified: any = await service.verify(payment, terms).catch(() => null);
    if (verified?.isValid !== true) return refuse("the payment is not valid");
    if (fault) {   // the goods first
      const stayed = await stream();
      if (stayed || fault === "settles_when_gone") {
        const done: any = await service.settle(payment, terms).catch(() => null);
        if (done?.success === true) sold.set(name, { proof, header: encodePaymentResponseHeader(done) });
      }
      return void rs.end();
    }
    const done: any = await service.settle(payment, terms).catch(() => null);
    if (done?.success !== true) {   // the money may have moved: then no offer goes with the answer, or its buyer pays twice (open-payments.ts)
      return service.isOpen(payment) ? say(409, JSON.stringify({ error: done?.errorMessage })) : refuse("the payment was not settled");
    }
    const header = encodePaymentResponseHeader(done);
    sold.set(name, { proof, header });
    if (await stream({ "PAYMENT-RESPONSE": header })) rs.end();
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, url: `${base}/report`, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
