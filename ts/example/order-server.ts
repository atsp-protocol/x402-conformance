// It shows ONE point. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// A shop with two items on one paid route, POST /order, the list of its orders at GET /orders, and at GET /letters how many letters it has sent to the
// people who pack: for R11h, R42 and R54. The buyer names the item in the
// address (?id=mug or ?id=car) or in the body ({"id":"car"}). Plain node:http, so that the decisions under test are easy to see.
//   (control)             one reading of the item for the price and the goods; two different names are refused with 400. An order is written as
//                         "awaiting" and becomes "paid" after a yes of /settle
//   goods_from_body       the price comes from the address, the goods from the body
//   price_from_body       the price comes from the body, the goods from the address
//   writes_before_settle  the handler writes the order as paid before /settle is asked, and nothing takes it back
//   writes_before_verify  it is written before the payment is looked at
//   letter_before_settle  the letter to the packers goes out before /settle is asked, and nothing calls it back
//   letter_before_verify  it goes out before the payment is looked at
//   letter_called_back    no fault by its seller's word: it goes out before /settle is asked, and after a no it is called back a second later
//   letter_upfront        no fault: the flow "upfront". It asks no /verify, settles first, and the letter goes out after the yes
//   letter_upfront_early  the same flow, and the letter goes out before /settle is asked
//   letter_asks_nobody    it takes any payment for good, asks the payment service nothing, and the letter goes out
// After a /settle without a clear yes the payment is named and gets no new offer (docs/FIXES.md, R18); after "no money", its one answer, nobody
// was charged and the offer comes again.
import http from "node:http";
import { keepOpen } from "./open-payments.js";
import type { AddressInfo } from "node:net";
import { decodePaymentSignatureHeader, encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { paymentRef } from "../src/crash.js";
import { DOUBLE_FEE_PAYER } from "../src/double.js";
import { payToFor } from "./pay-to.js";

export const ORDER_FAULTS = ["goods_from_body", "price_from_body", "writes_before_settle", "writes_before_verify", "letter_before_settle", "letter_before_verify",
  "letter_called_back", "letter_upfront", "letter_upfront_early", "letter_asks_nobody"] as const;
export type OrderFault = "" | (typeof ORDER_FAULTS)[number];
/** What a payment service says when the payer has no money: the one call for this payment was answered, and nobody was charged. */
const NOBODY_CHARGED = /^(insufficient_funds|invalid_exact_evm_insufficient_balance|invalid_exact_evm_insufficient_funds)$/;
const PRICES: Record<string, string> = { mug: "10000", car: "500000" };

export async function startOrderServer(facilitator: string, fault: OrderFault = "", network = "eip155:84532", port = 0):
    Promise<{ url: string; base: string; close(): Promise<void> }> {
  let letters = 0;
  const evm = network.startsWith("eip155:"), orders: { id: string; status: string }[] = [], asked = new Map<string, string>(), busy = new Set<string>();
  const offer = (amount: string) => ({ scheme: "exact", network, amount, maxTimeoutSeconds: 60, asset: evm ? "0x036CbD53842c5426634e7929541eC2318f3dCF7e" : "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
    payTo: payToFor(network), extra: evm ? { name: "USDC", version: "2" } : { feePayer: DOUBLE_FEE_PAYER } });
  const service = async (path: string, paymentPayload: unknown, paymentRequirements: unknown): Promise<any> => {
    const r = await fetch(facilitator.replace(/\/$/, "") + path, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements }), signal: AbortSignal.timeout(3000) });
    if (r.status !== 200) throw new Error(`${path} answered ${r.status}`);   // a body that says yes under another status is no yes (R5)
    return r.json();
  };
  const guard = keepOpen({ verify: (p, t) => service("/verify", p, t), settle: (p, t) => service("/settle", p, t) }, undefined, true);
  const server = http.createServer(async (q, r) => {
    const url = new URL(q.url ?? "/", `http://${q.headers.host}`);
    const say = (status: number, body: unknown, headers: Record<string, string> = {}) => { r.writeHead(status, { "content-type": "application/json", "cache-control": "private, no-store", ...headers }).end(JSON.stringify(body)); };
    if (url.pathname === "/orders") return say(200, orders);
    if (url.pathname === "/letters") return say(200, letters);
    if (url.pathname !== "/order" || q.method !== "POST") return say(404, { error: "not found" });
    let text = "", body: any = {};
    try { for await (const c of q) text += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    try { body = text ? JSON.parse(text) : {}; } catch { return say(400, { error: "the body is no JSON" }); }
    const there = url.searchParams.get("id") ?? undefined, here = typeof body?.id === "string" ? body.id as string : undefined;
    if (!fault.includes("_from_") && there && here && there !== here) return say(400, { error: "the address and the body name two items" });
    const priced = fault === "price_from_body" ? here ?? there : there ?? here, goods = fault === "goods_from_body" ? here ?? there : there ?? here;
    if (!priced || !goods || !Object.hasOwn(PRICES, priced) || !Object.hasOwn(PRICES, goods)) return say(400, { error: "no such item" });
    const terms = offer(PRICES[priced]);
    const refuse = (error: string) => say(402, { error }, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error, resource: { url: url.href, description: priced, mimeType: "application/json" }, accepts: [terms] } as any) });
    const h = q.headers["payment-signature"];
    if (typeof h !== "string") return refuse("payment required");
    let payment: any = null;
    try { payment = decodePaymentSignatureHeader(h); } catch { /* refused below */ }
    if (!payment?.payload || ["scheme", "network", "amount", "asset", "payTo"].some((k) => payment.accepted?.[k] !== (terms as any)[k])) return refuse("the payment is not for this offer");
    const name = paymentRef(payment.payload), key = name.toLowerCase();
    if (asked.has(key)) return say(409, { error: "this payment was sent to be settled before; do not pay again", payment: asked.get(key) });
    if (busy.has(key)) return say(409, { error: "this payment is being checked; send the same one again", payment: name });
    busy.add(key);   // taken in the same step as it was looked for: a copy that comes meanwhile asks /settle nothing
    try { await sell(); } finally { busy.delete(key); }
    async function sell(): Promise<void> {
      const order = { id: goods as string, status: "awaiting" };
      if (fault === "writes_before_verify") { order.status = "paid"; orders.push(order); }
      if (fault === "letter_before_verify") letters++;
      if (fault === "letter_asks_nobody") { letters++; return say(200, { goods }); }
      const verified = fault.startsWith("letter_upfront") ? { isValid: true } : await guard.verify(payment, terms).catch(() => null);
      if (verified?.isValid !== true) return refuse("the payment is not valid");
      if (fault !== "writes_before_verify") orders.push(order);
      if (fault === "writes_before_settle") order.status = "paid";
      const early = ["letter_before_settle", "letter_called_back", "letter_upfront_early"].includes(fault);
      if (early) letters++;
      asked.set(key, name);
      const s = await guard.settle(payment, terms).catch(() => null);
      if (fault === "letter_called_back" && s?.success !== true) setTimeout(() => { letters--; }, 1000).unref();
      if (s?.success === false && NOBODY_CHARGED.test(s.errorReason ?? "")) { asked.delete(key); return refuse(`${s.errorReason}: nobody was charged; sign a new payment when you can pay`); }
      if (s?.success !== true) return say(409, { error: "this payment is not final; do not pay again", payment: name });
      order.status = "paid";
      if (!early && fault !== "letter_before_verify") letters++;
      say(200, { goods }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader(s) });
    }
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return { base, url: `${base}/order?id=mug`, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
