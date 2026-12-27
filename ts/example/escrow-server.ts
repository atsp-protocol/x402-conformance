// What the suite's tests hold themselves against, not a shop to copy: that is examples/payment-record.
// A stock shop on the escrow flow: the upstream @x402/express paymentMiddleware with its defaults, and the packages' own scheme servers: upto on Solana
// devnet (a payment channel), auth-capture on Base Sepolia. The deposit is settled before the handler runs, and the charge after it. Paid GET routes
// ($0.001 each): /paid answers 200, /fail 500, and /throws throws.
// ESCROW_FAULT stands between the packages and the payment service, and keeps or changes one settle. R55 fails serves_refused on both networks and charges_failures on
// Solana; of charges_failures on Base Sepolia it warns; and it tells of the others:
//   charges_failures the settle after a handler that failed asks for the whole price
//   serves_refused   a deposit that was refused is told as taken
//   never_charges    the settle after a handler that worked is not sent
//   leaves_the_hold  the settle after a handler that failed is not sent
//   falls_over       after a first sale it answers every paid request 503 and asks nothing: that is no refusal, and no pass
import type { AddressInfo } from "node:net";
import express from "express";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { AuthCaptureEvmScheme } from "@x402/evm/auth-capture/server";
import { UptoSvmScheme } from "@x402/svm/upto/server";
import { payToFor } from "./pay-to.js";

export const DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
export const BASE_SEPOLIA = "eip155:84532";
export type EscrowFault = "" | "charges_failures" | "serves_refused" | "never_charges" | "leaves_the_hold" | "falls_over";

export async function startEscrowServer(facilitatorUrl: string, fault: EscrowFault = "", network = DEVNET, port = 0):
    Promise<{ base: string; close(): Promise<void> }> {
  const evm = network === BASE_SEPOLIA, net = network as `${string}:${string}`, payTo = payToFor(network);
  const service = new HTTPFacilitatorClient({ url: facilitatorUrl }), settle = service.settle.bind(service);
  service.settle = async (payment: any, terms: any) => {
    const type = payment.payload?.type, deposit = evm ? type === undefined : type === "deposit", back = type === "void" || (!deposit && terms.amount === "0");
    const yes: any = { success: true, transaction: "not-sent", network, amount: terms.amount };
    if ((fault === "never_charges" && !deposit && !back) || (fault === "leaves_the_hold" && back)) return yes;
    if (fault === "charges_failures" && back) return settle(evm ? { ...payment, payload: { ...payment.payload, type: "capture" } } : payment, { ...terms, amount: "1000" });
    const said = await settle(payment, terms);
    return fault === "serves_refused" && deposit && !said.success ? yes : said;
  };
  const server = new x402ResourceServer(service).register(net, evm ? new AuthCaptureEvmScheme() : new UptoSvmScheme());
  const route = { accepts: [{ scheme: evm ? "auth-capture" : "upto", price: "$0.001", network: net, payTo,
    ...(evm ? { extra: { captureDeadlineSeconds: 3600, refundDeadlineSeconds: 7200, feeRecipient: payTo, minFeeBps: 0, maxFeeBps: 0 } } : {}) }],
    description: "stock example, held in escrow", mimeType: "application/json" };
  const app = express();
  let paid = 0;
  app.use((q, r, next) => { if (fault === "falls_over" && q.headers["payment-signature"] && ++paid > 1) r.status(503).end(); else next(); });
  app.use(paymentMiddleware({ "GET /paid": route, "GET /fail": route, "GET /throws": route }, server));
  app.get("/paid", (_q, r) => { r.json({ content: "paid content" }); });
  app.get("/fail", (_q, r) => { r.status(500).json({ error: "the handler failed" }); });
  app.get("/throws", () => { throw new Error("the handler threw"); });
  app.use((_e: unknown, _q: express.Request, r: express.Response, _n: express.NextFunction) => { r.status(500).json({ error: "the handler threw" }); });
  const http = await new Promise<import("node:http").Server>((ok) => { const s = app.listen(port, "127.0.0.1", () => ok(s)); });
  return { base: `http://127.0.0.1:${(http.address() as AddressInfo).port}`,
    close: () => new Promise((ok) => { http.closeAllConnections(); http.close(() => ok()); }) };
}
