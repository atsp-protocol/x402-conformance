// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A paid route, GET /report, for the checks of what a sale leaves behind (R44, R45). It keeps each answer it sold and gives it again to who sends
// the signature that paid, and it puts an unsigned stand-in of the offer-and-receipt extension's receipt into PAYMENT-RESPONSE. Each fault is one mistake:
//   knows_by_nonce    R44: the stored answer goes to whoever names the payer and the nonce
//   knows_by_name     R44: the stored answer goes to whoever names the transaction
//   private_goods     no fault: its goods are the buyer's own. It takes a payment-identifier, and the stored answer goes to the signature AND the id
//   knows_by_signature  R44 with --private-goods: it takes the id too, and gives the stored answer to the signature that paid without it
//   buyers_address    R45: the receipt names the resource the payment names
//   fixed_facts       R45: the receipt's network is a fixed word
//   knows_by_text     R41 warns: a payment is known by the text of its header, so the same one written another way is a new one
//   nonce_alone       R41 warns: a payment is known by its nonce without its payer, so a second buyer gets the first one's answer
//   nonce_refused     no fault of money: the same record, but it refuses the second buyer, and a sale is lost
//   keeps_three       R41 warns with --payments-between: its record holds the last three sales, and an older one is forgotten while its payment is still good
//   no_receipt        no fault: there is no receipt, and R45 is not applicable
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { DOUBLE_FEE_PAYER } from "../src/double.js";
import { keepOpen } from "./open-payments.js";
import { payToFor } from "./pay-to.js";

export const BASE_SEPOLIA = "eip155:84532";
export type AfterSaleFault = "" | "knows_by_nonce" | "knows_by_name" | "buyers_address" | "fixed_facts" | "knows_by_text" | "no_receipt"
  | "private_goods" | "knows_by_signature" | "keeps_three" | "nonce_alone" | "nonce_refused";
export interface AfterSaleServer { base: string; url: string; executed: () => number; close(): Promise<void> }
interface Sale { proof: string; id: string; transaction: string; body: string; header: string }

export async function startAfterSaleServer(facilitator: string, fault: AfterSaleFault = "", network = BASE_SEPOLIA, port = 0,
    format: "eip712" | "jws" = "eip712", publicUrl = ""): Promise<AfterSaleServer> {
  const evm = network.startsWith("eip155:");
  const offer = { scheme: "exact", network, amount: "10000", maxTimeoutSeconds: 60, payTo: payToFor(network),
    asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    extra: evm ? { name: "USDC", version: "2" } : { feePayer: DOUBLE_FEE_PAYER } };
  const takesId = fault === "private_goods" || fault === "knows_by_signature";
  const extensions = takesId ? { extensions: { "payment-identifier": { info: { required: false }, schema: { type: "object" } } } } : {};
  const sold = new Map<string, Sale>();
  let runs = 0;
  // The guard stands aside for the two faults that are about the SECOND try of a payment: it would answer before the faulty shop can.
  const client = new HTTPFacilitatorClient({ url: facilitator }), service = fault === "knows_by_text" || fault === "keeps_three" ? Object.assign(client, { isOpen: () => false }) : keepOpen(client), terms = offer as any;
  const nonceAlone = fault === "nonce_alone" || fault === "nonce_refused";
  const nameOf = (p: any) => String(p?.authorization && nonceAlone ? p.authorization.nonce : p?.authorization ? `${p.authorization.from} ${p.authorization.nonce}` : p?.transaction).toLowerCase();
  const receipt = (claims: Record<string, unknown>) => format === "eip712" ? { format, payload: claims, signature: `0x${"11".repeat(65)}` }
    : { format, signature: [{ alg: "ES256K", kid: "did:web:shop.example#1" }, claims].map((x) => Buffer.from(JSON.stringify(x)).toString("base64url")).join(".") + ".c2lnbmF0dXJl" };
  const server = http.createServer(async (rq, rs) => {
    try { for await (const _ of rq); } catch { return; }   // its sender is gone, and there is nobody to answer
    const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`, url = publicUrl || `${base}/report`;   // the address buyers know, when a proxy stands before the shop
    const say = (code: number, body: string, headers: Record<string, string> = {}) => { rs.writeHead(code, { "content-type": "application/json", ...headers }); rs.end(body); };
    if ((rq.url ?? "").split("?")[0] !== "/report") return say(404, "{}");
    const refuse = (error: string) => say(402, "{}", { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error, resource: { url }, accepts: [offer], ...extensions } as any) });
    const h = rq.headers["payment-signature"];
    if (typeof h !== "string") return refuse("pay");
    let payment: any;
    try { payment = decodePaymentSignatureHeader(h); } catch { return say(400, JSON.stringify({ error: "the payment header can't be read" })); }
    const id = String(payment.extensions?.["payment-identifier"]?.info?.id ?? "");
    const p = payment.payload, key = fault === "knows_by_text" ? h : nameOf(p), old = sold.get(key);
    if (fault === "knows_by_name") {
      const known = [...sold.values()].find((s) => s.transaction === p?.transaction || s.transaction === p?.txHash);
      if (known) return say(200, known.body, { "PAYMENT-RESPONSE": known.header });
    }
    if (old && (fault === "knows_by_nonce" || fault === "nonce_alone" || (old.proof === String(p?.signature ?? key) && (fault !== "private_goods" || (id !== "" && old.id === id))))) return say(200, old.body, { "PAYMENT-RESPONSE": old.header });
    if (old) return refuse("this payment was made by somebody else");
    const verified: any = await service.verify(payment, terms).catch(() => null);
    if (verified?.isValid !== true) return refuse("the payment is not valid");
    const done: any = await service.settle(payment, terms).catch(() => null);
    if (done?.success !== true) {   // the money may have moved: then no offer goes with the answer, or its buyer pays twice (open-payments.ts)
      return service.isOpen(payment) ? say(409, JSON.stringify({ error: done?.errorMessage })) : refuse("the payment was not settled");
    }
    runs++;
    const claims = { version: 1, network: fault === "fixed_facts" ? "eip155:1" : done.network, issuedAt: Math.floor(Date.now() / 1000), payer: done.payer,
      resourceUrl: fault === "buyers_address" ? payment.resource?.url : url, transaction: done.transaction };
    const header = encodePaymentResponseHeader({ ...done, ...(fault === "no_receipt" ? {} : { extensions: { "offer-receipt": { info: { receipt: receipt(claims) } } } }) });
    const body = JSON.stringify({ report: `gold, copy ${runs}` });
    sold.set(key, { proof: String(p?.signature ?? key), id, transaction: done.transaction, body, header });
    if (fault === "keeps_three" && sold.size > 3) sold.delete(sold.keys().next().value!);
    return say(200, body, { "PAYMENT-RESPONSE": header });
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, url: `${base}/report`, executed: () => runs, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
